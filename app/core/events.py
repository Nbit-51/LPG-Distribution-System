import json
from app.database import execute_query


def audit(actor, action, entity, entity_id, metadata=None):
    return execute_query(
        "INSERT INTO platform_events (actor_type, actor_id, action, entity_type, entity_id, metadata) VALUES (%s,%s,%s,%s,%s,%s)",
        (actor.get("kind", "system"), actor.get("id"), action, entity, str(entity_id), json.dumps(metadata or {}, default=str)), fetch=False,
    )


def notify(kind, recipient_id, title, message, booking_id=None):
    if kind == "consumer":
        preferences = execute_query("SELECT in_app FROM consumer_preferences WHERE consumer_id=%s", (recipient_id,))
        if preferences and not preferences[0]["in_app"]:
            return
    execute_query(
        "INSERT INTO notifications (recipient_type,recipient_id,title,message,booking_id) VALUES (%s,%s,%s,%s,%s)",
        (kind, recipient_id, title, message, booking_id), fetch=False,
    )
