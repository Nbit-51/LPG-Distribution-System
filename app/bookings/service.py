import hashlib
import json
from datetime import date, datetime, timedelta
from app.database import execute_query, execute_update, transaction
from app.core.events import audit, notify
from app.bookings.schemas import BookingCreate, BookingStatus
from app.invoices.service import quote, create_invoice
from app.payments.service import debit_wallet, refund_booking, process_refund, reference, validate_key, money


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    return date.fromisoformat(value) if isinstance(value, str) else value


def _get_consumer(consumer_id):
    rows = execute_query("SELECT * FROM consumers WHERE consumer_id=%s AND is_active=TRUE", (consumer_id,))
    return rows[0] if rows else None


def is_crisis(agency_id):
    rows = execute_query("SELECT COUNT(*) AS active FROM crisis_events WHERE agency_id=%s AND is_active=TRUE", (agency_id,))
    return bool(rows[0]["active"])


def eligibility(consumer, quantity=1):
    reasons = []
    if consumer.get("kyc_status") != "verified":
        reasons.append("KYC verification is required before booking.")
    if quantity > consumer["cylinder_quota"]:
        reasons.append("Requested quantity exceeds your cylinder quota.")
    active = execute_query("""SELECT booking_id FROM bookings WHERE consumer_id=%s
        AND status IN ('pending','approved','allocated') AND COALESCE(delivery_status,'pending') != 'delivered'
        ORDER BY booking_id DESC LIMIT 1""", (consumer["consumer_id"],))
    if active:
        reasons.append("You already have an active refill booking.")
    restriction = execute_query("SELECT * FROM booking_restrictions WHERE consumer_type=%s", (consumer["consumer_type"],))
    next_date = date.today()
    if restriction:
        rule = restriction[0]
        crisis = is_crisis(consumer["agency_id"])
        gap = int(rule["min_gap_days"]) * (2 if crisis else 1)
        cap = max(1, int(rule["max_cylinders_month"]) // 2) if crisis else int(rule["max_cylinders_month"])
        previous = execute_query("SELECT booking_date FROM bookings WHERE consumer_id=%s AND status!='cancelled' ORDER BY booking_date DESC LIMIT 1", (consumer["consumer_id"],))
        if previous:
            next_date = max(next_date, _as_date(previous[0]["booking_date"]) + timedelta(days=gap))
            if next_date > date.today():
                reasons.append(f"Next eligible refill date is {next_date.isoformat()} under current agency policy.")
        used = execute_query("""SELECT COALESCE(SUM(cylinders_requested),0) AS total FROM bookings
            WHERE consumer_id=%s AND status!='cancelled' AND booking_date >= %s""",
            (consumer["consumer_id"], date.today().replace(day=1)))[0]["total"]
        if int(used) + quantity > cap:
            reasons.append(f"Monthly quota is {cap} cylinders under current agency policy.")
    return {"eligible": not reasons, "reasons": reasons, "next_eligible_date": next_date,
            "active_booking_id": active[0]["booking_id"] if active else None}


def record_history(booking_id, event, description, actor=None):
    actor = actor or {"kind": "system", "id": None}
    execute_query("INSERT INTO booking_history (booking_id,event,description,actor_type,actor_id) VALUES (%s,%s,%s,%s,%s)",
                  (booking_id, event, description, actor["kind"], actor.get("id")), fetch=False)
    audit(actor, "booking." + event, "booking", booking_id)


def create_booking(data: BookingCreate, actor=None):
    if not data.consumer_id or not data.agency_id:
        raise ValueError("Consumer and agency are required.")
    if data.booking_date != date.today():
        raise ValueError("Refill requests must be dated today; delivery preferences do not change queue age.")
    key = validate_key(data.idempotency_key or reference("book"))
    payload = data.model_dump(mode="json", exclude={"idempotency_key"})
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    actor = actor or {"kind": "consumer", "id": data.consumer_id}
    with transaction():
        agency = execute_query("SELECT * FROM agencies WHERE agency_id=%s AND is_active=TRUE FOR UPDATE", (data.agency_id,))
        if not agency:
            raise ValueError("Agency is unavailable.")
        rows = execute_query("SELECT * FROM consumers WHERE consumer_id=%s AND is_active=TRUE FOR UPDATE", (data.consumer_id,))
        if not rows:
            raise ValueError("Consumer not found or inactive.")
        consumer = rows[0]
        if consumer["agency_id"] != data.agency_id:
            raise ValueError("You may only book with your registered agency.")
        old = execute_query("SELECT * FROM bookings WHERE consumer_id=%s AND idempotency_key=%s", (data.consumer_id, key))
        if old:
            if old[0].get("request_hash") != digest:
                raise ValueError("Idempotency key was already used for another booking.")
            return get_booking_by_id(old[0]["booking_id"])
        cylinder_type = data.cylinder_type or consumer["consumer_type"]
        if cylinder_type != consumer["consumer_type"]:
            raise ValueError("Cylinder type must match your verified consumer connection type.")
        allowed = eligibility(consumer, data.cylinders_requested)
        if not allowed["eligible"]:
            raise ValueError(" ".join(allowed["reasons"]))
        if data.payment_method == "COD":
            raise ValueError("New bookings require wallet or Razorpay TEST payment; legacy COD records remain readable.")
        stock = execute_query("SELECT COALESCE(SUM(cylinders_available),0) AS available FROM supply_stock WHERE agency_id=%s", (data.agency_id,))[0]
        waitlisted = int(stock["available"]) < data.cylinders_requested
        # Requests enter priority allocation without consuming stock here.
        if waitlisted and not data.allow_waitlist:
            raise ValueError("Agency stock is currently insufficient. Try again after replenishment.")
        address = consumer.get("address")
        if data.address_id:
            addresses = execute_query("SELECT * FROM consumer_addresses WHERE address_id=%s AND consumer_id=%s AND is_active=TRUE", (data.address_id, data.consumer_id))
            if not addresses:
                raise ValueError("Saved address is unavailable or belongs to another account.")
            a = addresses[0]
            address = ", ".join((a["address_line"], a["city"], a["postal_code"]))
        if not address:
            raise ValueError("A service address is required.")
        pricing = quote(data.cylinders_requested, cylinder_type, data.delivery_tier, is_crisis(data.agency_id))
        booking_id = execute_query("""INSERT INTO bookings
            (consumer_id,agency_id,cylinders_requested,booking_date,status,delivery_tier,priority_delivery_fee,
             booking_reference,idempotency_key,request_hash,cylinder_type,service_address,address_id,delivery_preference,payment_method,payment_status,total_paise)
            VALUES (%s,%s,%s,%s,'pending',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending',%s)""",
            (data.consumer_id, data.agency_id, data.cylinders_requested, date.today(), data.delivery_tier,
             money(pricing["delivery_fee_paise"] - 5000), reference("LPG"), key, digest, cylinder_type,
             address, data.address_id, data.delivery_preference, data.payment_method, pricing["total_paise"]), fetch=False)
        create_invoice(booking_id, data.consumer_id, data.agency_id, data.cylinders_requested, data.payment_method, pricing)
        if data.payment_method == "wallet":
            debit_wallet(data.consumer_id, pricing["total_paise"], "booking:" + str(booking_id), booking_id)
            execute_update("UPDATE invoices SET payment_status='paid' WHERE booking_id=%s", (booking_id,))
            execute_update("UPDATE bookings SET payment_status='paid' WHERE booking_id=%s", (booking_id,))
        history_note = (
            "Waitlisted refill request placed in the agency priority queue awaiting replenishment."
            if waitlisted else "Refill request placed in the agency priority queue."
        )
        record_history(booking_id, "created", history_note, actor)
        notify(
            "consumer",
            data.consumer_id,
            "Booking waitlisted" if waitlisted else "Booking placed",
            "Your refill request is queued and awaits agency replenishment and priority allocation."
            if waitlisted else "Your refill request is awaiting priority allocation.",
            booking_id,
        )
        return get_booking_by_id(booking_id)


BASE = """SELECT b.*,c.full_name AS consumer_name,c.consumer_type,a.agency_name
          FROM bookings b JOIN consumers c ON b.consumer_id=c.consumer_id JOIN agencies a ON b.agency_id=a.agency_id"""


def get_booking_by_id(booking_id):
    rows = execute_query(BASE + " WHERE b.booking_id=%s", (booking_id,))
    return rows[0] if rows else None


def list_bookings(page=1, page_size=20, consumer_id=None, agency_id=None, status=None, consumer_type=None, booking_date=None):
    clauses, params = [], []
    for column, value in (("b.consumer_id", consumer_id), ("b.agency_id", agency_id), ("b.status", status), ("c.consumer_type", consumer_type), ("b.booking_date", booking_date)):
        if value is not None:
            clauses.append(column + "=%s")
            params.append(value)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    total = execute_query("SELECT COUNT(*) AS total FROM bookings b JOIN consumers c ON b.consumer_id=c.consumer_id" + where, tuple(params))[0]["total"]
    rows = execute_query(BASE + where + " ORDER BY b.created_at DESC,b.booking_id DESC LIMIT %s OFFSET %s", tuple(params) + (page_size, (page - 1) * page_size))
    return {"total": total, "page": page, "page_size": page_size, "results": rows}


def cancel_booking(booking_id, reason=None, actor=None):
    initial = get_booking_by_id(booking_id)
    if not initial:
        raise ValueError("Booking not found.")
    with transaction():
        execute_query("SELECT agency_id FROM agencies WHERE agency_id=%s FOR UPDATE", (initial["agency_id"],))
        execute_query("SELECT consumer_id FROM consumers WHERE consumer_id=%s FOR UPDATE", (initial["consumer_id"],))
        booking = execute_query("SELECT * FROM bookings WHERE booking_id=%s FOR UPDATE", (booking_id,))[0]
        if booking["status"] == "cancelled":
            refund = refund_booking(booking_id)
        else:
            if booking.get("delivery_status") not in (None, "pending") or booking.get("agent_id"):
                raise ValueError("Dispatched or assigned bookings require agency support cancellation.")
            if booking.get("allocated_quantity", 0):
                from app.supply.service import release_booking_inventory
                release_booking_inventory(booking, actor or {"kind": "system", "id": None})
            elif booking["status"] == "allocated":
                raise ValueError("Legacy allocated booking requires inventory reconciliation before cancellation.")
            execute_update("UPDATE bookings SET status='cancelled',cancellation_reason=%s WHERE booking_id=%s", (reason, booking_id))
            record_history(booking_id, "cancelled", reason or "Cancelled by account holder.", actor)
            refund = refund_booking(booking_id)
            notify("consumer", booking["consumer_id"], "Booking cancelled", "Any settled payment is being refunded.", booking_id)
    if refund and refund["method"] == "gateway" and refund["status"] != "processed":
        refund = process_refund(refund["refund_id"])
    return {**get_booking_by_id(booking_id), "refund": refund}


def update_status(booking_id, new_status, actor=None):
    status = new_status.value if isinstance(new_status, BookingStatus) else new_status
    if status == "cancelled":
        return cancel_booking(booking_id, "Cancelled by agency operator", actor)
    with transaction():
        rows = execute_query("SELECT * FROM bookings WHERE booking_id=%s FOR UPDATE", (booking_id,))
        if not rows:
            raise ValueError("Booking not found.")
        booking = rows[0]
        if status == booking["status"]:
            return get_booking_by_id(booking_id)
        if booking["status"] != "pending" or status != "approved":
            raise ValueError("Only pending to approved is allowed here. Allocation and delivery use their dedicated services.")
        if booking.get("payment_status") != "paid":
            raise ValueError("Payment must be settled before approval.")
        execute_update("UPDATE bookings SET status='approved' WHERE booking_id=%s", (booking_id,))
        record_history(booking_id, "approved", "Booking approved by agency.", actor)
        return get_booking_by_id(booking_id)


def get_priority_queue(agency_id=None):
    return execute_query("SELECT * FROM vw_priority_queue" + (" WHERE agency_id=%s" if agency_id is not None else ""), (agency_id,) if agency_id is not None else ())


def rate_agent(booking_id, rating, feedback):
    if type(rating) is not int or not 1 <= rating <= 5:
        raise ValueError("Rating must be between 1 and 5.")
    with transaction():
        rows = execute_query("SELECT * FROM bookings WHERE booking_id=%s FOR UPDATE", (booking_id,))
        if not rows or rows[0].get("delivery_status") != "delivered":
            raise ValueError("Feedback is available only after verified delivery.")
        execute_update("UPDATE bookings SET delivery_agent_rating=%s,delivery_agent_feedback=%s WHERE booking_id=%s", (rating, feedback, booking_id))
        return get_booking_by_id(booking_id)


def timeline(booking_id):
    return {"results": execute_query("SELECT * FROM booking_history WHERE booking_id=%s ORDER BY history_id", (booking_id,))}
