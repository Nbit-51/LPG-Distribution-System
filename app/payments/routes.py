from fastapi import APIRouter, Depends, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool
from app.core.access import principal, admin, operator, scope
from app.core.events import audit
from app.database import execute_query
from app.payments import service
from app.payments.schemas import OrderCreate, PaymentVerify

router = APIRouter(prefix="/payments", tags=["Sandbox Payments"])


def consumer(user=Depends(principal)):
    if user["kind"] != "consumer":
        raise HTTPException(403, "Consumer access required.")
    return user


def invoke(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.get("/config")
def payment_config(user=Depends(principal)):
    return service.config()


@router.post("/orders", status_code=201)
def create_order(body: OrderCreate, user=Depends(consumer)):
    if body.purpose == "booking" and body.amount_paise is not None:
        raise HTTPException(400, "Booking amounts are calculated only by the server.")
    return invoke(service.create_order, user["id"], body.purpose, body.idempotency_key, body.amount_paise, body.booking_id)


@router.get("/orders/{order_id}")
def get_order(order_id: str, user=Depends(consumer)):
    return service._payment_response(service.get_payment(order_id, user["id"]))


@router.post("/verify")
def verify_payment(body: PaymentVerify, user=Depends(consumer)):
    return invoke(service.verify_callback, user["id"], body.order_id, body.razorpay_payment_id, body.razorpay_signature)


@router.post("/sandbox/orders/{order_id}/capture")
def sandbox_capture(order_id: str, user=Depends(consumer)):
    return invoke(service.sandbox_capture, user["id"], order_id)


@router.post("/webhook")
async def provider_webhook(request: Request):
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 262144:
            raise HTTPException(413, "Webhook payload too large.")
    return await run_in_threadpool(invoke, service.webhook, bytes(raw), request.headers.get("x-razorpay-signature", ""), request.headers.get("x-razorpay-event-id"))


@router.get("/admin")
@router.get("/transactions")
def transactions(agency_id: int | None = None, status: str | None = Query(None, max_length=24),
                 page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100), user=Depends(admin)):
    agency_id = scope(user, agency_id)
    clauses, params = [], []
    if agency_id is not None:
        clauses.append("p.agency_id=%s")
        params.append(agency_id)
    if status:
        clauses.append("p.status=%s")
        params.append(status)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    count = execute_query("SELECT COUNT(*) AS total FROM payments p" + where, tuple(params))[0]["total"]
    rows = execute_query("SELECT p.* FROM payments p" + where + " ORDER BY p.payment_id DESC LIMIT %s OFFSET %s", tuple(params) + (page_size, (page - 1) * page_size))
    return {"results": rows, "total": count, "page": page, "page_size": page_size, "sandbox": True}


@router.post("/{order_id}/reconcile")
def reconcile(order_id: str, user=Depends(operator)):
    rows = execute_query("SELECT * FROM payments WHERE " + ("payment_id=%s" if order_id.isdigit() else "provider_order_id=%s"), (int(order_id) if order_id.isdigit() else order_id,))
    if not rows:
        raise HTTPException(404, "Payment not found.")
    scope(user, rows[0]["agency_id"])
    result = invoke(service.reconcile_payment, rows[0])
    audit(user, "payment.reconciled", "payment", rows[0]["payment_id"])
    return result


@router.get("/my")
def my_payments(page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100), user=Depends(consumer)):
    rows = execute_query("SELECT * FROM payments WHERE consumer_id=%s ORDER BY payment_id DESC LIMIT %s OFFSET %s", (user["id"], page_size, (page - 1) * page_size))
    total = execute_query("SELECT COUNT(*) AS total FROM payments WHERE consumer_id=%s", (user["id"],))[0]["total"]
    refunds = execute_query("SELECT * FROM refunds WHERE consumer_id=%s ORDER BY refund_id DESC LIMIT 100", (user["id"],))
    return {"results": [service._payment_response(row) for row in rows], "refunds": refunds, "total": total, "page": page, "page_size": page_size}


@router.get("/refunds")
def refunds(agency_id: int | None = None, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100), user=Depends(admin)):
    agency_id = scope(user, agency_id)
    where = " WHERE b.agency_id=%s" if agency_id is not None else ""
    params = (agency_id,) if agency_id is not None else ()
    rows = execute_query("SELECT r.*,b.agency_id FROM refunds r JOIN bookings b ON r.booking_id=b.booking_id" + where + " ORDER BY r.refund_id DESC LIMIT %s OFFSET %s", params + (page_size, (page - 1) * page_size))
    return {"results": rows, "page": page, "page_size": page_size}


@router.post("/bookings/{booking_id}/refund")
def refund_booking(booking_id: int, user=Depends(operator)):
    rows = execute_query("SELECT agency_id FROM bookings WHERE booking_id=%s", (booking_id,))
    if not rows:
        raise HTTPException(404, "Booking not found.")
    scope(user, rows[0]["agency_id"])
    result = invoke(service.refund_booking, booking_id)
    if result and result["method"] == "gateway":
        result = invoke(service.process_refund, result["refund_id"])
    audit(user, "refund.requested", "booking", booking_id)
    return {"refund": result}


@router.post("/refunds/{refund_id}/reconcile")
def reconcile_refund(refund_id: int, user=Depends(operator)):
    rows = execute_query("SELECT b.agency_id FROM refunds r JOIN bookings b ON r.booking_id=b.booking_id WHERE r.refund_id=%s", (refund_id,))
    if not rows:
        raise HTTPException(404, "Refund not found.")
    scope(user, rows[0]["agency_id"])
    result = invoke(service.process_refund, refund_id)
    audit(user, "refund.reconciled", "refund", refund_id)
    return result
