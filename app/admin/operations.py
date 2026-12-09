"""Agency-scoped operational read models. Counts are sourced from persisted records."""
from datetime import date
from fastapi import APIRouter, Depends, Query, HTTPException
from app.core.access import admin, operator, scope, booking_access
from app.database import db_session, execute_query
from app.supply.service import get_agency_summary

router=APIRouter(prefix="/operations",tags=["Operations"])


def conditions(user,agency_id,start,end,alias="b"):
    agency_id=scope(user,agency_id)
    if start and end and start>end:
        raise HTTPException(400,"Start date must be before end date.")
    parts,params=[],[]
    if agency_id is not None:
        parts.append(f"{alias}.agency_id=%s");params.append(agency_id)
    if start:
        parts.append(f"{alias}.created_at >= %s");params.append(start)
    if end:
        parts.append(f"{alias}.created_at < DATE_ADD(%s,INTERVAL 1 DAY)");params.append(end)
    return " AND ".join(parts) or "1=1",tuple(params),agency_id


@router.get("/overview")
def overview(agency_id:int|None=None,start:date|None=None,end:date|None=None,user=Depends(admin)):
    where,params,agency_id=conditions(user,agency_id,start,end)
    agency_where="agency_id=%s" if agency_id is not None else "1=1"
    agency_params=(agency_id,) if agency_id is not None else ()
    with db_session(autocommit=False):
        totals=execute_query(f"""SELECT COUNT(*) AS booking_volume,
            COALESCE(SUM(b.status='pending'),0) AS pending_bookings,
            COALESCE(SUM(b.status='allocated' AND COALESCE(b.delivery_status,'pending')!='delivered'),0) AS allocated_bookings,
            COALESCE(SUM(CASE WHEN b.delivery_status='delivered' THEN b.cylinders_requested ELSE 0 END),0) AS delivered_cylinders,
            COALESCE(SUM(b.delivery_status='failed'),0) AS failed_deliveries,
            COALESCE(SUM(CASE WHEN b.delivery_status='out_for_delivery' THEN b.cylinders_requested ELSE 0 END),0) AS dispatched_cylinders,
            COALESCE(SUM(b.delivery_status='delivered'),0) AS completed_bookings
            FROM bookings b WHERE {where}""",params)[0]
        extra=execute_query(f"""SELECT
            (SELECT COALESCE(SUM(cylinders_available),0) FROM supply_stock WHERE {agency_where}) AS available_stock,
            (SELECT COUNT(*) FROM consumers WHERE kyc_status='pending' AND {agency_where}) AS pending_kyc,
            (SELECT COUNT(*) FROM delivery_agents WHERE approval_status='pending' AND {agency_where}) AS pending_agents,
            (SELECT COALESCE(SUM(total_amount),0) FROM invoices WHERE payment_status='pending' AND {agency_where}) AS outstanding_payments,
            (SELECT COALESCE(SUM(w.balance_paise),0) FROM wallet_accounts w JOIN consumers c ON c.consumer_id=w.consumer_id WHERE {'c.agency_id=%s' if agency_id is not None else '1=1'}) AS wallet_liability_paise,
            (SELECT COALESCE(SUM(reserved),0) FROM inventory_balances WHERE {agency_where}) AS reserved_cylinders,
            (SELECT COUNT(*) FROM support_tickets t LEFT JOIN consumers c ON t.consumer_id=c.consumer_id WHERE t.status IN ('open','in_progress') AND {'COALESCE(t.agency_id,c.agency_id)=%s' if agency_id is not None else '1=1'}) AS open_support""",
            agency_params * 7)[0]
        totals.update(extra)
        crises={row["agency_id"] for row in execute_query(f"SELECT DISTINCT agency_id FROM crisis_events WHERE is_active=TRUE AND {agency_where}", agency_params)}
        stocks=[{**s,"available_cylinders":s["total_available"],"crisis_active":s["agency_id"] in crises} for s in get_agency_summary(agency_id)]
        recent=execute_query(f"""SELECT b.*,c.full_name AS consumer_name,c.consumer_type,a.agency_name,da.full_name AS agent_name
            FROM bookings b JOIN consumers c ON c.consumer_id=b.consumer_id JOIN agencies a ON a.agency_id=b.agency_id
            LEFT JOIN delivery_agents da ON da.agent_id=b.agent_id WHERE {where} ORDER BY b.created_at DESC LIMIT 50""",params)
    return {"totals":totals,"stock_summary":stocks,"recent_bookings":recent,"low_stock":[s for s in stocks if s["available_cylinders"]<=s["reorder_threshold"]],"agency_id":agency_id,"start":start,"end":end}


@router.get("/verifications")
def verifications(agency_id:int|None=None,user=Depends(admin)):
    agency_id=scope(user,agency_id)
    where="AND agency_id=%s" if agency_id is not None else ""
    params=(agency_id,) if agency_id is not None else ()
    return {"consumers":execute_query(f"SELECT consumer_id,full_name,phone,agency_id,kyc_doc_type,kyc_status,kyc_submitted_at FROM consumers WHERE kyc_status='pending' {where} ORDER BY kyc_submitted_at",params),
            "agents":execute_query(f"SELECT agent_id,full_name,phone,agency_id,approval_status,created_at FROM delivery_agents WHERE approval_status='pending' {where} ORDER BY created_at",params)}


@router.get("/events")
def events(limit:int=Query(50,ge=1,le=200),user=Depends(admin)):
    # Metadata may concern multiple agencies; global event feed is restricted accordingly.
    if user.get("role")!="superadmin":
        return execute_query("SELECT * FROM platform_events WHERE actor_type='admin' AND actor_id=%s ORDER BY event_id DESC LIMIT %s",(user["id"],limit))
    return execute_query("SELECT * FROM platform_events ORDER BY event_id DESC LIMIT %s",(limit,))


@router.get("/policy-history")
def policy_history(user=Depends(admin)):
    return execute_query("SELECT version_id,consumer_type,admin_id,policy,created_at FROM policy_versions ORDER BY version_id DESC LIMIT 100")


@router.get("/bookings/{booking_id}/delivery-proof")
def delivery_proof(booking_id:int,user=Depends(admin)):
    rows=execute_query("SELECT booking_id,agency_id,consumer_id,agent_id,status,delivery_status FROM bookings WHERE booking_id=%s",(booking_id,))
    booking=booking_access(user,rows[0] if rows else None)
    assignments=execute_query("""SELECT assignment_id,agent_id,state,consumer_approval,consumer_responded_at,
        approval_deadline,reason,created_at,delivered_at FROM delivery_assignments
        WHERE booking_id=%s ORDER BY assignment_id DESC""",(booking_id,))
    # Audit confirmation without exposing the OTP, QR secret or stored hashes.
    confirmations=execute_query("""SELECT assignment_id,expires_at,used_at,revoked_at,attempts
        FROM delivery_verifications WHERE booking_id=%s ORDER BY verification_id DESC""",(booking_id,))
    events=execute_query("""SELECT assignment_id,from_state,to_state,actor_type,actor_id,reason,created_at
        FROM delivery_events WHERE booking_id=%s ORDER BY event_id""",(booking_id,))
    return {"booking":booking,"assignments":assignments,"confirmations":confirmations,"events":events}


@router.post("/maintenance/sweep")
def run_maintenance_sweep(agency_id:int|None=None,user=Depends(operator)):
    from app.allocation.service import sweep_maintenance
    return sweep_maintenance(scope(user,agency_id),actor=user)
