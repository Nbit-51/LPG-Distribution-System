import hashlib
import hmac
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from app.config import settings
from app.core.access import booking_access, scope
from app.core.events import audit, notify
from app.database import execute_query, execute_update, transaction


ACTIVE_STATES = {"assigned", "agent_accepted", "consumer_approved", "out_for_delivery"}
RELEASE_STATES = {"agent_rejected", "consumer_rejected", "reassignment_required", "approval_expired"}
AGENT_TRANSITIONS = {
    "assigned": {"agent_accepted", "agent_rejected", "reassignment_required"},
    "agent_accepted": {"reassignment_required"},
    "consumer_approved": {"out_for_delivery", "reassignment_required"},
    "out_for_delivery": {"failed"},
}
MAX_ATTEMPTS = 5


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def as_time(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.rstrip("Z"))
    return value.replace(tzinfo=None) if value else None


def require_approved(user):
    if (user.get("kind") != "agent" or user.get("approval_status") != "approved"
            or not user.get("is_active")):
        raise HTTPException(403, "An approved, active delivery account is required.")
    return user


def validate_agent_transition(current, target):
    if target not in AGENT_TRANSITIONS.get(current, set()):
        raise HTTPException(409, f"Cannot change delivery from {current} to {target}.")


@contextmanager
def locked_booking(booking_id, actor, write=True):
    with transaction():
        rows = execute_query("SELECT agency_id FROM bookings WHERE booking_id=%s", (booking_id,))
        if not rows:
            raise HTTPException(404, "Booking not found.")
        # Match the inventory lock order: agency, booking, assignment, agent.
        execute_query("SELECT agency_id FROM agencies WHERE agency_id=%s FOR UPDATE", (rows[0]["agency_id"],))
        rows = execute_query("SELECT * FROM bookings WHERE booking_id=%s FOR UPDATE", (booking_id,))
        booking = booking_access(actor, rows[0] if rows else None, write=write)
        if actor["kind"] == "agent":
            require_approved(actor)
            scope(actor, booking["agency_id"])
        yield booking


def current_assignment(booking, required=True):
    rows = execute_query("SELECT * FROM delivery_assignments WHERE assignment_id=%s FOR UPDATE",
                         (booking.get("current_assignment_id"),))
    assignment = rows[0] if rows else None
    if required and not assignment:
        raise HTTPException(409, "This booking needs an approved agent assignment.")
    if assignment and (assignment["booking_id"] != booking["booking_id"]
                       or (assignment["agent_id"] != booking.get("agent_id") and assignment["state"] not in RELEASE_STATES)):
        raise HTTPException(409, "Assignment changed. Refresh this booking.")
    return assignment


def approved_assigned_agent(assignment):
    rows = execute_query("SELECT * FROM delivery_agents WHERE agent_id=%s FOR UPDATE", (assignment["agent_id"],))
    if not rows:
        raise HTTPException(409, "Assigned agent no longer exists.")
    require_approved({**rows[0], "kind": "agent"})
    return rows[0]


def notify_admins(agency_id, title, message, booking_id=None):
    admins = execute_query("SELECT admin_id FROM admins WHERE is_active=TRUE AND (agency_id=%s OR role='superadmin')",
                           (agency_id,))
    for row in admins:
        notify("admin", row["admin_id"], title, message, booking_id)


def record_event(actor, booking, assignment, target, reason=None):
    old = assignment.get("state")
    execute_query("""INSERT INTO delivery_events
        (assignment_id,booking_id,from_state,to_state,actor_type,actor_id,reason)
        VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (assignment["assignment_id"], booking["booking_id"], old, target, actor["kind"], actor["id"], reason), fetch=False)
    audit(actor, "delivery." + target, "delivery_assignment", assignment["assignment_id"],
          {"booking_id": booking["booking_id"], "from": old, "reason": reason})


def revoke_verifications(assignment_id):
    execute_update("UPDATE delivery_verifications SET revoked_at=UTC_TIMESTAMP() WHERE assignment_id=%s AND used_at IS NULL AND revoked_at IS NULL",
                   (assignment_id,))


def change_state(actor, booking, assignment, target, reason=None):
    record_event(actor, booking, assignment, target, reason)
    execute_update("UPDATE delivery_assignments SET state=%s,reason=%s WHERE assignment_id=%s",
                   (target, reason, assignment["assignment_id"]))
    released = target in RELEASE_STATES
    execute_update("UPDATE bookings SET delivery_status=%s,agent_id=%s WHERE booking_id=%s",
                   ("reassignment_required" if released else target, None if released else assignment["agent_id"], booking["booking_id"]))
    if released or target in {"failed", "disputed", "cancelled", "delivered"}:
        revoke_verifications(assignment["assignment_id"])
    title = "Delivery " + target.replace("_", " ")
    message = f"Booking #{booking['booking_id']}: {target.replace('_', ' ')}."
    notify("consumer", booking["consumer_id"], title, message, booking["booking_id"])
    notify("agent", assignment["agent_id"], title, message, booking["booking_id"])
    notify_admins(booking["agency_id"], title, message, booking["booking_id"])
    return {"booking_id": booking["booking_id"], "assignment_id": assignment["assignment_id"], "state": target}


def ensure_allocated(booking):
    if booking["status"] != "allocated" or booking.get("delivery_status") == "delivered":
        raise HTTPException(409, "Only allocated, undelivered bookings can proceed to delivery.")


def inventory_movement(booking, movement_type, actor, quantity=None):
    from app.supply.service import record_booking_movement
    try:
        return record_booking_movement(booking, movement_type, actor, quantity=quantity)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


def assign(booking_id, agent_id, actor, reason=None, claim=False):
    if actor["kind"] == "agent":
        require_approved(actor)
        if actor["id"] != agent_id:
            raise HTTPException(403, "Agents may claim only their own assignments.")
    elif actor["kind"] != "admin" or actor.get("role") not in {"superadmin", "agency_admin"}:
        raise HTTPException(403, "Delivery assignment requires an operator.")
    # A claimant is not the current owner yet; authorize its agency before locking.
    lock_actor = actor if not claim else {**actor, "kind": "admin", "role": "agency_admin"}
    with locked_booking(booking_id, lock_actor) as booking:
        ensure_allocated(booking)
        old = current_assignment(booking, required=False)
        if old and old["state"] in ACTIVE_STATES:
            if claim or not reason:
                raise HTTPException(409, "Already assigned. Reassignment requires an explicit reason.")
            if old["state"] == "out_for_delivery":
                raise HTTPException(409, "Dispatched stock must be returned before reassignment.")
            change_state(actor, booking, old, "reassignment_required", reason)
        elif old and old["state"] in {"delivered", "disputed", "failed"}:
            raise HTTPException(409, "Resolve this delivery before assigning again.")
        rows = execute_query("SELECT * FROM delivery_agents WHERE agent_id=%s FOR UPDATE", (agent_id,))
        if not rows:
            raise HTTPException(404, "Agent not found.")
        agent = rows[0]
        require_approved({**agent, "kind": "agent"})
        if agent["agency_id"] != booking["agency_id"]:
            raise HTTPException(403, "Agent and booking must belong to the same agency.")
        if not agent["availability"]:
            raise HTTPException(409, "This agent is unavailable.")
        if booking.get("agent_id") and not old:
            # Legacy assignments need a deliberate audited replacement, never silent adoption.
            if claim or not reason:
                raise HTTPException(409, "Legacy assignment requires an explicit reassignment reason.")
        assignment_id = execute_query("""INSERT INTO delivery_assignments
            (booking_id,agency_id,agent_id,assigned_by) VALUES (%s,%s,%s,%s)""",
            (booking_id, booking["agency_id"], agent_id, actor["id"] if actor["kind"] == "admin" else None), fetch=False)
        execute_update("UPDATE bookings SET agent_id=%s,current_assignment_id=%s,delivery_status='assigned' WHERE booking_id=%s",
                       (agent_id, assignment_id, booking_id))
        assignment = {"assignment_id": assignment_id, "agent_id": agent_id, "state": None}
        record_event(actor, booking, assignment, "assigned", reason)
        notify("agent", agent_id, "Delivery assigned", f"Booking #{booking_id} awaits your acceptance.", booking_id)
        notify("consumer", booking["consumer_id"], "Delivery agent proposed", f"An approved agent has been assigned to booking #{booking_id}.", booking_id)
        return {"booking_id": booking_id, "assignment_id": assignment_id, "state": "assigned"}


def transition(booking_id, target, actor, reason=None):
    require_approved(actor)
    with locked_booking(booking_id, actor) as booking:
        ensure_allocated(booking)
        assignment = current_assignment(booking)
        approved_assigned_agent(assignment)
        validate_agent_transition(assignment["state"], target)
        if target in {"agent_rejected", "reassignment_required", "failed"} and not reason:
            raise HTTPException(422, "A reason is required.")
        if target == "agent_accepted":
            execute_update("UPDATE delivery_assignments SET approval_deadline=%s WHERE assignment_id=%s",
                           (now() + timedelta(hours=24), assignment["assignment_id"]))
        if target == "out_for_delivery":
            if assignment["consumer_approval"] != "approved":
                raise HTTPException(409, "The consumer must approve this agent first.")
            inventory_movement(booking, "dispatched", actor)
        return change_state(actor, booking, assignment, target, reason)


def consumer_decision(booking_id, approved, actor, reason=None):
    if actor["kind"] != "consumer":
        raise HTTPException(403, "Only the booking consumer can approve an agent.")
    with locked_booking(booking_id, actor) as booking:
        ensure_allocated(booking)
        assignment = current_assignment(booking)
        approved_assigned_agent(assignment)
        if assignment["state"] != "agent_accepted":
            raise HTTPException(409, "Wait for the assigned agent to accept this delivery.")
        if not assignment["approval_deadline"] or as_time(assignment["approval_deadline"]) <= now():
            raise HTTPException(409, "Approval deadline expired. Ask the agency to reassign.")
        execute_update("UPDATE delivery_assignments SET consumer_approval=%s,consumer_responded_at=UTC_TIMESTAMP() WHERE assignment_id=%s",
                       ("approved" if approved else "rejected", assignment["assignment_id"]))
        return change_state(actor, booking, assignment, "consumer_approved" if approved else "consumer_rejected", reason)


def expire_approval(booking_id, actor):
    with locked_booking(booking_id, actor) as booking:
        assignment = current_assignment(booking)
        if actor["kind"] == "consumer":
            raise HTTPException(403, "Only the assigned agent or operator may expire an approval.")
        if assignment["state"] != "agent_accepted" or not assignment["approval_deadline"] or as_time(assignment["approval_deadline"]) > now():
            raise HTTPException(409, "Approval is not overdue.")
        return change_state(actor, booking, assignment, "approval_expired", "Consumer did not respond within 24 hours; agency reassignment required.")


def confirm_return(booking_id, actor, reason):
    if actor.get("kind") != "admin" or actor.get("role") not in {"superadmin", "agency_admin"}:
        raise HTTPException(403, "Only an operator can confirm returned stock.")
    with locked_booking(booking_id, actor) as booking:
        assignment = current_assignment(booking)
        if assignment["state"] != "failed":
            raise HTTPException(409, "Only a failed delivery can be returned to reserved stock.")
        inventory_movement(booking, "returned", actor)
        return change_state(actor, booking, assignment, "reassignment_required", reason)


def _mac(value):
    return hmac.new(settings.secret_key.encode(), value.encode(), hashlib.sha256).hexdigest()


def secret_values(assignment_id, nonce):
    otp = str(int(_mac(f"otp:{assignment_id}:{nonce}"), 16) % 1000000).zfill(6)
    qr = f"LPGD.{assignment_id}.{nonce}.{_mac(f'qr:{assignment_id}:{nonce}')}"
    return otp, qr


def otp_digest(assignment_id, otp):
    return _mac(f"verify:{assignment_id}:{otp}")


def issue_verification(booking_id, actor):
    if actor["kind"] != "consumer":
        raise HTTPException(403, "Delivery verification is private to the booking consumer.")
    with locked_booking(booking_id, actor) as booking:
        ensure_allocated(booking)
        assignment = current_assignment(booking)
        approved_assigned_agent(assignment)
        if assignment["state"] != "out_for_delivery" or assignment["consumer_approval"] != "approved":
            raise HTTPException(409, "Verification is available after dispatch of your approved agent.")
        rows = execute_query("SELECT * FROM delivery_verifications WHERE assignment_id=%s ORDER BY verification_id DESC LIMIT 1 FOR UPDATE",
                             (assignment["assignment_id"],))
        verification = rows[0] if rows else None
        if verification and not verification["used_at"] and not verification["revoked_at"] and as_time(verification["expires_at"]) > now():
            if verification["attempts"] >= MAX_ATTEMPTS:
                raise HTTPException(429, "Verification locked after five attempts. Wait until expiry before requesting another code.")
        else:
            if verification and (now() - as_time(verification["created_at"])).total_seconds() < 60:
                raise HTTPException(429, "Wait one minute before requesting a new verification code.")
            nonce = secrets.token_urlsafe(24)
            otp, qr = secret_values(assignment["assignment_id"], nonce)
            expires = now() + timedelta(minutes=max(1, min(settings.delivery_otp_minutes, 30)))
            revoke_verifications(assignment["assignment_id"])
            verification_id = execute_query("""INSERT INTO delivery_verifications
                (assignment_id,booking_id,consumer_id,nonce,otp_hash,qr_hash,expires_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                (assignment["assignment_id"], booking_id, actor["id"], nonce,
                 otp_digest(assignment["assignment_id"], otp), hashlib.sha256(qr.encode()).hexdigest(), expires), fetch=False)
            verification = {"verification_id": verification_id, "nonce": nonce, "expires_at": expires}
            audit(actor, "delivery.verification_issued", "delivery_assignment", assignment["assignment_id"])
        otp, qr = secret_values(assignment["assignment_id"], verification["nonce"])
        return {"booking_id": booking_id, "assignment_id": assignment["assignment_id"], "otp": otp,
                "qr_token": qr, "expires_at": as_time(verification["expires_at"]).isoformat() + "Z"}


def verification_error(record, assignment_id, code, method):
    if not record or record["used_at"] or record["revoked_at"]:
        return "Verification is no longer valid."
    if as_time(record["expires_at"]) <= now():
        return "Verification has expired. Request a new code."
    if record["attempts"] >= MAX_ATTEMPTS:
        return "Verification locked after five attempts."
    actual = otp_digest(assignment_id, code) if method == "otp" else hashlib.sha256(code.encode()).hexdigest()
    expected = record["otp_hash"] if method == "otp" else record["qr_hash"]
    if not hmac.compare_digest(actual, expected):
        return "Incorrect delivery verification."
    return None


def complete(booking_id, actor, code, method="otp", assignment_id=None, empty_returned=0):
    require_approved(actor)
    if method not in {"otp", "qr"}:
        raise HTTPException(422, "Use OTP or QR verification.")
    if empty_returned < 0:
        raise HTTPException(422, "Empty return count cannot be negative.")
    error = None
    result = None
    with locked_booking(booking_id, actor) as booking:
        ensure_allocated(booking)
        if empty_returned > booking["cylinders_requested"]:
            raise HTTPException(422, "Empty returned cylinders cannot exceed delivered cylinders.")
        assignment = current_assignment(booking)
        approved_assigned_agent(assignment)
        if assignment_id is not None and assignment["assignment_id"] != assignment_id:
            raise HTTPException(409, "Verification belongs to an old assignment.")
        if assignment["state"] != "out_for_delivery" or assignment["consumer_approval"] != "approved":
            raise HTTPException(409, "Only a dispatched, consumer-approved delivery can be confirmed.")
        rows = execute_query("SELECT * FROM delivery_verifications WHERE assignment_id=%s ORDER BY verification_id DESC LIMIT 1 FOR UPDATE",
                             (assignment["assignment_id"],))
        record = rows[0] if rows else None
        error = verification_error(record, assignment["assignment_id"], code, method)
        if error:
            if record and not record["used_at"] and not record["revoked_at"] and record["attempts"] < MAX_ATTEMPTS:
                execute_update("UPDATE delivery_verifications SET attempts=attempts+1 WHERE verification_id=%s", (record["verification_id"],))
            audit(actor, "delivery.verification_failed", "delivery_assignment", assignment["assignment_id"], {"method": method})
        else:
            inventory_movement(booking, "delivered", actor)
            if empty_returned:
                inventory_movement(booking, "empty_returned", actor, quantity=empty_returned)
            execute_update("UPDATE delivery_verifications SET used_at=UTC_TIMESTAMP() WHERE verification_id=%s", (record["verification_id"],))
            execute_update("UPDATE bookings SET delivered_at=UTC_TIMESTAMP() WHERE booking_id=%s", (booking_id,))
            execute_update("UPDATE delivery_assignments SET delivered_at=UTC_TIMESTAMP() WHERE assignment_id=%s", (assignment["assignment_id"],))
            result = change_state(actor, booking, assignment, "delivered", f"Verified by {method}." + (f" {empty_returned} empty returned." if empty_returned else ""))
    # A failed attempt must commit before raising, otherwise transaction rollback resets the counter.
    if error:
        raise HTTPException(422, error)
    return {**result, "empty_returned": empty_returned}


def record_empty_return(booking_id, quantity, actor):
    with locked_booking(booking_id, actor) as booking:
        if booking.get("delivery_status") != "delivered":
            raise HTTPException(409, "Empty cylinder returns can only be recorded for delivered bookings.")
        movement = inventory_movement(booking, "empty_returned", actor, quantity=quantity)
        return {"booking_id": booking_id, "quantity": quantity, **movement}


def complete_qr(token, actor):
    parts = token.split(".")
    if len(parts) != 4 or parts[0] != "LPGD" or not parts[1].isdigit():
        raise HTTPException(422, "Invalid delivery QR token. Legacy QR codes cannot confirm delivery.")
    assignment_id = int(parts[1])
    if not 0 < assignment_id <= 2147483647:
        raise HTTPException(422, "Invalid delivery assignment in QR token.")
    rows = execute_query("SELECT booking_id FROM delivery_assignments WHERE assignment_id=%s AND agent_id=%s",
                         (assignment_id, actor["id"]))
    if not rows:
        raise HTTPException(404, "Assigned delivery not found.")
    return complete(rows[0]["booking_id"], actor, token, "qr", assignment_id)


def dispute(booking_id, actor, reason):
    if actor["kind"] != "consumer":
        raise HTTPException(403, "Only the consumer may raise a delivery dispute.")
    with locked_booking(booking_id, actor) as booking:
        assignment = current_assignment(booking)
        if assignment["state"] != "delivered":
            raise HTTPException(409, "Only a completed delivery can be disputed. Use support for other issues.")
        from app.support.service import create_ticket
        from app.support.schemas import TicketCreate
        ticket = create_ticket(actor, TicketCreate(category="delivery_not_received", booking_id=booking_id,
                               subject=f"Delivery dispute: booking #{booking_id}", description=reason, priority="high"))
        result = change_state(actor, booking, assignment, "disputed", reason)
        return {**result, "ticket_id": ticket["ticket_id"]}


def consumer_delivery(booking_id, actor):
    rows = execute_query("SELECT booking_id,consumer_id,agency_id,agent_id,current_assignment_id,status,delivery_status,delivery_instructions,delivered_at FROM bookings WHERE booking_id=%s", (booking_id,))
    booking = booking_access(actor, rows[0] if rows else None)
    if actor["kind"] != "consumer":
        raise HTTPException(403, "Consumer access required.")
    rows = execute_query("""SELECT d.assignment_id,d.state,d.consumer_approval,d.consumer_responded_at,
        d.approval_deadline,d.reason,d.created_at,a.full_name,a.phone,a.approval_status
        FROM delivery_assignments d JOIN delivery_agents a ON a.agent_id=d.agent_id WHERE d.assignment_id=%s""",
        (booking.get("current_assignment_id"),))
    item = rows[0] if rows else None
    events = execute_query("SELECT event_id,assignment_id,from_state,to_state,reason,created_at FROM delivery_events WHERE booking_id=%s ORDER BY event_id", (booking_id,))
    return {**booking, "assignment_id": item["assignment_id"] if item else None,
            "state": item["state"] if item else booking.get("delivery_status") or "pending",
            "agent": {"name": item["full_name"], "phone": item["phone"], "approval_status": item["approval_status"]} if item else None,
            "consumer_approval": item["consumer_approval"] if item else "pending",
            "approval_deadline": item["approval_deadline"] if item else None,
            "consumer_responded_at": item["consumer_responded_at"] if item else None,
            "events": events, "tracking_available": False,
            "approval_policy": "Consumer approval expires after 24 hours; the agency must reassign. No automatic delivery approval."}
