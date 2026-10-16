import ast
import random
import unittest
from datetime import date, timedelta
from pathlib import Path

from pydantic import ValidationError
from app.allocation.simulation import SimulationInput, simulate


def booking(identifier=1, kind="domestic", quantity=2, age=1):
    return {"booking_id": identifier, "consumer_name": f"Consumer {identifier}",
            "consumer_type": kind, "cylinders_requested": quantity,
            "booking_date": (date(2026, 10, 16) - timedelta(days=age)).isoformat()}


def run(rows, stock, **kwargs):
    return simulate(SimulationInput(simulation_date="2026-10-16", bookings=rows, available_stock=stock, **kwargs))


class SimulationTests(unittest.TestCase):
    def test_empty_and_zero_stock_are_defined(self):
        result = run([], 0)
        for key in ("fcfs", "smart"):
            self.assertEqual(result[key]["allocated_qty"], 0)
            self.assertEqual(result[key]["metrics"]["utilization"], 0)
            self.assertIsNone(result[key]["metrics"]["jain_fairness"])
            self.assertIsNone(result[key]["metrics"]["waiting"]["served_mean_days"])

    def test_legacy_summary_and_response_keys(self):
        result = run([booking()], 2)
        self.assertIn("smart_extra_allocated_qty", result["summary"])
        self.assertEqual(result["fcfs"]["allocation_order"], [1])
        self.assertEqual(result["smart"]["allocated"][0]["allocated_qty"], 2)

    def test_dates_override_legacy_waiting_days(self):
        row = {**booking(age=90), "waiting_days": 0}
        result = run([row], 2)
        self.assertEqual(result["smart"]["decisions"][0]["waiting_days"], 90)

    def test_reject_invalid_class_date_duplicate_future_and_blank(self):
        invalid = [
            [booking(), booking()],
            [{**booking(), "consumer_type": "unknown"}],
            [{**booking(), "booking_date": "2026-02-30"}],
            [{**booking(), "booking_date": "2026-10-17"}],
            [{**booking(), "consumer_name": "   "}],
            [{**booking(), "cylinders_requested": -1}],
            [{**booking(), "cylinders_requested": True}],
        ]
        for rows in invalid:
            with self.subTest(rows=rows), self.assertRaises(ValidationError):
                run(rows, 2)

    def test_reject_negative_stock_infinite_ageing_and_oversized_dataset(self):
        for values in ({"available_stock": -1}, {"available_stock": 1.5}, {"available_stock": 0, "ageing_rate": float("nan")},
                       {"available_stock": 0, "bookings": [booking(i + 1) for i in range(5001)]}):
            with self.subTest(values=list(values)), self.assertRaises(ValidationError):
                SimulationInput(**values)

    def test_crisis_caps_apply_to_both_algorithms(self):
        rows = [booking(1, "commercial", 8, 90), booking(2, "essential", 5), booking(3, "domestic", 4)]
        result = run(rows, 100, crisis_mode=True)
        for key in ("fcfs", "smart"):
            allocations = {r["consumer_type"]: r["allocated_qty"] for r in result[key]["decisions"]}
            self.assertEqual(allocations, {"commercial": 0, "essential": 2, "domestic": 2})
            self.assertEqual(result[key]["metrics"]["partially_served"], 2)

    def test_custom_caps_and_splitting_match(self):
        result = run([booking(1, "commercial", 6), booking(2, "domestic", 4)], 3,
                     crisis_mode=True, crisis_caps={"domestic": 1, "essential": 0, "commercial": 3}, fcfs_partial=True)
        for key in ("fcfs", "smart"):
            self.assertLessEqual(next(r for r in result[key]["decisions"] if r["consumer_type"] == "commercial")["allocated_qty"], 3)
            self.assertEqual(result[key]["allocated_qty"], 3)
        self.assertTrue(result["metadata"]["same_splitting_policy"])

    def test_partial_and_full_counts_are_not_conflated(self):
        result = run([booking(quantity=5)], 2)
        self.assertEqual(result["smart"]["metrics"]["fully_served"], 0)
        self.assertEqual(result["smart"]["metrics"]["partially_served"], 1)
        self.assertEqual(result["fcfs"]["metrics"]["unserved"], 1)

    def test_ageing_can_promote_an_old_commercial_booking(self):
        rows = [booking(1, "domestic", 2, 1), booking(2, "commercial", 2, 151)]
        self.assertEqual(run(rows, 2)["smart"]["allocation_order"], [2, 1])
        self.assertEqual(run(rows, 2, ageing_rate=0)["smart"]["allocation_order"], [1, 2])

    def test_stable_ties_use_booking_id_not_input_order(self):
        rows = [booking(3), booking(1), booking(2)]
        result = run(rows, 3)
        self.assertEqual(result["smart"]["allocation_order"], [1, 2, 3])
        self.assertEqual(result["fcfs"]["allocation_order"], [1, 2, 3])

    def test_fcfs_can_have_better_equal_splitting_utilization(self):
        rows = [booking(1, "domestic", 5, 1), booking(2, "commercial", 3, 4), booking(3, "commercial", 3, 3)]
        result = run(rows, 6, smart_partial=False)
        self.assertEqual(result["fcfs"]["allocated_qty"], 6)
        self.assertEqual(result["smart"]["allocated_qty"], 5)
        self.assertEqual(result["summary"]["smart_extra_allocated_qty"], -1)

    def test_jain_uses_fulfillment_fraction_and_includes_zero_service(self):
        result = run([booking(1, quantity=2), booking(2, quantity=4)], 2)
        self.assertEqual(result["smart"]["metrics"]["jain_fairness"], .5)
        result = run([booking(1, quantity=2), booking(2, quantity=4)], 6)
        self.assertEqual(result["smart"]["metrics"]["jain_fairness"], 1)

    def test_aged_unfulfilled_counts_partial_requests(self):
        result = run([booking(quantity=5, age=80)], 2)
        self.assertEqual(result["smart"]["metrics"]["aged_unfulfilled_count"], 1)
        self.assertEqual(result["smart"]["metrics"]["waiting"]["unfulfilled_max_days"], 80)

    def test_is_pure_and_does_not_mutate_input(self):
        body = SimulationInput(available_stock=1, simulation_date="2026-10-16", bookings=[booking()])
        before = body.model_dump_json()
        self.assertEqual(simulate(body), simulate(body))
        self.assertEqual(before, body.model_dump_json())
        source = Path(__file__).resolve().parents[1] / "app" / "allocation" / "simulation.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
        self.assertFalse(any(name.startswith("app.") for name in imports))

    def test_randomized_conservation_and_class_metrics(self):
        generator = random.Random(20261016)
        for _ in range(100):
            rows = [booking(i + 1, generator.choice(["domestic", "essential", "commercial"]), generator.randint(1, 20), generator.randint(0, 200)) for i in range(generator.randint(0, 40))]
            stock = generator.randint(0, 200)
            result = run(rows, stock, crisis_mode=generator.choice([False, True]), fcfs_partial=generator.choice([False, True]))
            for key in ("fcfs", "smart"):
                data = result[key]
                self.assertEqual(data["allocated_qty"] + data["remaining_stock"], stock)
                self.assertEqual(data["allocated_qty"] + data["unserved_qty"], sum(r["cylinders_requested"] for r in rows))
                self.assertEqual(sum(data["metrics"][k] for k in ("fully_served", "partially_served", "unserved")), len(rows))
                self.assertTrue(all(0 <= d["allocated_qty"] <= d["requested_qty"] for d in data["decisions"]))
                self.assertEqual(sum(c["allocated_qty"] for c in data["metrics"]["per_class"].values()), data["allocated_qty"])

    def test_maximum_dataset_is_deterministic(self):
        rows = [booking(i + 1, ("domestic", "essential", "commercial")[i % 3], 1 + i % 10, i % 180) for i in range(5000)]
        first = run(rows, 12000)
        second = run(list(reversed(rows)), 12000)
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
