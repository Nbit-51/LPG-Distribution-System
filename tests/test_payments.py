"""Isolated service/API tests. SQLite serializes transactions, not MySQL row locks."""
import hashlib
import hmac
import importlib
import re
import sqlite3
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
from datetime import date, datetime
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from app.config import settings
from app.payments import service
from app.payments.gateway import GatewayError, verify_hmac
from app.core.access import principal


class IsolatedDatabase:
    def __init__(self):
        self.local = threading.local()
        self.lock = threading.RLock()
        self.connection = sqlite3.connect(":memory:", check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.create_function("NOW", 0, lambda: "2026-10-16 12:00:00")
        con = self.connection
        con.executescript("""
        CREATE TABLE agencies (agency_id INTEGER PRIMARY KEY,agency_name TEXT,address TEXT,contact_number TEXT,email TEXT,region TEXT,is_active INTEGER DEFAULT 1);
        CREATE TABLE consumers (consumer_id INTEGER PRIMARY KEY,agency_id INTEGER,full_name TEXT,phone TEXT UNIQUE,email TEXT,address TEXT,
          consumer_type TEXT,cylinder_quota INTEGER,kyc_status TEXT,is_active INTEGER DEFAULT 1,registered_at TEXT DEFAULT CURRENT_TIMESTAMP,
          kyc_doc_type TEXT,kyc_doc_num TEXT,kyc_submitted_at TEXT,wallet_balance NUMERIC DEFAULT 0);
        CREATE TABLE supply_stock (stock_id INTEGER PRIMARY KEY,agency_id INTEGER,cylinders_available INTEGER);
        CREATE TABLE crisis_events (crisis_id INTEGER PRIMARY KEY,agency_id INTEGER,is_active INTEGER);
        CREATE TABLE booking_restrictions (consumer_type TEXT PRIMARY KEY,min_gap_days INTEGER,max_cylinders_month INTEGER);
        CREATE TABLE bookings (booking_id INTEGER PRIMARY KEY AUTOINCREMENT,consumer_id INTEGER,agency_id INTEGER,cylinders_requested INTEGER,
          booking_date TEXT,status TEXT,delivery_status TEXT DEFAULT 'pending',agent_id INTEGER,allocated_quantity INTEGER DEFAULT 0,
          delivery_tier TEXT,priority_delivery_fee NUMERIC,booking_reference TEXT UNIQUE,idempotency_key TEXT,request_hash TEXT,
          cylinder_type TEXT,service_address TEXT,address_id INTEGER,delivery_preference TEXT,payment_method TEXT,payment_status TEXT,
          total_paise INTEGER,cancellation_reason TEXT,delivery_agent_rating INTEGER,delivery_agent_feedback TEXT,delivered_at TEXT,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP,UNIQUE(consumer_id,idempotency_key));
        CREATE TABLE invoices (invoice_id INTEGER PRIMARY KEY AUTOINCREMENT,invoice_number TEXT UNIQUE,booking_id INTEGER,consumer_id INTEGER,
          agency_id INTEGER,amount NUMERIC,cgst NUMERIC,sgst NUMERIC,delivery_fee NUMERIC,total_amount NUMERIC,payment_method TEXT,
          payment_status TEXT,unit_price_paise INTEGER,subtotal_paise INTEGER,cgst_paise INTEGER,sgst_paise INTEGER,delivery_fee_paise INTEGER,
          total_paise INTEGER,quantity INTEGER,issued_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE wallet_accounts (consumer_id INTEGER PRIMARY KEY,balance_paise INTEGER DEFAULT 0 CHECK(balance_paise>=0),currency TEXT DEFAULT 'INR');
        CREATE TABLE payments (payment_id INTEGER PRIMARY KEY AUTOINCREMENT,reference TEXT UNIQUE,consumer_id INTEGER,agency_id INTEGER,
          booking_id INTEGER,purpose TEXT,mode TEXT,amount_paise INTEGER,currency TEXT DEFAULT 'INR',status TEXT DEFAULT 'created',
          provider_order_id TEXT UNIQUE,provider_payment_id TEXT UNIQUE,idempotency_key TEXT,failure_reason TEXT,settled_at TEXT,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP,UNIQUE(consumer_id,idempotency_key));
        CREATE TABLE wallet_ledger (ledger_id INTEGER PRIMARY KEY AUTOINCREMENT,reference TEXT UNIQUE,consumer_id INTEGER,direction TEXT,
          category TEXT,amount_paise INTEGER CHECK(amount_paise>0),balance_after_paise INTEGER CHECK(balance_after_paise>=0),
          status TEXT DEFAULT 'posted',booking_id INTEGER,payment_id INTEGER,idempotency_key TEXT,description TEXT,metadata TEXT,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP,UNIQUE(consumer_id,idempotency_key));
        CREATE TABLE refunds (refund_id INTEGER PRIMARY KEY AUTOINCREMENT,reference TEXT UNIQUE,payment_id INTEGER UNIQUE,booking_id INTEGER UNIQUE,
          consumer_id INTEGER,amount_paise INTEGER,method TEXT,status TEXT DEFAULT 'pending',provider_refund_id TEXT UNIQUE,last_error TEXT,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP,processed_at TEXT);
        CREATE TABLE payment_webhook_events (event_id TEXT PRIMARY KEY,event_type TEXT,body_hash TEXT,payment_id INTEGER);
        CREATE TABLE consumer_addresses (address_id INTEGER PRIMARY KEY AUTOINCREMENT,consumer_id INTEGER,label TEXT,address_line TEXT,
          city TEXT,postal_code TEXT,is_default INTEGER,is_active INTEGER DEFAULT 1,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE consumer_preferences (consumer_id INTEGER PRIMARY KEY,in_app INTEGER DEFAULT 1,email INTEGER DEFAULT 0,sms INTEGER DEFAULT 0,refill_reminders INTEGER DEFAULT 0);
        CREATE TABLE booking_history (history_id INTEGER PRIMARY KEY AUTOINCREMENT,booking_id INTEGER,event TEXT,description TEXT,actor_type TEXT,actor_id INTEGER,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE platform_events (event_id INTEGER PRIMARY KEY AUTOINCREMENT,actor_type TEXT,actor_id INTEGER,action TEXT,entity_type TEXT,entity_id TEXT,metadata TEXT);
        CREATE TABLE notifications (notification_id INTEGER PRIMARY KEY AUTOINCREMENT,recipient_type TEXT,recipient_id INTEGER,title TEXT,message TEXT,booking_id INTEGER);
        INSERT INTO agencies VALUES (1,'Test Agency','Test Road','1234567890','agency@example.test','Test',1);
        INSERT INTO agencies VALUES (2,'Other Agency','Other Road','1234567891','other@example.test','Test',1);
        INSERT INTO consumers (consumer_id,agency_id,full_name,phone,address,consumer_type,cylinder_quota,kyc_status,wallet_balance)
          VALUES (1,1,'Consumer One','9000000001','Test Address','domestic',2,'verified',9999);
        INSERT INTO consumers (consumer_id,agency_id,full_name,phone,address,consumer_type,cylinder_quota,kyc_status)
          VALUES (2,2,'Consumer Two','9000000002','Other Address','domestic',2,'verified');
        INSERT INTO supply_stock VALUES (1,1,20);
        INSERT INTO booking_restrictions VALUES ('domestic',0,20);
        """)
        con.commit()

    @contextmanager
    def transaction(self):
        if getattr(self.local, "connection", None):
            yield self.local.connection
            return
        with self.lock:
            con = self.connection
            self.local.connection = con
            try:
                con.execute("BEGIN IMMEDIATE")
                yield con
                con.commit()
            except Exception:
                con.rollback()
                raise
            finally:
                self.local.connection = None

    def _sql(self, sql):
        sql = sql.replace("%s", "?")
        sql = re.sub(r"\s+FOR UPDATE\b", "", sql, flags=re.I)
        if "ON DUPLICATE KEY UPDATE consumer_id=VALUES(consumer_id)" in sql:
            sql = sql.replace("ON DUPLICATE KEY UPDATE consumer_id=VALUES(consumer_id)", "ON CONFLICT(consumer_id) DO NOTHING")
        return sql

    def query(self, sql, params=(), fetch=True):
        with self.transaction() as con:
            cursor = con.execute(self._sql(sql), tuple(str(p) if isinstance(p, (Decimal, date, datetime)) else p for p in params))
            return [dict(row) for row in cursor.fetchall()] if fetch else cursor.lastrowid

    def update(self, sql, params=()):
        with self.transaction() as con:
            return con.execute(self._sql(sql), params).rowcount

    def close(self):
        self.connection.close()


class FinancialTestCase(unittest.TestCase):
    def setUp(self):
        self.db = IsolatedDatabase()
        self.patches = []
        modules = ("app.payments.service", "app.payments.routes", "app.bookings.service", "app.consumers.service", "app.invoices.service", "app.core.events")
        for name in modules:
            module = importlib.import_module(name)
            for attr, value in (("execute_query", self.db.query), ("execute_update", self.db.update), ("transaction", self.db.transaction)):
                if hasattr(module, attr):
                    p = patch.object(module, attr, value)
                    p.start()
                    self.patches.append(p)
        for attr, value in (("payment_mode", "sandbox"), ("razorpay_key_id", "rzp_test_mock"), ("razorpay_key_secret", "test_secret"), ("razorpay_webhook_secret", "hook_secret")):
            p = patch.object(settings, attr, value)
            p.start()
            self.patches.append(p)

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.db.close()

    def topup(self, amount=200000):
        order = service.create_order(1, "wallet", service.reference("test"), amount)
        service.sandbox_capture(1, order["order_id"])
        return order


class PaymentTests(FinancialTestCase):
    def test_legacy_balance_does_not_create_new_liability(self):
        self.assertEqual(service.get_wallet(1)["balance_paise"], 0)
        self.assertEqual(self.db.query("SELECT wallet_balance FROM consumers WHERE consumer_id=1")[0]["wallet_balance"], 9999)

    def test_amount_rejects_floats_bools_negative_and_subpaise(self):
        for value in (True, 1.5, 0, -1, "100", 10000001):
            with self.assertRaises(ValueError):
                service.validate_amount(value)
        self.assertEqual(service.paise_from_rupees("0.29"), 29)
        with self.assertRaises(ValueError):
            service.paise_from_rupees("1.001")

    def test_order_idempotency_and_mismatched_request(self):
        one = service.create_order(1, "wallet", "request-123", 10000)
        two = service.create_order(1, "wallet", "request-123", 10000)
        self.assertEqual(one["order_id"], two["order_id"])
        with self.assertRaises(ValueError):
            service.create_order(1, "wallet", "request-123", 10001)

    def test_sandbox_capture_retry_credits_once(self):
        order = self.topup(10000)
        service.sandbox_capture(1, order["order_id"])
        self.assertEqual(service.get_wallet(1)["balance_paise"], 10000)
        self.assertEqual(self.db.query("SELECT COUNT(*) AS n FROM wallet_ledger")[0]["n"], 1)

    def test_concurrent_captures_credit_once(self):
        order = service.create_order(1, "wallet", "concurrent-order", 10000)
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(lambda _: service.sandbox_capture(1, order["order_id"]), range(4)))
        self.assertEqual(service.get_wallet(1)["balance_paise"], 10000)
        self.assertEqual(self.db.query("SELECT COUNT(*) AS n FROM wallet_ledger")[0]["n"], 1)

    def test_concurrent_debits_cannot_spend_twice(self):
        self.topup(10000)
        def spend(index):
            try:
                service.debit_wallet(1, 7000, "debit-test-" + str(index))
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=2) as executor:
            result = list(executor.map(spend, range(2)))
        self.assertEqual(sum(result), 1)
        self.assertEqual(service.get_wallet(1)["balance_paise"], 3000)

    def test_debit_key_reuse_and_ledger_failure_roll_back(self):
        self.topup(10000)
        service.debit_wallet(1, 1000, "debit-fixed")
        service.debit_wallet(1, 1000, "debit-fixed")
        with self.assertRaises(ValueError):
            service.debit_wallet(1, 2000, "debit-fixed")
        original = service.execute_query
        def broken(sql, *args, **kwargs):
            if "INSERT INTO wallet_ledger" in sql:
                raise RuntimeError("injected ledger write failure")
            return original(sql, *args, **kwargs)
        with patch.object(service, "execute_query", broken):
            with self.assertRaises(RuntimeError):
                service.debit_wallet(1, 1000, "debit-failure")
        self.assertEqual(service.get_wallet(1)["balance_paise"], 9000)

    def test_ownership_and_sandbox_mode_gate(self):
        order = service.create_order(1, "wallet", "owner-test", 1000)
        with self.assertRaises(HTTPException):
            service.sandbox_capture(2, order["order_id"])
        settings.payment_mode = "razorpay_test"
        with self.assertRaises(HTTPException):
            service.sandbox_capture(1, order["order_id"])

    def test_hmac_and_authoritative_binding_validation(self):
        message = b"order_123|pay_123"
        signature = hmac.new(b"secret", message, hashlib.sha256).hexdigest()
        self.assertTrue(verify_hmac(message, signature, "secret"))
        self.assertFalse(verify_hmac(message + b"x", signature, "secret"))
        self.assertFalse(verify_hmac(message, signature, ""))
        payment = {"provider_order_id": "order_123", "amount_paise": 1000}
        captured = {"id": "pay_123", "order_id": "order_123", "amount": 1000, "currency": "INR", "status": "captured", "captured": True}
        service.validate_captured(payment, captured)
        for key, value in (("amount", 999), ("order_id", "order_other"), ("currency", "USD"), ("status", "authorized"), ("captured", False), ("amount_refunded", 1)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                service.validate_captured(payment, {**captured, key: value})

    def test_invalid_callback_signature_never_fetches_or_credits(self):
        order = service.create_order(1, "wallet", "signature-test", 1000)
        self.db.update("UPDATE payments SET mode='razorpay_test'")
        settings.payment_mode = "razorpay_test"
        with patch.object(service, "RazorpayTestGateway") as gateway:
            with self.assertRaises(HTTPException):
                service.verify_callback(1, order["order_id"], "pay_test", "0" * 64)
            gateway.assert_not_called()
        self.assertEqual(service.get_wallet(1)["balance_paise"], 0)

    def test_valid_callback_fetches_and_credits_authoritative_amount(self):
        order = service.create_order(1, "wallet", "callback-test", 1000)
        self.db.update("UPDATE payments SET mode='razorpay_test'")
        settings.payment_mode = "razorpay_test"
        entity = {"id": "pay_callback", "order_id": order["order_id"], "amount": 1000, "currency": "INR", "status": "captured", "captured": True}
        sig = hmac.new(b"test_secret", (order["order_id"] + "|pay_callback").encode(), hashlib.sha256).hexdigest()
        with patch.object(service, "RazorpayTestGateway") as gateway:
            gateway.return_value.fetch_payment.return_value = entity
            service.verify_callback(1, order["order_id"], "pay_callback", sig)
            service.verify_callback(1, order["order_id"], "pay_callback", sig)
        self.assertEqual(service.get_wallet(1)["balance_paise"], 1000)

    def test_raw_body_webhook_replay_is_idempotent(self):
        import json
        order = service.create_order(1, "wallet", "webhook-test", 1000)
        self.db.update("UPDATE payments SET mode='razorpay_test'")
        settings.payment_mode = "razorpay_test"
        entity = {"id": "pay_webhook", "order_id": order["order_id"], "amount": 1000, "currency": "INR", "status": "captured", "captured": True}
        raw = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": entity}}}).encode()
        signature = hmac.new(b"hook_secret", raw, hashlib.sha256).hexdigest()
        with patch.object(service, "RazorpayTestGateway") as gateway:
            gateway.return_value.fetch_payment.return_value = entity
            service.webhook(raw, signature, "evt-123")
            service.webhook(raw, signature, "evt-123")
            with self.assertRaises(HTTPException):
                service.webhook(raw + b" ", signature, "evt-123")
        self.assertEqual(service.get_wallet(1)["balance_paise"], 1000)
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM payment_webhook_events")[0]["n"], 1)

    def test_payment_api_role_and_amount_validation(self):
        from app.payments.routes import router
        app = FastAPI()
        app.include_router(router)
        actor = {"kind": "consumer", "id": 1, "agency_id": 1, "consumer_type": "domestic"}
        app.dependency_overrides[principal] = lambda: actor
        client = TestClient(app)
        result = client.post("/payments/orders", json={"purpose": "wallet", "amount_paise": 1000, "idempotency_key": "api-test-key"})
        self.assertEqual(result.status_code, 201, result.text)
        self.assertEqual(client.get("/payments/admin").status_code, 403)
        self.assertEqual(client.post("/payments/orders", json={"purpose": "wallet", "amount_paise": 1.5, "idempotency_key": "api-test-key"}).status_code, 422)
        self.assertEqual(client.post("/payments/orders", json={"purpose": "booking", "booking_id": 1, "amount_paise": 1, "idempotency_key": "api-test-key"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
