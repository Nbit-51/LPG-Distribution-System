"""Deterministic allocation calculations. This module never imports database code."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CLASSES = ("domestic", "essential", "commercial")
PRIORITY_RANK = {name: index + 1 for index, name in enumerate(CLASSES)}


class CrisisCaps(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domestic: int = Field(2, ge=0, le=1000000)
    essential: int = Field(2, ge=0, le=1000000)
    commercial: int = Field(0, ge=0, le=1000000)


class MockBooking(BaseModel):
    model_config = ConfigDict(extra="forbid")
    booking_id: int = Field(ge=1, strict=True)
    consumer_name: str = Field(min_length=1, max_length=120)
    consumer_type: Literal["domestic", "essential", "commercial"]
    cylinders_requested: int = Field(ge=1, le=1000000, strict=True)
    booking_date: date
    waiting_days: int | None = Field(None, ge=0, le=365000)

    @field_validator("consumer_name")
    @classmethod
    def name_not_blank(cls, value):
        if not value.strip():
            raise ValueError("Consumer name cannot be blank.")
        return value.strip()


class SimulationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    available_stock: int = Field(ge=0, le=1000000000, strict=True)
    crisis_mode: bool = False
    simulation_date: date = Field(default_factory=date.today)
    ageing_rate: float = Field(0.02, ge=0, le=10, allow_inf_nan=False)
    crisis_caps: CrisisCaps = Field(default_factory=CrisisCaps)
    fcfs_partial: bool = False
    smart_partial: bool = True
    starvation_threshold_days: int = Field(50, ge=1, le=365000)
    bookings: list[MockBooking] = Field(default_factory=list, max_length=5000)

    @model_validator(mode="after")
    def valid_dataset(self):
        ids = [booking.booking_id for booking in self.bookings]
        if len(ids) != len(set(ids)):
            raise ValueError("Booking IDs must be unique.")
        if any(booking.booking_date > self.simulation_date for booking in self.bookings):
            raise ValueError("Booking dates cannot be after the simulation date.")
        return self


def priority_score(rank, waiting_days, ageing_rate=0.02):
    return round(float(rank) - float(ageing_rate) * max(0, waiting_days), 8)


def allocation_plan(bookings, stock, *, crisis_mode=False, crisis_caps=None,
                    ageing_rate=0.02, algorithm="smart", partial=True):
    """Each row includes waiting_days; caller controls the reference date."""
    caps = crisis_caps or dict(zip(CLASSES, (2, 2, 0)))
    rows = []
    for booking in bookings:
        item = dict(booking)
        item["effective_priority_score"] = priority_score(
            item.get("priority_rank", PRIORITY_RANK[item["consumer_type"]]),
            item["waiting_days"], ageing_rate,
        )
        rows.append(item)
    if algorithm == "smart":
        rows.sort(key=lambda b: (b["effective_priority_score"], b["booking_date"], b["booking_id"]))
    else:
        rows.sort(key=lambda b: (b["booking_date"], b["booking_id"]))
    remaining = stock
    decisions = []
    for booking in rows:
        requested = booking["cylinders_requested"]
        already = booking.get("allocated_quantity", 0)
        limit = min(requested, caps[booking["consumer_type"]]) if crisis_mode else requested
        eligible = max(0, limit - already)
        demand = max(0, requested - already)
        take = min(eligible, remaining)
        if not partial and take < eligible:
            take = 0
        notes = []
        if limit < requested:
            notes.append(f"Crisis cap {limit}; already reserved {already}")
        if eligible == 0:
            notes.append("No quantity eligible under current cap")
        elif take == 0:
            notes.append("Insufficient stock" if partial else "All-or-nothing stock constraint")
        elif take < demand:
            notes.append("Partial reservation; original request remains unchanged")
        else:
            notes.append("Allocated in full")
        remaining -= take
        decisions.append({
            **booking, "requested_qty": requested, "allocated_qty": take,
            "eligible_qty": eligible, "unserved_qty": demand - take,
            "stock_after": remaining, "is_crisis_capped": limit < requested,
            "crisis_split_qty": max(0, requested - limit),
            "is_shortage_split": 0 < take < eligible,
            "shortage_split_qty": max(0, eligible - take),
            "status": "full" if take == demand else "partial" if take else "unserved",
            "reason": "; ".join(notes),
        })
    return decisions, remaining


def _metrics(decisions, initial_stock, threshold):
    total = sum(row["requested_qty"] for row in decisions)
    allocated = sum(row["allocated_qty"] for row in decisions)
    ratios = [row["allocated_qty"] / row["requested_qty"] for row in decisions]
    square_sum = sum(value * value for value in ratios)
    jain = sum(ratios) ** 2 / (len(ratios) * square_sum) if square_sum else None
    waiting = {}
    for name, selected in (
        ("served", [r for r in decisions if r["allocated_qty"] > 0]),
        ("fully_served", [r for r in decisions if r["status"] == "full"]),
        ("unserved", [r for r in decisions if r["status"] == "unserved"]),
        ("unfulfilled", [r for r in decisions if r["unserved_qty"] > 0]),
    ):
        waiting[name + "_mean_days"] = round(sum(r["waiting_days"] for r in selected) / len(selected), 3) if selected else None
        waiting[name + "_max_days"] = max((r["waiting_days"] for r in selected), default=None)
    per_class = {}
    for kind in CLASSES:
        selected = [row for row in decisions if row["consumer_type"] == kind]
        per_class[kind] = {
            "requested_qty": sum(r["requested_qty"] for r in selected),
            "allocated_qty": sum(r["allocated_qty"] for r in selected),
            "unserved_qty": sum(r["unserved_qty"] for r in selected),
            "fully_served": sum(r["status"] == "full" for r in selected),
            "partially_served": sum(r["status"] == "partial" for r in selected),
            "unserved": sum(r["status"] == "unserved" for r in selected),
        }
    return {
        "requested_qty": total, "allocated_qty": allocated, "unserved_qty": total - allocated,
        "fully_served": sum(r["status"] == "full" for r in decisions),
        "partially_served": sum(r["status"] == "partial" for r in decisions),
        "unserved": sum(r["status"] == "unserved" for r in decisions),
        "utilization": allocated / initial_stock if initial_stock else 0,
        "fulfillment_ratio": allocated / total if total else None,
        "jain_fairness": round(jain, 6) if jain is not None else None,
        "aged_unfulfilled_count": sum(r["waiting_days"] >= threshold and r["unserved_qty"] > 0 for r in decisions),
        "per_class": per_class, "waiting": waiting,
    }


def simulate(body: SimulationInput) -> dict:
    bookings = [
        {**b.model_dump(mode="json"), "waiting_days": (body.simulation_date - b.booking_date).days}
        for b in body.bookings
    ]
    result = {}
    for algorithm, partial in (("fcfs", body.fcfs_partial), ("smart", body.smart_partial)):
        decisions, remaining = allocation_plan(
            bookings, body.available_stock, crisis_mode=body.crisis_mode,
            crisis_caps=body.crisis_caps.model_dump(), ageing_rate=body.ageing_rate,
            algorithm=algorithm, partial=partial,
        )
        metrics = _metrics(decisions, body.available_stock, body.starvation_threshold_days)
        result[algorithm] = {
            "allocated": [r for r in decisions if r["allocated_qty"] > 0],
            "skipped": [r for r in decisions if r["allocated_qty"] == 0],
            "decisions": decisions, "remaining_stock": remaining,
            "allocation_order": [r["booking_id"] for r in decisions],
            "allocated_qty": metrics["allocated_qty"], "unserved_qty": metrics["unserved_qty"],
            "partial_splitting": partial, "metrics": metrics,
        }
    summary = {"available_stock": body.available_stock, "total_requested_qty": sum(b["cylinders_requested"] for b in bookings)}
    for algorithm in ("fcfs", "smart"):
        stats = result[algorithm]
        summary.update({
            f"{algorithm}_allocated_qty": stats["allocated_qty"],
            f"{algorithm}_unserved_qty": stats["unserved_qty"],
            f"{algorithm}_idle_stock": stats["remaining_stock"],
            **{f"{algorithm}_{kind}_qty": stats["metrics"]["per_class"][kind]["allocated_qty"] for kind in CLASSES},
        })
    summary.update({
        "smart_extra_allocated_qty": summary["smart_allocated_qty"] - summary["fcfs_allocated_qty"],
        "smart_extra_domestic_qty": summary["smart_domestic_qty"] - summary["fcfs_domestic_qty"],
        "smart_idle_saved_qty": summary["fcfs_idle_stock"] - summary["smart_idle_stock"],
    })
    return {
        "summary": summary, **result,
        "metadata": {
            "simulation_date": body.simulation_date.isoformat(), "isolated": True,
            "ageing_rate": body.ageing_rate, "crisis_caps": body.crisis_caps.model_dump(),
            "same_splitting_policy": body.fcfs_partial == body.smart_partial,
            "waiting_definition": "Elapsed days at the simulation date, not future delivery latency.",
            "fairness_definition": "Jain index of allocated/requested fractions; null when no booking receives stock.",
            "starvation_note": "Aged unfulfilled requests are a snapshot indicator, not proof of starvation or a liveness guarantee.",
            "allocation_note": "Sequential partial allocation is not proportional distribution across all bookings.",
        },
    }
