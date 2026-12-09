import threading
import unittest
from contextlib import contextmanager
from datetime import date
from unittest.mock import patch

from fastapi import HTTPException
from app.allocation import service
from app.allocation import routes
from app.allocation.simulation import allocation_plan
from app.core.access import admin, operator
from app.supply import service as inventory
from app.supply import routes as supply_routes
from app.agencies import routes as agency_routes


ADMIN = {"kind": "admin", "id": 9, "agency_id": 3, "role": "agency_admin"}


class AllocationTests(unittest.TestCase):
    def test_cap_is_cumulative_across_runs(self):
        rows = [{"booking_id": 1, "consumer_type": "domestic", "cylinders_requested": 5,
                 "allocated_quantity": 2, "waiting_days": 50, "booking_date": "2026-01-01"}]
        decisions, stock = allocation_plan(rows, 10, crisis_mode=True)
        self.assertEqual(decisions[0]["allocated_qty"], 0)
        self.assertEqual(stock, 10)

    def test_partial_does_not_reset_age_or_change_original_request(self):
        rows = [{"booking_id": 1, "consumer_type": "commercial", "cylinders_requested": 8,
                 "allocated_quantity": 3, "waiting_days": 90, "booking_date": "2026-07-18"}]
        decisions, stock = allocation_plan(rows, 2)
        self.assertEqual(decisions[0]["allocated_qty"], 2)
        self.assertEqual(decisions[0]["requested_qty"], 8)
        self.assertEqual(decisions[0]["booking_date"], rows[0]["booking_date"])
        self.assertEqual(rows[0]["allocated_quantity"], 3)
        self.assertEqual(stock, 0)

    def test_reservation_guard_and_invoice_immutability(self):
        booking = {"booking_id": 1, "agency_id": 3, "cylinders_requested": 8, "allocated_quantity": 2}
        writes = []
        with patch.object(inventory, "execute_update", side_effect=lambda sql, params: writes.append((sql, params)) or 1), patch.object(inventory, "execute_query", return_value=11), patch.object(inventory, "append_movement"):
            reserved = inventory.reserve_stock(booking, [{"stock_id": 7, "cylinders_available": 3}], 3, 1.2, ADMIN)
        self.assertEqual(reserved, 5)
        sql = " ".join(query for query, params in writes)
        self.assertIn("cylinders_available>=%s", sql)
        self.assertNotIn("SET cylinders_requested", sql)
        self.assertNotIn("invoice", sql)
        self.assertEqual(writes[-1][1], (5, "pending", 1))

    def test_failed_stock_guard_aborts_before_booking_update(self):
        with patch.object(inventory, "execute_update", return_value=0) as update, patch.object(inventory, "execute_query") as query:
            with self.assertRaisesRegex(ValueError, "Stock changed"):
                inventory.reserve_stock({"booking_id": 1, "agency_id": 3, "cylinders_requested": 2}, [{"stock_id": 1, "cylinders_available": 3}], 2, 1, ADMIN)
            self.assertEqual(update.call_count, 1)
            query.assert_not_called()

    def test_real_engine_locks_agency_before_pending_and_fifo_batches(self):
        calls = []
        def query(sql, params=(), fetch=True):
            calls.append(sql)
            if "FROM agencies" in sql:
                return [{"agency_id": 3, "is_active": True}]
            if "SELECT CURDATE()" in sql:
                return [{"today": date(2026, 10, 16)}]
            return [] if fetch else 1
        policy = {"version": 0, "ageing_rate": .02, "classes": [{"consumer_type": kind, "priority_rank": i + 1, "crisis_max": 2} for i, kind in enumerate(("domestic", "essential", "commercial"))]}
        with patch.object(service, "transaction", side_effect=lambda: transaction_stub()), patch.object(service, "execute_query", side_effect=query), patch.object(inventory, "execute_query", side_effect=query), patch.object(service, "get_policy", return_value=policy), patch.object(service, "audit"):
            result = service.run_allocation(3, ADMIN)
        lock_queries = [sql for sql in calls if "FOR UPDATE" in sql]
        self.assertIn("agencies", lock_queries[0])
        self.assertIn("bookings", lock_queries[1])
        self.assertIn("ORDER BY supply_date,stock_id FOR UPDATE", lock_queries[2])
        self.assertEqual(result["stock_remaining"], 0)

    def test_concurrent_reservations_cannot_oversell_in_transaction_contract(self):
        # A deterministic adapter exercises the service guard under serialized agency locks.
        # It does not substitute for an InnoDB integration stress test.
        lock = threading.RLock()
        state = {"available": 3, "allocated": 0}
        successes = []
        def update(sql, params):
            if "UPDATE supply_stock" in sql:
                take = params[0]
                if state["available"] < take:
                    return 0
                state["available"] -= take
                state["allocated"] += take
            return 1
        def attempt(identifier):
            with lock:
                try:
                    inventory.reserve_stock({"booking_id": identifier, "agency_id": 3, "cylinders_requested": 2}, [{"stock_id": 1, "cylinders_available": state["available"]}], 2, 1, ADMIN)
                    successes.append(identifier)
                except ValueError:
                    pass
        with patch.object(inventory, "execute_update", side_effect=update), patch.object(inventory, "execute_query", return_value=1), patch.object(inventory, "append_movement"):
            threads = [threading.Thread(target=attempt, args=(n,)) for n in (1, 2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertGreaterEqual(state["available"], 0)
        self.assertEqual(len(successes), 1)


@contextmanager
def transaction_stub():
    yield


class InventoryTransitions(unittest.TestCase):
    def setUp(self):
        self.booking = {"booking_id": 5, "agency_id": 3, "cylinders_requested": 2, "allocated_quantity": 2, "current_assignment_id": 7}

    def test_dispatch_requires_reserved_and_delivery_requires_dispatched(self):
        row = {"reserved": 2, "dispatched": 0, "delivered": 0}
        def query(sql, params=(), fetch=True):
            if "inventory_reservations" in sql:
                return [row]
            return []
        with patch.object(inventory, "transaction", side_effect=lambda: transaction_stub()), patch.object(inventory, "lock_agency"), patch.object(inventory, "execute_query", side_effect=query), patch.object(inventory, "execute_update", return_value=1) as update, patch.object(inventory, "append_movement", return_value=10), patch.object(inventory, "audit"):
            inventory.record_booking_movement(self.booking, "dispatched", ADMIN)
            self.assertIn("reserved=reserved-%s,dispatched=dispatched+%s", update.call_args_list[0].args[0])
            with self.assertRaisesRegex(ValueError, "Insufficient dispatched"):
                inventory.record_booking_movement(self.booking, "delivered", ADMIN)

    def test_duplicate_movement_is_idempotent(self):
        def query(sql, params=(), fetch=True):
            return [{"reserved": 0, "dispatched": 2, "delivered": 0}] if "inventory_reservations" in sql else [{"movement_id": 12, "quantity": 2}]
        with patch.object(inventory, "transaction", side_effect=lambda: transaction_stub()), patch.object(inventory, "lock_agency"), patch.object(inventory, "execute_query", side_effect=query), patch.object(inventory, "execute_update") as update:
            self.assertTrue(inventory.record_booking_movement(self.booking, "dispatched", ADMIN)["duplicate"])
            update.assert_not_called()

    def test_dispatched_cannot_release_as_available(self):
        with patch.object(inventory, "transaction", side_effect=lambda: transaction_stub()), patch.object(inventory, "lock_agency"), patch.object(inventory, "execute_query", return_value=[{"reserved": 0, "dispatched": 2, "delivered": 0}]):
            with self.assertRaisesRegex(ValueError, "cannot be cancelled"):
                inventory.release_booking_inventory(self.booking, ADMIN)

    def test_failed_return_goes_to_reserved_not_available(self):
        def query(sql, params=(), fetch=True):
            return [{"reserved": 0, "dispatched": 2, "delivered": 0}] if "inventory_reservations" in sql else []
        with patch.object(inventory, "transaction", side_effect=lambda: transaction_stub()), patch.object(inventory, "lock_agency"), patch.object(inventory, "execute_query", side_effect=query), patch.object(inventory, "execute_update", return_value=1) as update, patch.object(inventory, "append_movement", return_value=10), patch.object(inventory, "audit"):
            inventory.record_booking_movement(self.booking, "returned", ADMIN)
            sql = " ".join(call.args[0] for call in update.call_args_list)
            self.assertIn("dispatched=dispatched-%s,reserved=reserved+%s", sql)
            self.assertNotIn("supply_stock", sql)

    def test_empty_return_does_not_restock_full_cylinders(self):
        def query(sql, params=(), fetch=True):
            return [{"reserved": 0, "dispatched": 0, "delivered": 2, "empty_returned": 0}] if "inventory_reservations" in sql else []
        with patch.object(inventory, "transaction", side_effect=lambda: transaction_stub()), patch.object(inventory, "lock_agency"), patch.object(inventory, "execute_query", side_effect=query), patch.object(inventory, "execute_update", return_value=1) as update, patch.object(inventory, "append_movement", return_value=10), patch.object(inventory, "audit"):
            inventory.record_booking_movement(self.booking, "empty_returned", ADMIN)
            self.assertFalse(any("supply_stock" in call.args[0] for call in update.call_args_list))


class PermissionTests(unittest.TestCase):
    def test_simulation_route_never_calls_database(self):
        from app.allocation.simulation import SimulationInput
        with patch("app.database.get_connection", side_effect=AssertionError("simulation touched DB")):
            result = routes.simulate_allocation(SimulationInput(available_stock=0))
        self.assertTrue(result["metadata"]["isolated"])

    def test_consumer_cannot_run_allocation_or_manage_supply(self):
        with self.assertRaises(HTTPException) as raised:
            admin({"kind": "consumer", "id": 1, "agency_id": 3})
        self.assertEqual(raised.exception.status_code, 403)

    def test_viewer_cannot_toggle_crisis(self):
        with self.assertRaises(HTTPException) as raised:
            operator({**ADMIN, "role": "viewer"})
        self.assertEqual(raised.exception.status_code, 403)

    def test_agency_admin_is_scoped_and_actor_not_client_supplied(self):
        with patch.object(service, "run_allocation", return_value={"ok": True}) as run:
            with self.assertRaises(HTTPException) as raised:
                routes.run_allocation(4, user=ADMIN)
            self.assertEqual(raised.exception.status_code, 403)
            self.assertTrue(routes.run_allocation(3, user=ADMIN)["ok"])
            run.assert_called_once_with(3, ADMIN)
            import inspect
            self.assertNotIn("admin_id", inspect.signature(routes.run_allocation).parameters)

    def test_history_defaults_to_own_agency(self):
        with patch.object(service, "get_allocation_history", return_value={"results": []}) as history:
            routes.allocation_history(agency_id=None, page=1, page_size=20, user=ADMIN)
            history.assert_called_once_with(3, 1, 20)

    def test_public_agency_list_does_not_allow_inactive_or_sensitive_records(self):
        with patch("app.agencies.service.list_agencies", return_value={"results": []}) as listing:
            agency_routes.list_agencies(page=1, page_size=20, region=None, is_active=False)
            listing.assert_called_once_with(1, 20, None, True, public=True)

    def test_transfer_cannot_escape_agency_scope(self):
        from app.supply.schemas import TransferInput
        with self.assertRaises(HTTPException) as raised:
            supply_routes.transfer(TransferInput(source_agency_id=3, target_agency_id=4, quantity=2, notes="transfer test"), user=ADMIN)
        self.assertEqual(raised.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
