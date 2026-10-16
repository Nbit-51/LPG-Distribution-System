import copy
import importlib.util
import threading
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.access import principal
from app.delivery import service as delivery
from app.delivery_agents import schemas, service as profiles
from app.delivery_agents.routes import router as delivery_router
from app.qr.routes import router as qr_router
from app.support.service import ticket_access


ADMIN = {"kind": "admin", "id": 1, "role": "agency_admin", "agency_id": 1}
AGENT = {"kind": "agent", "id": 7, "agent_id": 7, "agency_id": 1,
         "approval_status": "approved", "is_active": True, "availability": True, "full_name": "Asha"}
CONSUMER = {"kind": "consumer", "id": 3, "agency_id": 1, "full_name": "Meera"}


class MemoryDeliveryDB:
    """Small SQL-contract fake: transactions roll back, row locks serialize threads."""

    def __init__(self):
        self.booking = {"booking_id": 12, "consumer_id": 3, "agency_id": 1, "agent_id": None,
                        "current_assignment_id": None, "status": "allocated", "delivery_status": "pending",
                        "cylinders_requested": 2}
        self.agents = {7: {**AGENT}, 8: {**AGENT, "id": 8, "agent_id": 8}}
        self.assignments = {}
        self.verifications = {}
        self.events = []
        self.calls = []
        self.lock = threading.RLock()

    @contextmanager
    def transaction(self):
        with self.lock:
            saved = copy.deepcopy((self.booking, self.assignments, self.verifications, self.events))
            try:
                yield
            except Exception:
                self.booking, self.assignments, self.verifications, self.events = saved
                raise

    def query(self, sql, params=(), fetch=True):
        q = " ".join(sql.lower().split())
        self.calls.append((q, params))
        if q.startswith("select agency_id from bookings"):
            return [{"agency_id": self.booking["agency_id"]}] if params[0] == 12 else []
        if q.startswith("select agency_id from agencies"):
            return [{"agency_id": params[0]}]
        if q.startswith("select * from bookings"):
            return [copy.deepcopy(self.booking)] if params[0] == 12 else []
        if q.startswith("select * from delivery_assignments"):
            value = self.assignments.get(params[0])
            return [copy.deepcopy(value)] if value else []
        if q.startswith("select * from delivery_agents"):
            value = self.agents.get(params[0])
            return [copy.deepcopy(value)] if value else []
        if q.startswith("select admin_id from admins"):
            return []
        if q.startswith("select * from delivery_verifications"):
            values = [v for v in self.verifications.values() if v["assignment_id"] == params[0]]
            return [copy.deepcopy(values[-1])] if values else []
        if q.startswith("select booking_id from delivery_assignments"):
            value = self.assignments.get(params[0])
            return [{"booking_id": value["booking_id"]}] if value and value["agent_id"] == params[1] else []
        if q.startswith("insert into delivery_assignments"):
            key = len(self.assignments) + 1
            self.assignments[key] = {"assignment_id": key, "booking_id": params[0], "agency_id": params[1],
                "agent_id": params[2], "state": "assigned", "consumer_approval": "pending", "approval_deadline": None}
            return key
        if q.startswith("insert into delivery_verifications"):
            key = len(self.verifications) + 1
            self.verifications[key] = dict(zip(
                ("assignment_id", "booking_id", "consumer_id", "nonce", "otp_hash", "qr_hash", "expires_at"), params))
            self.verifications[key].update(verification_id=key, attempts=0, used_at=None, revoked_at=None, created_at=delivery.now())
            return key
        if q.startswith("insert into delivery_events"):
            self.events.append(params)
            return len(self.events)
        raise AssertionError("Unhandled query: " + q)

    def update(self, sql, params=()):
        q = " ".join(sql.lower().split())
        self.calls.append((q, params))
        if q.startswith("update bookings set agent_id="):
            self.booking.update(agent_id=params[0], current_assignment_id=params[1], delivery_status="assigned")
        elif q.startswith("update bookings set delivery_status="):
            self.booking.update(delivery_status=params[0], agent_id=params[1])
        elif q.startswith("update bookings set delivered_at="):
            self.booking["delivered_at"] = delivery.now()
        elif q.startswith("update delivery_assignments set state="):
            self.assignments[params[2]].update(state=params[0], reason=params[1])
        elif q.startswith("update delivery_assignments set approval_deadline="):
            self.assignments[params[1]]["approval_deadline"] = params[0]
        elif q.startswith("update delivery_assignments set consumer_approval="):
            self.assignments[params[1]]["consumer_approval"] = params[0]
        elif q.startswith("update delivery_assignments set delivered_at="):
            self.assignments[params[0]]["delivered_at"] = delivery.now()
        elif q.startswith("update delivery_verifications set attempts="):
            self.verifications[params[0]]["attempts"] += 1
        elif q.startswith("update delivery_verifications set used_at="):
            self.verifications[params[0]]["used_at"] = delivery.now()
        elif q.startswith("update delivery_verifications set revoked_at="):
            for value in self.verifications.values():
                if value["assignment_id"] == params[0] and not value["used_at"] and not value["revoked_at"]:
                    value["revoked_at"] = delivery.now()
        else:
            raise AssertionError("Unhandled update: " + q)
        return 1


class DeliveryLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.db = MemoryDeliveryDB()
        self.patches = [patch.object(delivery, "transaction", self.db.transaction),
            patch.object(delivery, "execute_query", self.db.query), patch.object(delivery, "execute_update", self.db.update),
            patch.object(delivery, "audit"), patch.object(delivery, "notify"),
            patch("app.supply.service.record_booking_movement", create=True)]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        self.movement = self.patches[-1].target.record_booking_movement

    def assigned(self):
        return delivery.assign(12, 7, ADMIN)

    def dispatched(self):
        self.assigned()
        delivery.transition(12, "agent_accepted", AGENT)
        delivery.consumer_decision(12, True, CONSUMER)
        delivery.transition(12, "out_for_delivery", AGENT)
        return delivery.issue_verification(12, CONSUMER)

    def test_full_verified_delivery_preserves_booking_status_enum(self):
        secret = self.dispatched()
        result = delivery.complete(12, AGENT, secret["otp"], assignment_id=secret["assignment_id"])
        self.assertEqual(result["state"], "delivered")
        self.assertEqual(self.db.booking["status"], "allocated")
        self.assertEqual(self.db.booking["delivery_status"], "delivered")
        self.assertIsNotNone(self.db.verifications[1]["used_at"])
        self.assertEqual([args[0][1] for args in self.movement.call_args_list], ["dispatched", "delivered"])
        self.assertEqual([event[3] for event in self.db.events], ["assigned", "agent_accepted", "consumer_approved", "out_for_delivery", "delivered"])

    def test_agent_cannot_skip_acceptance_or_consumer_approval(self):
        self.assigned()
        for state in ("out_for_delivery", "delivered", "consumer_approved"):
            with self.assertRaises(HTTPException):
                delivery.transition(12, state, AGENT)
        self.movement.assert_not_called()

    def test_agent_cannot_approve_themselves(self):
        self.assigned()
        with self.assertRaises(HTTPException) as caught:
            delivery.consumer_decision(12, True, AGENT)
        self.assertEqual(caught.exception.status_code, 403)

    def test_consumer_rejection_requires_new_assignment(self):
        self.assigned()
        delivery.transition(12, "agent_accepted", AGENT)
        delivery.consumer_decision(12, False, CONSUMER, "Please send another approved agent.")
        self.assertIsNone(self.db.booking["agent_id"])
        self.assertEqual(self.db.booking["delivery_status"], "reassignment_required")
        result = delivery.assign(12, 8, ADMIN)
        self.assertEqual(result["assignment_id"], 2)
        self.assertEqual(self.db.assignments[1]["consumer_approval"], "rejected")

    def test_cross_agency_assignment_denied(self):
        self.db.agents[7]["agency_id"] = 9
        with self.assertRaises(HTTPException):
            self.assigned()
        self.assertEqual(self.db.assignments, {})

    def test_cross_agency_admin_denied(self):
        with self.assertRaises(HTTPException) as caught:
            delivery.assign(12, 7, {**ADMIN, "agency_id": 9})
        self.assertEqual(caught.exception.status_code, 403)

    def test_unapproved_agent_is_not_assignable(self):
        self.db.agents[7]["approval_status"] = "pending"
        with self.assertRaises(HTTPException):
            self.assigned()
        self.assertIsNone(self.db.booking["current_assignment_id"])

    def test_unavailable_agent_is_not_assignable(self):
        self.db.agents[7]["availability"] = False
        with self.assertRaises(HTTPException):
            self.assigned()

    def test_otp_attempts_commit_and_lock(self):
        secret = self.dispatched()
        wrong = "000000" if secret["otp"] != "000000" else "111111"
        for _ in range(6):
            with self.assertRaises(HTTPException):
                delivery.complete(12, AGENT, wrong)
        self.assertEqual(self.db.verifications[1]["attempts"], 5)
        with self.assertRaises(HTTPException):
            delivery.complete(12, AGENT, secret["otp"])
        with self.assertRaises(HTTPException) as caught:
            delivery.issue_verification(12, CONSUMER)
        self.assertEqual(caught.exception.status_code, 429)
        self.assertEqual(self.db.booking["delivery_status"], "out_for_delivery")

    def test_expired_otp_cannot_complete(self):
        secret = self.dispatched()
        self.db.verifications[1]["expires_at"] = delivery.now() - timedelta(seconds=1)
        with self.assertRaises(HTTPException) as caught:
            delivery.complete(12, AGENT, secret["otp"])
        self.assertIn("expired", caught.exception.detail)

    def test_verification_retrieval_stable_and_no_plaintext_in_storage(self):
        secret = self.dispatched()
        again = delivery.issue_verification(12, CONSUMER)
        self.assertEqual(secret, again)
        self.assertNotIn("otp", self.db.verifications[1])
        self.assertNotIn("qr_token", self.db.verifications[1])
        self.assertNotEqual(secret["otp"], self.db.verifications[1]["otp_hash"])

    def test_only_owner_can_retrieve_verification(self):
        self.dispatched()
        for actor in (AGENT, ADMIN, {**CONSUMER, "id": 99}):
            with self.assertRaises(HTTPException):
                delivery.issue_verification(12, actor)

    def test_qr_completion_uses_same_service_and_replay_is_rejected(self):
        secret = self.dispatched()
        self.assertEqual(delivery.complete_qr(secret["qr_token"], AGENT)["state"], "delivered")
        with self.assertRaises(HTTPException):
            delivery.complete_qr(secret["qr_token"], AGENT)

    def test_other_agent_cannot_use_qr(self):
        secret = self.dispatched()
        with self.assertRaises(HTTPException):
            delivery.complete_qr(secret["qr_token"], {**AGENT, "id": 8})

    def test_legacy_qr_cannot_complete(self):
        with self.assertRaises(HTTPException):
            delivery.complete_qr("a" * 64, AGENT)

    def test_old_assignment_verification_is_rejected(self):
        secret = self.dispatched()
        with self.assertRaises(HTTPException):
            delivery.complete(12, AGENT, secret["otp"], assignment_id=999)
        self.assertIsNone(self.db.verifications[1]["used_at"])

    def test_concurrent_claim_does_not_double_assign(self):
        results = []
        def claim(agent):
            try:
                results.append(delivery.assign(12, agent["id"], agent, claim=True))
            except HTTPException as exc:
                results.append(exc.status_code)
        threads = [threading.Thread(target=claim, args=(actor,)) for actor in (AGENT, {**AGENT, "id": 8})]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(self.db.assignments), 1)
        self.assertEqual(sum(isinstance(result, dict) for result in results), 1)

    def test_lock_order_matches_inventory(self):
        self.assigned()
        selects = [sql for sql, _ in self.db.calls if "for update" in sql]
        self.assertIn("from agencies", selects[0])
        self.assertIn("from bookings", selects[1])

    def test_approval_timeout_never_auto_approves(self):
        self.assigned()
        delivery.transition(12, "agent_accepted", AGENT)
        self.db.assignments[1]["approval_deadline"] = delivery.now() - timedelta(seconds=1)
        with self.assertRaises(HTTPException):
            delivery.consumer_decision(12, True, CONSUMER)
        delivery.expire_approval(12, AGENT)
        self.assertIsNone(self.db.booking["agent_id"])
        self.assertEqual(self.db.assignments[1]["consumer_approval"], "pending")

    def test_failed_delivery_requires_operator_stock_return(self):
        self.dispatched()
        delivery.transition(12, "failed", AGENT, "Household was unavailable.")
        self.assertEqual([args[0][1] for args in self.movement.call_args_list], ["dispatched"])
        with self.assertRaises(HTTPException):
            delivery.assign(12, 8, ADMIN, "Try a different agent.")
        with self.assertRaises(HTTPException):
            delivery.confirm_return(12, AGENT, "Returned.")
        delivery.confirm_return(12, ADMIN, "Full cylinders received at agency.")
        delivery.assign(12, 8, ADMIN)
        self.assertEqual(self.db.booking["agent_id"], 8)

    def test_cancelled_booking_cannot_complete(self):
        secret = self.dispatched()
        self.db.booking["status"] = "cancelled"
        with self.assertRaises(HTTPException):
            delivery.complete(12, AGENT, secret["otp"])


class DeliveryAPITests(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(delivery_router)
        self.app.include_router(qr_router)
        self.client = TestClient(self.app)

    def test_old_qr_routes_require_authentication(self):
        self.assertEqual(self.client.get("/qr/12").status_code, 401)
        self.assertEqual(self.client.post("/qr/generate", json={"booking_id": 12}).status_code, 401)
        self.assertEqual(self.client.post("/qr/scan", json={"token": "a" * 64}).status_code, 401)

    def test_pending_agents_cannot_get_assignments_or_pool(self):
        self.app.dependency_overrides[principal] = lambda: {**AGENT, "approval_status": "pending"}
        with patch.object(profiles, "list_agent_bookings") as listing:
            self.assertEqual(self.client.get("/agent/bookings").status_code, 403)
            self.assertEqual(self.client.get("/agent/bookings/available").status_code, 403)
            listing.assert_not_called()

    def test_delivered_status_patch_cannot_bypass_otp(self):
        self.app.dependency_overrides[principal] = lambda: AGENT
        with patch.object(delivery, "transition") as transition:
            response = self.client.patch("/agent/bookings/12/status", json={"status": "delivered"})
            self.assertEqual(response.status_code, 409)
            transition.assert_not_called()

    def test_consumer_cannot_call_agent_completion(self):
        self.app.dependency_overrides[principal] = lambda: CONSUMER
        response = self.client.post("/agent/bookings/12/complete", json={"assignment_id": 1, "code": "123456"})
        self.assertEqual(response.status_code, 403)

    def test_client_cannot_spoof_qr_agent_identity(self):
        self.app.dependency_overrides[principal] = lambda: AGENT
        response = self.client.post("/qr/scan", json={"token": "a" * 64, "action": "mark_delivered", "agent_id": 8})
        self.assertEqual(response.status_code, 403)

    def test_approval_supports_dashboard_contract(self):
        self.app.dependency_overrides[principal] = lambda: ADMIN
        with patch.object(profiles, "review_agent", return_value={"approval_status": "approved"}) as review:
            response = self.client.patch("/admin/delivery-agents/7/approval", json={"status": "approved"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(review.call_args.args[1], "approved")

    def test_viewer_cannot_approve_agents(self):
        self.app.dependency_overrides[principal] = lambda: {**ADMIN, "role": "viewer"}
        response = self.client.patch("/admin/delivery-agents/7/approval", json={"status": "approved"})
        self.assertEqual(response.status_code, 403)


class DeliverySchemaAndSupportTests(unittest.TestCase):
    def test_non_latin_agent_names_are_supported(self):
        agent = schemas.DeliveryAgentCreate(full_name="\u0ca8\u0cb5\u0ca8\u0cc0\u0ca4\u0ccd", phone="9876543210", agency_id=1, password="StrongPass1!")
        self.assertTrue(agent.full_name)

    def test_other_consumers_and_agencies_cannot_read_ticket(self):
        ticket = {"consumer_id": 3, "agent_id": None, "agency_id": 1, "owner_agency_id": 1}
        self.assertIs(ticket_access(CONSUMER, ticket), ticket)
        for actor in ({**CONSUMER, "id": 4}, AGENT, {**ADMIN, "agency_id": 2}):
            with self.assertRaises(HTTPException):
                ticket_access(actor, ticket)

    def test_registration_always_pending_and_unavailable(self):
        new_agent = {"agent_id": 7, "approval_status": "pending", "availability": False}
        with patch.object(profiles, "transaction", MemoryDeliveryDB().transaction), \
                patch.object(profiles, "execute_query", side_effect=[[{"agency_id": 1, "is_active": True}], 7]) as query, \
                patch.object(profiles, "get_agent_by_phone", return_value=None), \
                patch.object(profiles, "get_agent_by_id", return_value=new_agent), \
                patch.object(profiles, "audit"), patch.object(delivery, "notify_admins"), \
                patch("app.auth.service.hash_password", return_value="not-a-real-hash"):
            result = profiles.create_delivery_agent("Asha Rao", "9876543210", 1, "StrongPass1!")
        self.assertEqual(result["approval_status"], "pending")
        insert = query.call_args_list[1].args[0]
        self.assertIn("TRUE,'pending',FALSE", insert)

    def test_migration_does_not_auto_approve_or_delete_agents(self):
        path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "v003_delivery.py"
        spec = importlib.util.spec_from_file_location("delivery_migration_test", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        statements = []
        def execute(sql, *args, **kwargs):
            statements.append(sql.lower())
            return []
        module.migrate(execute, lambda *args: None, lambda *args, **kwargs: None)
        self.assertFalse(any("update delivery_agents" in sql or "delete " in sql for sql in statements))


if __name__ == "__main__":
    unittest.main()
