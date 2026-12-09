"""Focused tests for platform security, transaction, performance, and workflow improvements."""

import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import smtplib
import time
from unittest.mock import MagicMock, Mock, patch

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app import database
from app.admin import routes as admin_routes
from app.allocation import service as allocation_service
from app.auth import reset as reset_routes
from app.auth import service as auth_service
from app.bookings import service as booking_service
from app.bookings.schemas import BookingCreate
from app.config import settings
from app.consumers import service as consumer_service
from app.core.events import EventBroker
from app.delivery import service as delivery_service
from app.delivery_agents import service as agent_service
from app.main import app
from app.payments import service as payment_service
from migrations.versions import v006_performance_indexes


def test_csp_disables_unsafe_inline_scripts():
    with TestClient(app) as client:
        res = client.get("/")
    csp = res.headers.get("content-security-policy", "")
    directives = dict(part.strip().split(" ", 1) for part in csp.split(";") if " " in part.strip())
    assert "'unsafe-inline'" not in directives["script-src"]
    assert "'self'" in directives["script-src"]


def test_client_ip_only_trusts_configured_proxies():
    # client_ip ignores raw X-Forwarded-For headers when no trusted ProxyHeadersMiddleware rewrote scope["client"].
    req = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.44"),
        headers={"x-forwarded-for": "203.0.113.9, 10.0.0.1"},
    )
    assert auth_service.client_ip(req) == "198.51.100.44"

    captured = []

    async def inner(scope, receive, send):
        captured.append(scope["client"][0])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    mw = ProxyHeadersMiddleware(inner, trusted_hosts=["10.0.0.1"])

    async def run():
        async def noop_receive():
            return {"type": "http.request", "body": b""}

        async def noop_send(_msg):
            pass

        # Untrusted peer cannot spoof client IP
        await mw(
            {"type": "http", "client": ("198.51.100.44", 1111), "headers": [(b"x-forwarded-for", b"203.0.113.9")]},
            noop_receive,
            noop_send,
        )
        # Trusted proxy header is honored
        await mw(
            {"type": "http", "client": ("10.0.0.1", 1111), "headers": [(b"x-forwarded-for", b"203.0.113.9, 10.0.0.1")]},
            noop_receive,
            noop_send,
        )

    asyncio.run(run())
    assert captured == ["198.51.100.44", "203.0.113.9"]


def test_lockout_buckets_prune_at_limit():
    original_accounts = dict(auth_service.FAILED_LOGINS)
    original_ips = dict(auth_service.IP_FAILED_LOGINS)
    now = time.time()
    try:
        with auth_service._LOCKOUT_GUARD:
            auth_service.FAILED_LOGINS.clear()
            for idx in range(auth_service.MAX_LOCKOUT_BUCKETS + 50):
                auth_service.FAILED_LOGINS[f"user-{idx}"] = [now]
            auth_service._prune_buckets(now)
            assert len(auth_service.FAILED_LOGINS) <= auth_service.MAX_LOCKOUT_BUCKETS
    finally:
        with auth_service._LOCKOUT_GUARD:
            auth_service.FAILED_LOGINS.clear()
            auth_service.FAILED_LOGINS.update(original_accounts)
            auth_service.IP_FAILED_LOGINS.clear()
            auth_service.IP_FAILED_LOGINS.update(original_ips)


def test_smtp_password_reset_runs_outside_db_transaction():
    in_tx = False
    smtp_called_in_tx = []

    @contextmanager
    def fake_tx():
        nonlocal in_tx
        in_tx = True
        try:
            yield
        finally:
            in_tx = False

    class FakeSMTP:
        def __init__(self, *args, **kwargs):
            smtp_called_in_tx.append(in_tx)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self):
            pass

        def login(self, *args):
            pass

        def send_message(self, *args):
            smtp_called_in_tx.append(in_tx)

    req = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})
    with (
        patch.object(settings, "smtp_host", "smtp.example.test"),
        patch.object(settings, "smtp_from", "noreply@example.test"),
        patch.object(settings, "smtp_username", ""),
        patch.object(settings, "smtp_password", ""),
        patch.object(reset_routes, "check_brute_force_lockout"),
        patch.object(reset_routes, "log_failed_login"),
        patch.object(reset_routes, "transaction", fake_tx),
        patch.object(reset_routes, "execute_query", side_effect=[[{"consumer_id": 7, "email": "u@example.test"}], None, None]),
        patch.object(smtplib, "SMTP", FakeSMTP),
    ):
        res = reset_routes.request_reset(reset_routes.ResetRequest(kind="consumer", account="u@example.test"), req)

    assert "message" in res
    assert smtp_called_in_tx == [False, False]


def test_razorpay_order_creation_runs_gateway_outside_transaction():
    in_tx = False
    gateway_in_tx = []

    @contextmanager
    def fake_tx():
        nonlocal in_tx
        in_tx = True
        try:
            yield
        finally:
            in_tx = False

    class FakeGateway:
        def create_order(self, amount_paise, receipt):
            gateway_in_tx.append(in_tx)
            return {"id": "order_rzp_123", "amount": amount_paise, "currency": "INR"}

    payment_row = {
        "payment_id": 11,
        "reference": "PAY-11",
        "consumer_id": 7,
        "agency_id": 1,
        "booking_id": None,
        "purpose": "wallet",
        "mode": "razorpay_test",
        "amount_paise": 50000,
        "status": "created",
        "provider_order_id": "order_rzp_123",
    }

    with (
        patch.object(settings, "payment_mode", "razorpay_test"),
        patch.object(settings, "razorpay_key_id", "rzp_test_key"),
        patch.object(payment_service, "transaction", fake_tx),
        patch.object(payment_service, "_lock_consumer"),
        patch.object(payment_service, "audit"),
        patch.object(payment_service, "RazorpayTestGateway", FakeGateway),
        patch.object(payment_service, "execute_query", side_effect=[
            [{"consumer_id": 7, "agency_id": 1, "is_active": True}],
            [{"agency_id": 1}],
            [],
            11,
            [payment_row],
        ]),
        patch.object(payment_service, "execute_update", return_value=1),
    ):
        res = payment_service.create_order(7, "wallet", "key-abc-1234", amount_paise=50000)

    assert gateway_in_tx == [False]
    assert res["order_id"] == "order_rzp_123"


def test_inactive_or_suspended_agent_blocked_at_login():
    agent_row = {
        "agent_id": 4,
        "full_name": "Agent Test",
        "phone": "9000000009",
        "agency_id": 1,
        "password_hash": "hash",
        "is_active": False,
        "approval_status": "suspended",
        "review_reason": "License expired",
    }
    with (
        patch.object(agent_service, "get_agent_by_phone", return_value=agent_row),
        patch.object(auth_service, "check_brute_force_lockout"),
        patch.object(auth_service, "verify_password", return_value=True),
        patch.object(auth_service, "clear_failed_logins"),
    ):
        with pytest.raises(HTTPException) as exc:
            agent_service.authenticate_agent("9000000009", "Secret@123", "127.0.0.1")
    assert exc.value.status_code == 403
    assert "suspended" in exc.value.detail
    assert "License expired" in exc.value.detail


def test_admin_update_kyc_preserves_http_errors_and_invalidates_cache_on_policy_patch():
    actor = {"kind": "admin", "id": 1, "role": "superadmin", "agency_id": None}
    with patch.object(admin_routes, "execute_query", return_value=[{"agency_id": 1}]), patch("app.consumers.service.update_kyc_status", side_effect=RuntimeError("db down")):
        with pytest.raises(RuntimeError):
            admin_routes.admin_update_kyc(5, admin_routes.KYCUpdate(status="verified"), user=actor)

    @contextmanager
    def fake_tx():
        yield

    with (
        patch.object(admin_routes, "transaction", fake_tx),
        patch.object(admin_routes, "execute_query", return_value=[{"consumer_type": "domestic", "priority_rank": 2}]),
        patch.object(admin_routes, "invalidate_static_cache") as inv,
        patch.object(admin_routes, "audit"),
    ):
        admin_routes.update_policy("domestic", admin_routes.PolicyUpdate(priority_rank=2), user=actor)
    inv.assert_called_once()


def test_static_cache_invalidation_clears_cached_queries():
    conn = MagicMock()
    conn.cursor.return_value.fetchall.return_value = [{"consumer_type": "domestic"}]
    database.invalidate_static_cache()
    with patch.object(database, "get_connection", return_value=conn):
        database.execute_query("SELECT * FROM priority_policies")
        database.execute_query("SELECT * FROM priority_policies")
        assert conn.cursor.return_value.execute.call_count == 1
        database.invalidate_static_cache()
        database.execute_query("SELECT * FROM priority_policies")
        assert conn.cursor.return_value.execute.call_count == 2


def test_waitlist_booking_opt_in_vs_default_rejection():
    consumer = {"consumer_id": 7, "agency_id": 1, "consumer_type": "domestic", "address": "12 Main Rd", "is_active": True}

    @contextmanager
    def fake_tx():
        yield

    base_q = [
        [{"agency_id": 1, "is_active": True}],
        [consumer],
        [],
        [{"available": 0}],
    ]
    with (
        patch.object(booking_service, "transaction", fake_tx),
        patch.object(booking_service, "eligibility", return_value={"eligible": True, "reasons": []}),
        patch.object(booking_service, "execute_query", side_effect=base_q),
    ):
        with pytest.raises(ValueError, match="insufficient"):
            booking_service.create_booking(BookingCreate(consumer_id=7, agency_id=1, cylinders_requested=1))

    waitlist_q = [
        [{"agency_id": 1, "is_active": True}],
        [consumer],
        [],
        [{"available": 0}],
        42,
        [{"booking_id": 42, "consumer_id": 7, "agency_id": 1, "status": "pending", "cylinders_requested": 1}],
    ]
    with (
        patch.object(booking_service, "transaction", fake_tx),
        patch.object(booking_service, "eligibility", return_value={"eligible": True, "reasons": []}),
        patch.object(booking_service, "is_crisis", return_value=False),
        patch.object(booking_service, "quote", return_value={"total_paise": 90000, "delivery_fee_paise": 5000}),
        patch.object(booking_service, "create_invoice"),
        patch.object(booking_service, "record_history"),
        patch.object(booking_service, "notify") as mock_notify,
        patch.object(booking_service, "execute_query", side_effect=waitlist_q),
        patch.object(booking_service, "execute_update"),
    ):
        res = booking_service.create_booking(
            BookingCreate(consumer_id=7, agency_id=1, cylinders_requested=1, payment_method="razorpay", allow_waitlist=True)
        )
    assert res["booking_id"] == 42
    assert mock_notify.call_args[0][2] == "Booking waitlisted"


def test_record_empty_return_validates_delivered_state():
    @contextmanager
    def fake_locked(booking_id, actor):
        yield {"booking_id": booking_id, "delivery_status": "delivered", "agency_id": 1}

    with (
        patch.object(delivery_service, "locked_booking", fake_locked),
        patch.object(delivery_service, "inventory_movement", return_value={"movement_id": 9, "type": "empty_returned"}) as mov,
    ):
        res = delivery_service.record_empty_return(15, 2, {"kind": "agent", "id": 3})
    assert res["quantity"] == 2
    assert res["type"] == "empty_returned"
    mov.assert_called_once()


def test_demand_forecast_and_live_snapshot_and_sweep():
    user = {"kind": "admin", "id": 1, "role": "superadmin", "agency_id": None}
    stocks = [
        {"agency_id": 1, "agency_name": "North", "region": "west", "total_available": 10, "reorder_threshold": 50},
        {"agency_id": 2, "agency_name": "South", "region": "west", "total_available": 150, "reorder_threshold": 50},
    ]
    with (
        patch.object(admin_routes, "execute_query", return_value=[{"booking_date": "2026-10-10", "qty": 14}]),
        patch("app.supply.service.get_agency_summary", return_value=stocks),
    ):
        res = admin_routes.demand_forecast(agency_id=None, user=user)
    assert len(res["forecast"]) == 7
    assert res["rebalance_suggestions"]
    assert res["rebalance_suggestions"][0]["suggested_quantity"] == 40

    with (
        patch.object(allocation_service, "is_crisis_active", return_value=False),
        patch.object(allocation_service, "get_policy", return_value={"ageing_rate": 0.02, "classes": [{"consumer_type": "domestic", "crisis_max": 2}]}),
        patch.object(allocation_service, "execute_query", side_effect=[
            [{"today": "2026-10-16"}],
            [{"total": 12}],
            [{"booking_id": 99, "cylinders_requested": 2, "allocated_quantity": 0, "booking_date": "2026-10-15", "consumer_type": "domestic"}],
        ]),
    ):
        snap = allocation_service.live_snapshot(1)
    assert snap["anonymized"] is True
    assert snap["available_stock"] == 12
    assert snap["bookings"][0]["consumer_name"] == "Domestic request #1"

    with (
        patch.object(allocation_service, "execute_query", side_effect=[[{"booking_id": 33}], None]),
        patch("app.delivery.service.expire_approval") as exp,
        patch.object(allocation_service, "get_all_shortages", return_value=[{"agency_id": 1, "demand": 10, "supply": 2}]),
    ):
        sweep = allocation_service.sweep_maintenance()
    assert sweep == {"expired_approvals": [33], "shortages_recorded": 1}
    exp.assert_called_once()


def test_consumer_cylinder_status_uses_historical_cadence_without_sensors():
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    d1 = (now_naive - timedelta(days=10)).isoformat()
    d2 = (now_naive - timedelta(days=30)).isoformat()
    with (
        patch.object(consumer_service, "_get_consumer", return_value={"consumer_id": 7, "consumer_type": "domestic"}),
        patch.object(consumer_service, "execute_query", return_value=[
            {"delivered_at": d1, "cylinders_requested": 1},
            {"delivered_at": d2, "cylinders_requested": 1},
        ]),
        patch.object(consumer_service, "get_preferences", return_value={"refill_reminders": True}),
    ):
        status = consumer_service.get_cylinder_status(7)
    assert status["estimate_only"] is True
    assert status["avg_cycle_days"] == 20.0
    assert status["sample_deliveries"] == 2
    assert 0 <= status["gas_percentage"] <= 100


def test_event_broker_scopes_events_by_channel():
    async def run():
        broker = EventBroker()
        q1, e1 = broker.subscribe([("agency", 1)])
        q2, e2 = broker.subscribe([("agency", 2)])
        try:
            broker.publish([("agency", 1)], {"action": "booking.created"})
            await asyncio.sleep(0.01)
            assert q1.get_nowait()["action"] == "booking.created"
            assert q2.empty()
        finally:
            broker.unsubscribe([("agency", 1)], e1)
            broker.unsubscribe([("agency", 2)], e2)

    asyncio.run(run())


def test_migration_v006_registers_composite_indexes():
    calls = []
    v006_performance_indexes.migrate(lambda *a, **kw: None, lambda *a: None, lambda table, name, cols: calls.append((table, name, cols)))
    assert len(calls) == 6
    assert any(table == "bookings" and name == "idx_bookings_agency_created" for table, name, _ in calls)
