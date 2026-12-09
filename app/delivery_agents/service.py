from fastapi import HTTPException
from mysql.connector.errors import IntegrityError

from app.core.access import scope
from app.core.events import audit, notify
from app.database import execute_query, execute_update, transaction
from app.delivery import service as delivery


AGENT_FIELDS = "agent_id,full_name,phone,agency_id,is_active,approval_status,availability,created_at,reviewed_at,review_reason,password_changed_at"


def get_agent_by_id(agent_id):
    rows = execute_query(f"SELECT {AGENT_FIELDS} FROM delivery_agents WHERE agent_id=%s", (agent_id,))
    return rows[0] if rows else None


def get_agent_by_phone(phone):
    rows = execute_query("SELECT * FROM delivery_agents WHERE phone=%s", (phone,))
    return rows[0] if rows else None


def authenticate_agent(phone, password, ip=None):
    from app.auth.service import check_brute_force_lockout, log_failed_login, clear_failed_logins, verify_password
    check_brute_force_lockout(phone, ip)
    agent = get_agent_by_phone(phone)
    if not agent or not agent.get("password_hash") or not verify_password(password, agent["password_hash"]):
        log_failed_login(phone, ip)
        raise HTTPException(401, "Incorrect phone number or password.")
    clear_failed_logins(phone, ip)
    status_val = agent.get("approval_status") or "pending"
    if not agent.get("is_active") or status_val in {"suspended", "rejected"}:
        detail = f"Your delivery account is {status_val}."
        if agent.get("review_reason"):
            detail += f" {agent['review_reason']}"
        raise HTTPException(403, detail)
    return {key: value for key, value in agent.items() if key != "password_hash"}


def create_delivery_agent(full_name, phone, agency_id, password, actor=None):
    from app.auth.service import hash_password, validate_password_strength
    from app.delivery_agents.schemas import DeliveryAgentCreate
    data = DeliveryAgentCreate(full_name=full_name, phone=phone, agency_id=agency_id, password=password)
    validate_password_strength(data.password)
    if len(data.password.encode("utf-8")) > 72:
        raise ValueError("Password must not exceed 72 UTF-8 bytes.")
    if actor:
        scope(actor, data.agency_id)
    try:
        with transaction():
            rows = execute_query("SELECT agency_id,is_active FROM agencies WHERE agency_id=%s FOR UPDATE", (data.agency_id,))
            if not rows or not rows[0]["is_active"]:
                raise ValueError("Select an active registered agency.")
            if get_agent_by_phone(data.phone):
                raise ValueError("An agent account already uses this phone number.")
            agent_id = execute_query("""INSERT INTO delivery_agents
                (full_name,phone,agency_id,password_hash,is_active,approval_status,availability)
                VALUES (%s,%s,%s,%s,TRUE,'pending',FALSE)""",
                (data.full_name, data.phone, data.agency_id, hash_password(data.password)), fetch=False)
            audit(actor or {"kind": "agent", "id": agent_id}, "agent.registered", "delivery_agent", agent_id)
            delivery.notify_admins(data.agency_id, "Agent approval required", f"Agent #{agent_id} is awaiting verification.")
            return get_agent_by_id(agent_id)
    except IntegrityError:
        raise ValueError("An agent account already uses this phone number.")


def list_delivery_agents(agency_id=None):
    where = " WHERE agency_id=%s" if agency_id is not None else ""
    return execute_query(f"SELECT {AGENT_FIELDS} FROM delivery_agents{where} ORDER BY agent_id DESC", (agency_id,) if where else ())


def review_agent(agent_id, status, reason, actor):
    if actor.get("kind") != "admin" or actor.get("role") not in {"superadmin", "agency_admin"}:
        raise HTTPException(403, "Operator access required.")
    with transaction():
        rows = execute_query("SELECT * FROM delivery_agents WHERE agent_id=%s FOR UPDATE", (agent_id,))
        if not rows:
            raise HTTPException(404, "Agent not found.")
        agent = rows[0]
        scope(actor, agent["agency_id"])
        old = agent["approval_status"]
        if status == old:
            raise HTTPException(409, "Agent already has this approval status.")
        if old == "approved" and status not in {"suspended", "pending"}:
            raise HTTPException(409, "Suspend an approved account; rejection is for applications.")
        execute_update("""UPDATE delivery_agents SET approval_status=%s,is_active=%s,availability=FALSE,
            reviewed_by=%s,reviewed_at=UTC_TIMESTAMP(),review_reason=%s WHERE agent_id=%s""",
            (status, status not in {"suspended", "rejected"}, actor["id"], reason, agent_id))
        audit(actor, "agent." + status, "delivery_agent", agent_id, {"from": old, "reason": reason})
        notify("agent", agent_id, "Account " + status, reason)
        if status != "approved":
            delivery.notify_admins(agent["agency_id"], "Review active assignments", f"Agent #{agent_id} is {status}. Reassign any active deliveries.")
        return get_agent_by_id(agent_id)


def set_availability(actor, available):
    delivery.require_approved(actor)
    with transaction():
        rows = execute_query("SELECT * FROM delivery_agents WHERE agent_id=%s FOR UPDATE", (actor["id"],))
        delivery.require_approved({**rows[0], "kind": "agent"})
        execute_update("UPDATE delivery_agents SET availability=%s WHERE agent_id=%s", (available, actor["id"]))
        audit(actor, "agent.availability", "delivery_agent", actor["id"], {"available": available})
    return {"availability": available}


def list_agent_bookings(agent_id):
    return execute_query("""SELECT d.assignment_id,d.booking_id,d.state,d.consumer_approval,d.approval_deadline,
        d.reason,d.created_at AS assigned_at,d.delivered_at,b.agency_id,b.cylinders_requested,b.booking_date,
        b.status,b.delivery_status,c.full_name AS consumer_name,COALESCE(ir.empty_returned,0) AS empty_returned,
        CASE WHEN d.assignment_id=b.current_assignment_id AND b.agent_id=d.agent_id AND d.state IN ('consumer_approved','out_for_delivery') THEN b.delivery_instructions ELSE NULL END AS delivery_instructions,
        CASE WHEN d.assignment_id=b.current_assignment_id AND b.agent_id=d.agent_id AND d.state IN ('consumer_approved','out_for_delivery') THEN c.phone ELSE NULL END AS consumer_phone,
        CASE WHEN d.assignment_id=b.current_assignment_id AND b.agent_id=d.agent_id AND d.state IN ('consumer_approved','out_for_delivery') THEN COALESCE(b.service_address,c.address) ELSE NULL END AS consumer_address,
        a.agency_name,b.current_assignment_id
        FROM delivery_assignments d JOIN bookings b ON b.booking_id=d.booking_id
        JOIN consumers c ON c.consumer_id=b.consumer_id JOIN agencies a ON a.agency_id=b.agency_id
        LEFT JOIN inventory_reservations ir ON ir.booking_id=b.booking_id
        WHERE d.agent_id=%s ORDER BY d.assignment_id DESC LIMIT 500""", (agent_id,))


def get_agent_booking_detail(booking_id, agent_id):
    rows = execute_query("""SELECT d.assignment_id,d.booking_id,d.state,d.consumer_approval,d.approval_deadline,
        d.reason,d.created_at AS assigned_at,d.delivered_at,b.agency_id,b.cylinders_requested,b.booking_date,
        b.status,b.delivery_status,c.full_name AS consumer_name,COALESCE(ir.empty_returned,0) AS empty_returned,
        CASE WHEN d.assignment_id=b.current_assignment_id AND b.agent_id=d.agent_id AND d.state IN ('consumer_approved','out_for_delivery') THEN b.delivery_instructions ELSE NULL END AS delivery_instructions,
        CASE WHEN d.assignment_id=b.current_assignment_id AND b.agent_id=d.agent_id AND d.state IN ('consumer_approved','out_for_delivery') THEN c.phone ELSE NULL END AS consumer_phone,
        CASE WHEN d.assignment_id=b.current_assignment_id AND b.agent_id=d.agent_id AND d.state IN ('consumer_approved','out_for_delivery') THEN COALESCE(b.service_address,c.address) ELSE NULL END AS consumer_address,
        a.agency_name,b.current_assignment_id
        FROM delivery_assignments d JOIN bookings b ON b.booking_id=d.booking_id
        JOIN consumers c ON c.consumer_id=b.consumer_id JOIN agencies a ON a.agency_id=b.agency_id
        LEFT JOIN inventory_reservations ir ON ir.booking_id=b.booking_id
        WHERE d.agent_id=%s AND d.booking_id=%s AND d.assignment_id=b.current_assignment_id
        LIMIT 1""", (agent_id, booking_id))
    return rows[0] if rows else None


def list_available_bookings(agency_id):
    return execute_query("""SELECT booking_id,agency_id,cylinders_requested,booking_date,status,delivery_status
        FROM bookings WHERE agency_id=%s AND agent_id IS NULL AND status='allocated'
        AND COALESCE(delivery_status,'pending') NOT IN ('delivered','disputed','failed') ORDER BY booking_date LIMIT 100""", (agency_id,))


def get_chat_history(booking_id):
    return execute_query("SELECT * FROM delivery_chats WHERE booking_id=%s ORDER BY chat_id LIMIT 500", (booking_id,))


def chat_access(booking_id, actor):
    from app.core.access import booking_access
    rows = execute_query("SELECT booking_id,consumer_id,agency_id,agent_id FROM bookings WHERE booking_id=%s", (booking_id,))
    booking = booking_access(actor, rows[0] if rows else None)
    if actor["kind"] == "agent":
        delivery.require_approved(actor)
        scope(actor, booking["agency_id"])
    elif actor["kind"] != "consumer":
        raise HTTPException(403, "Delivery chat is private to the household and assigned agent.")
    return booking


def post_chat_message(booking_id, actor, message):
    with delivery.locked_booking(booking_id, actor) as booking:
        chat_access(booking_id, actor)
        chat_id = execute_query("INSERT INTO delivery_chats (booking_id,sender_type,sender_name,message) VALUES (%s,%s,%s,%s)",
                               (booking_id, actor["kind"], actor["full_name"], message), fetch=False)
        if actor["kind"] == "consumer" and booking.get("agent_id"):
            notify("agent", booking["agent_id"], "Delivery message", f"New message for booking #{booking_id}.", booking_id)
        elif actor["kind"] == "agent":
            notify("consumer", booking["consumer_id"], "Delivery message", f"New message for booking #{booking_id}.", booking_id)
        return execute_query("SELECT * FROM delivery_chats WHERE chat_id=%s", (chat_id,))[0]


def get_delivery_agents_metrics(agency_id=None):
    where = " WHERE a.agency_id=%s" if agency_id is not None else ""
    rows = execute_query(f"""SELECT a.agent_id,a.full_name,a.phone,a.agency_id,a.approval_status,a.availability,a.is_active,
        a.created_at,a.reviewed_at,a.review_reason,g.agency_name,
        COUNT(CASE WHEN d.state='delivered' THEN 1 END) AS total_deliveries,
        COUNT(CASE WHEN d.state IN ('assigned','agent_accepted','consumer_approved','out_for_delivery') THEN 1 END) AS active_deliveries,
        COALESCE(r.average_rating,0) AS average_rating,
        COALESCE(r.rating_count,0) AS rating_count
        FROM delivery_agents a JOIN agencies g ON g.agency_id=a.agency_id
        LEFT JOIN delivery_assignments d ON d.agent_id=a.agent_id
        LEFT JOIN (
            SELECT agent_id, ROUND(AVG(delivery_agent_rating),1) AS average_rating, COUNT(delivery_agent_rating) AS rating_count
            FROM bookings WHERE delivery_status='delivered' AND delivery_agent_rating IS NOT NULL GROUP BY agent_id
        ) r ON r.agent_id=a.agent_id{where}
        GROUP BY a.agent_id,a.full_name,a.phone,a.agency_id,a.approval_status,a.availability,a.is_active,
                 a.created_at,a.reviewed_at,a.review_reason,g.agency_name,r.average_rating,r.rating_count
        ORDER BY a.agent_id DESC""",
        (agency_id,) if where else ())
    for row in rows:
        row["average_rating"] = float(row["average_rating"]) if row.get("average_rating") else 0.0
        if not row["is_active"] or row["approval_status"] in {"suspended", "rejected"}:
            row["current_status"] = "deactivated"
        elif row["approval_status"] != "approved":
            row["current_status"] = "pending"
        elif row["active_deliveries"] > 0:
            row["current_status"] = "active_delivery"
        elif row["availability"]:
            row["current_status"] = "idle"
        else:
            row["current_status"] = "unavailable"
    return rows
