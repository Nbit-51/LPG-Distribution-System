from fastapi import Depends, HTTPException
from jose import JWTError, jwt
from app.auth.service import oauth2_scheme, get_admin_by_id, get_consumer_by_id_auth, validate_token_user
from app.config import settings


def principal(token: str = Depends(oauth2_scheme)) -> dict:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
        sub = payload["sub"]
        if sub.startswith("consumer:"):
            record = get_consumer_by_id_auth(int(sub.split(":")[1]))
            kind = "consumer"
        elif sub.startswith("agent:"):
            from app.delivery_agents.service import get_agent_by_id
            record = get_agent_by_id(int(sub.split(":")[1]))
            kind = "agent"
        else:
            record = get_admin_by_id(int(sub))
            kind = "admin"
        if not record or not record.get("is_active"):
            raise ValueError("Inactive account")
        validate_token_user(payload, record)
    except (JWTError, KeyError, ValueError, TypeError, AttributeError):
        raise HTTPException(401, "Sign in again.", headers={"WWW-Authenticate": "Bearer"})
    return {**record, "kind": kind, "id": record.get("consumer_id") if kind == "consumer" else record.get("agent_id") if kind == "agent" else record["admin_id"]}


def admin(user=Depends(principal)):
    if user["kind"] != "admin":
        raise HTTPException(403, "Administrator access required.")
    return user


def operator(user=Depends(admin)):
    if user.get("role") not in ("superadmin", "agency_admin"):
        raise HTTPException(403, "Read-only accounts cannot change operational data.")
    return user


def scope(user, agency_id=None):
    if user["kind"] == "admin" and user.get("role") == "superadmin":
        return agency_id
    own = user.get("agency_id")
    if own is None or (agency_id is not None and int(agency_id) != int(own)):
        raise HTTPException(403, "This agency is outside your account's scope.")
    return own


def booking_access(user, booking, write=False):
    if not booking:
        raise HTTPException(404, "Booking not found.")
    if user["kind"] == "admin":
        scope(user, booking["agency_id"])
        if write and user.get("role") == "viewer":
            raise HTTPException(403, "Read-only access.")
    elif user["kind"] == "consumer":
        if booking["consumer_id"] != user["id"]:
            raise HTTPException(403, "This booking belongs to another account.")
    elif booking.get("agent_id") != user["id"]:
        raise HTTPException(403, "This delivery is not assigned to you.")
    return booking
