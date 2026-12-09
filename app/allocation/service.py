from datetime import date, datetime

from app.database import execute_query, execute_update, transaction
from app.core.events import audit, notify
from app.allocation.simulation import allocation_plan, CLASSES
from app.supply.service import lock_agency, reserve_stock


def is_crisis_active(agency_id):
    return bool(execute_query("SELECT crisis_id FROM crisis_events WHERE agency_id=%s AND is_active=TRUE", (agency_id,)))


def activate_crisis(agency_id, threshold, notes=None, actor=None):
    with transaction():
        lock_agency(agency_id)
        if is_crisis_active(agency_id):
            raise ValueError("Crisis mode is already active.")
        crisis_id = execute_query("""INSERT INTO crisis_events (agency_id,threshold_cylinders,is_active,notes)
            VALUES (%s,%s,TRUE,%s)""", (agency_id, threshold, notes), fetch=False)
        audit(actor or {}, "crisis.activated", "agency", agency_id, {"crisis_id": crisis_id, "threshold": threshold, "notes": notes})
        return {"agency_id": agency_id, "is_active": True, "message": "Crisis mode activated."}


def resolve_crisis(agency_id, actor=None):
    with transaction():
        lock_agency(agency_id)
        if not is_crisis_active(agency_id):
            raise ValueError("No active crisis for this agency.")
        execute_update("UPDATE crisis_events SET is_active=FALSE,resolved_at=NOW() WHERE agency_id=%s AND is_active=TRUE", (agency_id,))
        audit(actor or {}, "crisis.resolved", "agency", agency_id)
        return {"agency_id": agency_id, "is_active": False, "message": "Crisis mode resolved."}


def get_crisis_status(agency_id):
    rows = execute_query("SELECT * FROM crisis_events WHERE agency_id=%s ORDER BY triggered_at DESC,crisis_id DESC LIMIT 1", (agency_id,))
    return rows[0] if rows else {"agency_id": agency_id, "is_active": False}


def get_policy(agency_id):
    rows = execute_query("SELECT * FROM agency_allocation_settings WHERE agency_id=%s", (agency_id,))
    policy = rows[0] if rows else {"agency_id": agency_id, "ageing_rate": 0.02, "version": 0}
    classes = execute_query("SELECT consumer_type,priority_rank,max_cylinders,crisis_max FROM priority_policies ORDER BY priority_rank")
    return {**policy, "classes": classes}


def update_policy(agency_id, ageing_rate, notes, actor):
    with transaction():
        lock_agency(agency_id)
        existing = get_policy(agency_id)
        version = existing["version"] + 1
        execute_query("""INSERT INTO agency_allocation_settings (agency_id,ageing_rate,version) VALUES (%s,%s,%s)
            ON DUPLICATE KEY UPDATE ageing_rate=VALUES(ageing_rate),version=VALUES(version)""",
            (agency_id, ageing_rate, version), fetch=False)
        execute_query("""INSERT INTO allocation_policy_versions (agency_id,version,ageing_rate,changed_by,notes)
            VALUES (%s,%s,%s,%s,%s)""", (agency_id, version, ageing_rate, actor["id"], notes), fetch=False)
        audit(actor, "allocation.policy_changed", "agency", agency_id, {"version": version, "ageing_rate": ageing_rate, "notes": notes})
        return get_policy(agency_id)


def run_allocation(agency_id, actor):
    """Serialize every stock change with an agency lock. Never split invoice rows."""
    with transaction():
        lock_agency(agency_id)
        crisis = is_crisis_active(agency_id)
        policy = get_policy(agency_id)
        policies = {row["consumer_type"]: row for row in policy["classes"]}
        if set(policies) != set(CLASSES):
            raise ValueError("Allocation policies must define all three consumer classes.")
        # Capture one DB date for the entire run, including all ageing calculations.
        today = execute_query("SELECT CURDATE() today")[0]["today"]
        if isinstance(today, str):
            today = date.fromisoformat(today)
        pending = execute_query("""SELECT b.booking_id,b.consumer_id,b.agency_id,b.cylinders_requested,
            b.allocated_quantity,b.booking_date,c.consumer_type,c.full_name consumer_name
            FROM bookings b JOIN consumers c ON c.consumer_id=b.consumer_id
            WHERE b.agency_id=%s AND b.status IN ('pending','approved') AND c.is_active=TRUE
            ORDER BY b.booking_id FOR UPDATE""", (agency_id,))
        batches = execute_query("""SELECT stock_id,cylinders_available FROM supply_stock
            WHERE agency_id=%s AND cylinders_available>0 ORDER BY supply_date,stock_id FOR UPDATE""", (agency_id,))
        initial_stock = sum(row["cylinders_available"] for row in batches)
        prepared = []
        for row in pending:
            booking_date = row["booking_date"]
            if isinstance(booking_date, datetime):
                booking_date = booking_date.date()
            elif isinstance(booking_date, str):
                booking_date = date.fromisoformat(booking_date)
            if booking_date > today:
                raise ValueError("A pending booking has a future booking date; correct it before allocation.")
            if not 0 <= row["allocated_quantity"] < row["cylinders_requested"]:
                raise ValueError("Invalid pending reservation; reconciliation required.")
            prepared.append({**row, "booking_date": booking_date.isoformat(),
                             "waiting_days": (today - booking_date).days,
                             "priority_rank": policies[row["consumer_type"]]["priority_rank"]})
        decisions, remaining = allocation_plan(
            prepared, initial_stock, crisis_mode=crisis,
            crisis_caps={kind: policies[kind]["crisis_max"] for kind in CLASSES},
            ageing_rate=float(policy["ageing_rate"]), partial=True,
        )
        fully_allocated = partial_count = quantity = 0
        for decision in decisions:
            take = decision["allocated_qty"]
            if not take:
                continue
            reserved = reserve_stock(decision, batches, take, decision["effective_priority_score"], actor)
            is_full = reserved == decision["cylinders_requested"]
            fully_allocated += int(is_full)
            partial_count += int(not is_full)
            quantity += take
            audit(actor, "booking.allocated" if is_full else "booking.partially_reserved", "booking", decision["booking_id"],
                  {"quantity_reserved": take, "total_reserved": reserved, "policy_version": policy["version"],
                   "ageing_rate": float(policy["ageing_rate"]), "score": decision["effective_priority_score"],
                   "crisis_mode": crisis, "reason": decision["reason"]})
            notify("consumer", decision["consumer_id"], "Stock allocated" if is_full else "Partial stock reservation",
                   f"{reserved} of {decision['cylinders_requested']} cylinders reserved. " +
                   ("Your booking can proceed to dispatch assignment." if is_full else "The booking waits for the remaining stock; charges and original date are unchanged."),
                   decision["booking_id"])
        summary = {"agency_id": agency_id, "crisis_mode": crisis, "stock_before": initial_stock,
                   "stock_remaining": remaining, "bookings_allocated": fully_allocated,
                   "bookings_partially_reserved": partial_count,
                   "bookings_skipped": sum(d["allocated_qty"] == 0 for d in decisions),
                   "allocated": fully_allocated, "allocated_qty": quantity, "decisions": decisions,
                   "policy_version": policy["version"], "simulation_date": today.isoformat(),
                   "message": f"{fully_allocated} fully allocated; {partial_count} partially reserved."}
        audit(actor, "allocation.run", "agency", agency_id, {k: v for k, v in summary.items() if k != "decisions"})
        return summary


def detect_shortage(agency_id):
    # A read endpoint never creates alerts; callers may explicitly persist operational events.
    demand = execute_query("""SELECT COALESCE(SUM(cylinders_requested-allocated_quantity),0) total
        FROM bookings WHERE agency_id=%s AND status IN ('pending','approved')""", (agency_id,))[0]["total"]
    supply = execute_query("SELECT COALESCE(SUM(cylinders_available),0) total FROM supply_stock WHERE agency_id=%s", (agency_id,))[0]["total"]
    return {"agency_id": agency_id, "demand": demand, "supply": supply,
            "shortage": max(0, demand - supply), "is_shortage": demand > supply}


def get_all_shortages(agency_id=None):
    where = "WHERE a.agency_id=%s" if agency_id is not None else ""
    params = (agency_id,) if agency_id is not None else ()
    rows = execute_query(f"""SELECT a.agency_id,a.agency_name,a.region,
        COALESCE(d.demand,0) AS demand, COALESCE(s.supply,0) AS supply
        FROM agencies a
        LEFT JOIN (
            SELECT agency_id, SUM(cylinders_requested-allocated_quantity) AS demand
            FROM bookings WHERE status IN ('pending','approved') GROUP BY agency_id
        ) d ON d.agency_id=a.agency_id
        LEFT JOIN (
            SELECT agency_id, SUM(cylinders_available) AS supply
            FROM supply_stock GROUP BY agency_id
        ) s ON s.agency_id=a.agency_id
        {where} ORDER BY a.agency_id""", params)
    results = []
    for row in rows:
        demand = int(row["demand"] or 0)
        supply = int(row["supply"] or 0)
        if demand > supply:
            results.append({**row, "demand": demand, "supply": supply, "shortage": demand - supply, "is_shortage": True})
    return results


def get_demand_supply_report(agency_id=None):
    where = "WHERE a.agency_id=%s" if agency_id is not None else ""
    params = (agency_id,) if agency_id is not None else ()
    return execute_query(f"""SELECT a.agency_id,a.agency_name,c.consumer_type,
        COALESCE(SUM(CASE WHEN b.status IN ('pending','approved') THEN b.cylinders_requested-b.allocated_quantity ELSE 0 END),0) demand_total,
        (SELECT COALESCE(SUM(s.cylinders_available),0) FROM supply_stock s WHERE s.agency_id=a.agency_id) supply_total
        FROM agencies a LEFT JOIN consumers c ON c.agency_id=a.agency_id
        LEFT JOIN bookings b ON b.consumer_id=c.consumer_id AND b.agency_id=a.agency_id
        {where} GROUP BY a.agency_id,a.agency_name,c.consumer_type""", params)


def live_snapshot(agency_id):
    """Anonymized operational queue snapshot for Algorithm Lab dry-run comparisons."""
    crisis = is_crisis_active(agency_id)
    policy = get_policy(agency_id)
    policies = {row["consumer_type"]: row for row in policy["classes"]}
    today = execute_query("SELECT CURDATE() today")[0]["today"]
    if isinstance(today, str):
        today = date.fromisoformat(today)
    stock = execute_query("SELECT COALESCE(SUM(cylinders_available),0) AS total FROM supply_stock WHERE agency_id=%s", (agency_id,))[0]["total"]
    pending = execute_query("""SELECT b.booking_id,b.cylinders_requested,b.allocated_quantity,b.booking_date,c.consumer_type
        FROM bookings b JOIN consumers c ON c.consumer_id=b.consumer_id
        WHERE b.agency_id=%s AND b.status IN ('pending','approved') AND c.is_active=TRUE
        ORDER BY b.booking_date, b.booking_id LIMIT 5000""", (agency_id,))
    bookings = []
    for idx, row in enumerate(pending, start=1):
        bdate = row["booking_date"]
        if isinstance(bdate, datetime):
            bdate = bdate.date()
        elif isinstance(bdate, str):
            bdate = date.fromisoformat(bdate)
        remaining_qty = max(1, int(row["cylinders_requested"]) - int(row["allocated_quantity"] or 0))
        bookings.append({
            "booking_id": int(row["booking_id"]),
            "consumer_name": f"{row['consumer_type'].title()} request #{idx}",
            "consumer_type": row["consumer_type"],
            "cylinders_requested": remaining_qty,
            "booking_date": min(bdate, today).isoformat(),
        })
    return {
        "agency_id": agency_id,
        "available_stock": int(stock or 0),
        "simulation_date": today.isoformat(),
        "crisis_mode": crisis,
        "ageing_rate": float(policy["ageing_rate"]),
        "crisis_caps": {kind: policies[kind]["crisis_max"] for kind in CLASSES if kind in policies},
        "bookings": bookings,
        "anonymized": True,
    }


def sweep_maintenance(agency_id=None, actor=None):
    """Expire overdue 24h consumer approvals and record daily shortage snapshots."""
    from app.delivery import service as delivery_svc
    where = "AND b.agency_id=%s" if agency_id is not None else ""
    params = (agency_id,) if agency_id is not None else ()
    overdue = execute_query(f"""SELECT d.booking_id
        FROM delivery_assignments d JOIN bookings b ON b.booking_id=d.booking_id
        WHERE d.state='agent_accepted' AND d.approval_deadline IS NOT NULL
          AND d.approval_deadline <= UTC_TIMESTAMP() AND b.current_assignment_id=d.assignment_id {where}
        LIMIT 200""", params)
    expired_bookings = []
    for row in overdue:
        try:
            delivery_svc.expire_approval(row["booking_id"], actor or {"kind": "admin", "id": None, "role": "superadmin"})
            expired_bookings.append(row["booking_id"])
        except Exception:
            pass
    shortages = get_all_shortages(agency_id)
    for item in shortages:
        execute_query("""INSERT INTO shortage_alerts (agency_id, demand_total, supply_total, alert_date, is_resolved)
            VALUES (%s, %s, %s, CURDATE(), FALSE)
            ON DUPLICATE KEY UPDATE demand_total=VALUES(demand_total), supply_total=VALUES(supply_total), is_resolved=FALSE""",
            (item["agency_id"], item["demand"], item["supply"]), fetch=False)
    return {"expired_approvals": expired_bookings, "shortages_recorded": len(shortages)}


def get_allocation_history(agency_id=None, page=1, page_size=20):
    where = "WHERE b.agency_id=%s" if agency_id is not None else ""
    params = (agency_id,) if agency_id is not None else ()
    total = execute_query(f"SELECT COUNT(*) t FROM allocations al JOIN bookings b ON b.booking_id=al.booking_id {where}", params)[0]["t"]
    rows = execute_query(f"""SELECT al.*,b.agency_id,c.full_name,c.consumer_type,a.agency_name
        FROM allocations al JOIN bookings b ON b.booking_id=al.booking_id JOIN consumers c ON c.consumer_id=b.consumer_id
        JOIN agencies a ON a.agency_id=b.agency_id {where}
        ORDER BY al.allocated_at DESC,al.allocation_id DESC LIMIT %s OFFSET %s""", params + (page_size, (page - 1) * page_size))
    return {"total": total, "page": page, "page_size": page_size, "results": rows}
