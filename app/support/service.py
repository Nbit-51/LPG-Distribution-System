import secrets

from fastapi import HTTPException

from app.core.access import booking_access, scope
from app.core.events import audit, notify
from app.database import execute_query, execute_update, transaction
from app.delivery.service import notify_admins, require_approved


TICKET_SELECT = """SELECT t.*,COALESCE(t.agency_id,b.agency_id,c.agency_id,a.agency_id) AS owner_agency_id
    FROM support_tickets t LEFT JOIN bookings b ON b.booking_id=t.booking_id
    LEFT JOIN consumers c ON c.consumer_id=t.consumer_id LEFT JOIN delivery_agents a ON a.agent_id=t.agent_id"""


def get_ticket_by_id(ticket_id):
    rows = execute_query(TICKET_SELECT + " WHERE t.ticket_id=%s", (ticket_id,))
    return rows[0] if rows else None


def ticket_access(actor, ticket):
    if not ticket:
        raise HTTPException(404, "Ticket not found.")
    if actor["kind"] == "admin":
        scope(actor, ticket.get("owner_agency_id") or ticket.get("agency_id"))
        if actor.get("role") != "superadmin" and not (ticket.get("owner_agency_id") or ticket.get("agency_id")):
            raise HTTPException(403, "This ticket requires a global administrator.")
    elif actor["kind"] == "consumer":
        if ticket.get("consumer_id") != actor["id"]:
            raise HTTPException(403, "This ticket belongs to another account.")
    else:
        require_approved(actor)
        if ticket.get("agent_id") != actor["id"]:
            raise HTTPException(403, "This ticket belongs to another account.")
    return ticket


def create_ticket(actor, data):
    if actor["kind"] == "agent":
        require_approved(actor)
    elif actor["kind"] != "consumer":
        raise HTTPException(403, "Support tickets must be opened by a consumer or approved agent.")
    with transaction():
        agency_id = actor.get("agency_id")
        if data.booking_id:
            rows = execute_query("SELECT booking_id,consumer_id,agency_id,agent_id FROM bookings WHERE booking_id=%s", (data.booking_id,))
            booking = booking_access(actor, rows[0] if rows else None)
            scope(actor, booking["agency_id"])
            agency_id = booking["agency_id"]
        ticket_id = execute_query("""INSERT INTO support_tickets
            (ticket_number,consumer_id,agent_id,agency_id,booking_id,category,subject,description,priority,status)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'open')""",
            ("TIC-" + secrets.token_hex(6).upper(), actor["id"] if actor["kind"] == "consumer" else None,
             actor["id"] if actor["kind"] == "agent" else None, agency_id, data.booking_id,
             data.category, data.subject, data.description, data.priority), fetch=False)
        audit(actor, "support.opened", "support_ticket", ticket_id)
        notify_admins(agency_id, "Support ticket opened", data.subject, data.booking_id)
        return get_ticket_by_id(ticket_id)


def list_tickets(actor, agency_id=None):
    if actor["kind"] == "admin":
        agency_id = scope(actor, agency_id)
        where = " WHERE COALESCE(t.agency_id,b.agency_id,c.agency_id,a.agency_id)=%s" if agency_id is not None else ""
        params = (agency_id,) if agency_id is not None else ()
    elif actor["kind"] == "consumer":
        where, params = " WHERE t.consumer_id=%s", (actor["id"],)
    else:
        require_approved(actor)
        where, params = " WHERE t.agent_id=%s", (actor["id"],)
    return execute_query(TICKET_SELECT + where + " ORDER BY t.ticket_id DESC LIMIT 250", params)


def messages(ticket_id, actor):
    ticket_access(actor, get_ticket_by_id(ticket_id))
    return execute_query("SELECT * FROM support_messages WHERE ticket_id=%s ORDER BY message_id LIMIT 500", (ticket_id,))


def add_message(ticket_id, actor, message, status=None):
    with transaction():
        execute_query("SELECT ticket_id FROM support_tickets WHERE ticket_id=%s FOR UPDATE", (ticket_id,))
        ticket = ticket_access(actor, get_ticket_by_id(ticket_id))
        if actor["kind"] == "admin" and actor.get("role") not in {"superadmin", "agency_admin"}:
            raise HTTPException(403, "Read-only accounts cannot manage support tickets.")
        if status is not None and actor["kind"] != "admin":
            raise HTTPException(403, "Only administrators can change ticket status.")
        if ticket["status"] == "closed" and status not in {"open", "in_progress"}:
            raise HTTPException(409, "This ticket is closed. An administrator must reopen it.")
        message_id = execute_query("INSERT INTO support_messages (ticket_id,sender_type,sender_id,message) VALUES (%s,%s,%s,%s)",
                                   (ticket_id, actor["kind"], actor["id"], message), fetch=False)
        execute_update("UPDATE support_tickets SET status=%s,updated_at=UTC_TIMESTAMP() WHERE ticket_id=%s", (status or ticket["status"], ticket_id))
        audit(actor, "support.responded", "support_ticket", ticket_id, {"status": status or ticket["status"]})
        if actor["kind"] == "admin":
            kind = "consumer" if ticket.get("consumer_id") else "agent"
            notify(kind, ticket.get("consumer_id") or ticket["agent_id"], "Support response received", f"Your ticket {ticket['ticket_number']} has an update.", ticket.get("booking_id"))
        else:
            notify_admins(ticket.get("owner_agency_id"), "Support reply received", ticket["subject"], ticket.get("booking_id"))
        return execute_query("SELECT * FROM support_messages WHERE message_id=%s", (message_id,))[0]
