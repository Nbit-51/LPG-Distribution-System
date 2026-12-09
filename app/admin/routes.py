from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel
from typing import Optional
from app.database import execute_query, invalidate_static_cache, transaction
from app.auth.service import get_current_admin
from app.consumers.schemas import KYCUpdate
from app.core.access import principal, admin, operator, scope
from app.core.events import audit
from app.auth.service import require_superadmin


router = APIRouter(prefix="/admin", tags=["Admin Dashboard"], dependencies=[Depends(admin)])


# ---------------------------------------------------------------------------
# Dashboard overview
# ---------------------------------------------------------------------------

@router.get("/overview")
def dashboard_overview(user=Depends(admin)):
    """
    Single endpoint that returns everything the admin dashboard needs:
    - total consumers, bookings, agencies
    - stock summary
    - active crises
    - unresolved shortages
    - recent bookings
    """
    from app.admin.operations import overview
    result=overview(user=user)
    return {**result,"crisis_active":bool(execute_query("SELECT crisis_id FROM crisis_events WHERE is_active=TRUE" + (" AND agency_id=%s" if scope(user) is not None else ""),(scope(user),) if scope(user) is not None else ())) }


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

@router.get("/reports/demand-supply")
def report_demand_supply(user=Depends(admin)):
    """Demand vs supply by consumer type per agency."""
    agency_id=scope(user)
    return execute_query("SELECT * FROM vw_demand_supply_report"+(" WHERE agency_id=%s" if agency_id is not None else ""),(agency_id,) if agency_id is not None else ())


@router.get("/reports/allocations")
def report_allocations(
    agency_id: Optional[int] = Query(None),
    user=Depends(admin),
):
    """Allocation summary: how many cylinders went to each consumer type."""
    agency_id=scope(user,agency_id)
    where  = "AND b.agency_id = %s" if agency_id else ""
    params = (agency_id,) if agency_id else ()
    return execute_query(
        f"""SELECT c.consumer_type,
               COUNT(DISTINCT al.booking_id)    AS bookings_allocated,
               SUM(al.cylinders_allocated)       AS cylinders_allocated
            FROM allocations al
            JOIN bookings  b ON al.booking_id = b.booking_id
            JOIN consumers c ON b.consumer_id = c.consumer_id
            WHERE 1=1 {where}
            GROUP BY c.consumer_type
            ORDER BY MIN(al.priority_score)""",
        params,
    )


@router.get("/reports/crisis-history")
def report_crisis(_=Depends(require_superadmin)):
    return execute_query(
        """SELECT ce.*, a.agency_name FROM crisis_events ce
           JOIN agencies a ON ce.agency_id = a.agency_id
           ORDER BY ce.triggered_at DESC"""
    )


@router.get("/reports/shortage-history")
def report_shortages(_=Depends(require_superadmin)):
    return execute_query(
        """SELECT sa.*, a.agency_name FROM shortage_alerts sa
           JOIN agencies a ON sa.agency_id = a.agency_id
           ORDER BY sa.alert_date DESC"""
    )


@router.get("/reports/consumer-summary")
def report_consumers(_=Depends(require_superadmin)):
    """Consumer counts and cylinder totals by type."""
    return execute_query(
        """SELECT consumer_type,
               COUNT(*)                                    AS total_consumers,
               SUM(CASE WHEN is_active THEN 1 ELSE 0 END) AS active,
               SUM(cylinder_quota)                         AS total_quota
           FROM consumers
           GROUP BY consumer_type"""
    )


# ---------------------------------------------------------------------------
# Priority policy management
# ---------------------------------------------------------------------------

@router.get("/policies")
def get_policies(_=Depends(get_current_admin)):
    """View current priority and quota policies."""
    return execute_query("SELECT * FROM priority_policies ORDER BY priority_rank")


class PolicyUpdate(BaseModel):
    max_cylinders: Optional[int] = None
    crisis_max:    Optional[int] = None
    priority_rank: Optional[int] = None


@router.patch("/policies/{consumer_type}")
def update_policy(consumer_type: str, body: PolicyUpdate,
                  user=Depends(principal), _=Depends(require_superadmin)):
    """Update allocation policy for a consumer type."""
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if not fields:
        raise HTTPException(400, "No fields to update.")
    set_clause = ", ".join(f"{k} = %s" for k in fields)
    if any(value<0 for value in fields.values()) or fields.get("priority_rank",1)<1:
        raise HTTPException(400,"Policy values must be nonnegative and rank at least one.")
    import json
    with transaction():
        execute_query(f"UPDATE priority_policies SET {set_clause} WHERE consumer_type = %s",tuple(fields.values()) + (consumer_type,), fetch=False)
        execute_query("INSERT INTO policy_versions(consumer_type,admin_id,policy) VALUES (%s,%s,%s)",(consumer_type,user["id"],json.dumps(fields)),fetch=False)
        audit(user,"policy_updated","policy",consumer_type,fields)
    invalidate_static_cache()
    rows = execute_query(
        "SELECT * FROM priority_policies WHERE consumer_type = %s", (consumer_type,)
    )
    return rows[0] if rows else {}


# ---------------------------------------------------------------------------
# Booking restrictions management
# ---------------------------------------------------------------------------

@router.get("/restrictions")
def get_restrictions(_=Depends(get_current_admin)):
    return execute_query("SELECT * FROM booking_restrictions")


class RestrictionUpdate(BaseModel):
    min_gap_days:        Optional[int] = None
    max_cylinders_month: Optional[int] = None


@router.patch("/restrictions/{consumer_type}")
def update_restriction(consumer_type: str, body: RestrictionUpdate,
                       _=Depends(require_superadmin)):
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if not fields:
        raise HTTPException(400, "No fields to update.")
    if any(value<0 for value in fields.values()):
        raise HTTPException(400,"Restrictions must be nonnegative.")
    set_clause = ", ".join(f"{k} = %s" for k in fields)
    execute_query(
        f"UPDATE booking_restrictions SET {set_clause} WHERE consumer_type = %s",
        tuple(fields.values()) + (consumer_type,), fetch=False,
    )
    invalidate_static_cache()
    rows = execute_query(
        "SELECT * FROM booking_restrictions WHERE consumer_type = %s", (consumer_type,)
    )
    return rows[0] if rows else {}


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------

@router.get("/audit-log")
def audit_log(
    page:      int           = Query(1,  ge=1),
    page_size: int           = Query(20, ge=1, le=100),
    _=Depends(require_superadmin),
):
    total  = execute_query("SELECT COUNT(*) AS t FROM audit_log")[0]["t"]
    offset = (page - 1) * page_size
    rows   = execute_query(
        """SELECT al.*, adm.username FROM audit_log al
           LEFT JOIN admins adm ON al.admin_id = adm.admin_id
           ORDER BY al.logged_at DESC LIMIT %s OFFSET %s""",
        (page_size, offset),
    )
    return {"total": total, "page": page, "page_size": page_size, "results": rows}

@router.patch("/consumers/{consumer_id}/kyc")
def admin_update_kyc(consumer_id: int, body: KYCUpdate, user=Depends(operator)):
    from app.consumers.service import update_kyc_status
    rows = execute_query("SELECT agency_id FROM consumers WHERE consumer_id=%s", (consumer_id,))
    if not rows:
        raise HTTPException(404, "Consumer not found.")
    scope(user, rows[0]["agency_id"])
    try:
        record = update_kyc_status(consumer_id, body.status)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not record:
        raise HTTPException(404, "Consumer not found.")
    audit(user, "kyc_" + body.status, "consumer", consumer_id)
    return record

@router.get("/demand-forecast")
def demand_forecast(agency_id: Optional[int] = Query(None), user=Depends(admin)):
    """
    Predict per-agency or global 7-day demand from 28-day empirical weekday patterns
    and surface intra-region rebalancing transfer suggestions.
    """
    import datetime
    from app.supply.service import get_agency_summary

    scoped_agency = scope(user, agency_id)
    agency_filter = "AND agency_id = %s" if scoped_agency is not None else ""
    params = (scoped_agency,) if scoped_agency is not None else ()
    history = execute_query(
        f"""SELECT booking_date, SUM(cylinders_requested) AS qty
            FROM bookings
            WHERE booking_date >= DATE_SUB(CURDATE(), INTERVAL 28 DAY)
              AND status != 'cancelled' {agency_filter}
            GROUP BY booking_date
            ORDER BY booking_date ASC""",
        params,
    )
    weekday_totals = {}
    weekday_counts = {}
    for row in history:
        bdate = row["booking_date"]
        if isinstance(bdate, datetime.datetime):
            bdate = bdate.date()
        elif isinstance(bdate, str):
            bdate = datetime.date.fromisoformat(bdate)
        wd = bdate.weekday()
        weekday_totals[wd] = weekday_totals.get(wd, 0.0) + float(row["qty"])
        weekday_counts[wd] = weekday_counts.get(wd, 0) + 1

    avg_daily = (sum(float(h["qty"]) for h in history) / len(history)) if history else 0.0
    stocks = get_agency_summary(scoped_agency)
    available_stock = float(sum(float(s.get("total_available") or 0) for s in stocks))

    forecast = []
    total_projected_demand = 0.0
    today = datetime.date.today()
    for i in range(1, 8):
        future_date = today + datetime.timedelta(days=i)
        wd = future_date.weekday()
        if weekday_counts.get(wd, 0) > 0 and avg_daily > 0:
            wd_avg = weekday_totals[wd] / weekday_counts[wd]
            factor = max(0.5, min(1.8, wd_avg / avg_daily))
        else:
            factor = 1.0
        predicted_qty = round(avg_daily * factor, 1)
        forecast.append({
            "date": future_date.strftime("%Y-%m-%d"),
            "day": future_date.strftime("%a"),
            "predicted_qty": predicted_qty,
        })
        total_projected_demand += predicted_qty

    shortage_risk = "Low"
    recommendation_title = "Supply Velocity Healthy"
    recommendation_desc = "Available cylinders are sufficient to meet projected 7-day demand."
    action_required = False
    if available_stock < total_projected_demand:
        shortage_risk = "High"
        recommendation_title = "CRITICAL: Stockout Risk"
        recommendation_desc = (
            f"Projected 7-day demand ({total_projected_demand:.1f} cylinders) exceeds available stock "
            f"({available_stock:.1f}). Review intra-region rebalancing or crisis caps."
        )
        action_required = True
    elif available_stock < total_projected_demand * 1.5 and total_projected_demand > 0:
        shortage_risk = "Medium"
        recommendation_title = "Warning: Thin Supply Headroom"
        recommendation_desc = (
            f"Available stock ({available_stock:.1f}) leaves thin margin over projected 7-day demand "
            f"({total_projected_demand:.1f})."
        )
        action_required = True

    rebalance_suggestions = []
    if user.get("role") == "superadmin":
        all_stocks = stocks if scoped_agency is None else get_agency_summary(None)
        by_region = {}
        for s in all_stocks:
            reg = (s.get("region") or "").strip().lower()
            if reg:
                by_region.setdefault(reg, []).append(s)
        for region_agencies in by_region.values():
            needy = [
                s for s in region_agencies
                if int(s.get("total_available") or 0) <= int(s.get("reorder_threshold") or 50)
            ]
            donors = sorted(
                [
                    s for s in region_agencies
                    if int(s.get("total_available") or 0) > int(s.get("reorder_threshold") or 50) * 1.5
                ],
                key=lambda x: int(x.get("total_available") or 0),
                reverse=True,
            )
            for target in needy:
                deficit = max(1, int(target.get("reorder_threshold") or 50) - int(target.get("total_available") or 0))
                for donor in donors:
                    if donor["agency_id"] == target["agency_id"]:
                        continue
                    surplus = int(donor.get("total_available") or 0) - int(int(donor.get("reorder_threshold") or 50) * 1.5)
                    if surplus <= 0:
                        continue
                    qty = min(deficit, surplus)
                    if qty > 0:
                        rebalance_suggestions.append({
                            "source_agency_id": donor["agency_id"],
                            "source_agency_name": donor["agency_name"],
                            "target_agency_id": target["agency_id"],
                            "target_agency_name": target["agency_name"],
                            "region": target.get("region"),
                            "suggested_quantity": qty,
                            "reason": f"{target['agency_name']} below reorder threshold ({target.get('total_available')}/{target.get('reorder_threshold')})",
                        })
                        break

    return {
        "agency_id": scoped_agency,
        "forecast": forecast,
        "total_projected_demand": round(total_projected_demand, 1),
        "available_stock": available_stock,
        "days_of_supply": round(available_stock / avg_daily, 1) if avg_daily > 0 else None,
        "shortage_risk": shortage_risk,
        "recommendation_title": recommendation_title,
        "recommendation_desc": recommendation_desc,
        "action_required": action_required,
        "rebalance_suggestions": rebalance_suggestions,
    }