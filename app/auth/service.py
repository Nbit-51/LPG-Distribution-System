from datetime import datetime, timedelta, timezone
from jose import JWTError, jwt
import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
import re
import threading
import time
from collections import defaultdict

from app.database import execute_query
from app.config import settings

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")
ALGORITHM     = "HS256"
TOKEN_EXPIRE_H = 12
ADMIN_AUTH_FIELDS = "admin_id,username,full_name,email,role,agency_id,is_active,password_changed_at"
CONSUMER_AUTH_FIELDS = (
    "consumer_id,full_name,email,phone,address,consumer_type,cylinder_quota,agency_id,"
    "is_active,kyc_status,kyc_doc_type,kyc_doc_num,kyc_submitted_at,registered_at,password_changed_at"
)

def hash_password(password):
    encoded=password.encode("utf-8")
    if len(encoded)>72:
        raise ValueError("Password must be at most 72 UTF-8 bytes.")
    return bcrypt.hashpw(encoded,bcrypt.gensalt()).decode("ascii")


def verify_password(plain, hashed):
    if not isinstance(plain,str) or not isinstance(hashed,str) or len(plain.encode("utf-8"))>72:
        return False
    try:
        return bcrypt.checkpw(plain.encode("utf-8"),hashed.encode("ascii"))
    except (ValueError,UnicodeError):
        return False

# Cybersecurity: Password Strength Checker
def validate_password_strength(password: str) -> None:
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    if not re.search(r"[A-Z]", password):
        raise ValueError("Password must contain at least one uppercase letter.")
    if not re.search(r"[a-z]", password):
        raise ValueError("Password must contain at least one lowercase letter.")
    if not re.search(r"\d", password):
        raise ValueError("Password must contain at least one digit.")
    if not re.search(r"[!@#$%^&*(),.?\":{}|<>]", password):
        raise ValueError("Password must contain at least one special character.")

# Cybersecurity: Brute-Force lockout tracking (thread-safe, bounded)
_LOCKOUT_GUARD = threading.Lock()
FAILED_LOGINS = defaultdict(list)
IP_FAILED_LOGINS = defaultdict(list)
LOCKOUT_DURATION = 300  # 5 minutes
MAX_FAILED_ATTEMPTS = 5
MAX_LOCKOUT_BUCKETS = 2048


def client_ip(request) -> str | None:
    if not request or not request.client:
        return None
    return request.client.host


def _prune_buckets(now: float) -> None:
    for store in (FAILED_LOGINS, IP_FAILED_LOGINS):
        if len(store) <= MAX_LOCKOUT_BUCKETS:
            continue
        stale = [key for key, times in store.items() if not any(now - t < LOCKOUT_DURATION for t in times)]
        for key in stale:
            del store[key]
        if len(store) > MAX_LOCKOUT_BUCKETS:
            # Drop oldest tracked keys first if under active spray load
            for key in list(store.keys())[: len(store) - MAX_LOCKOUT_BUCKETS]:
                del store[key]


def check_brute_force_lockout(username_or_phone: str, ip: str = None):
    now = time.time()
    with _LOCKOUT_GUARD:
        if username_or_phone:
            attempts = [t for t in FAILED_LOGINS.get(username_or_phone, ()) if now - t < LOCKOUT_DURATION]
            if attempts:
                FAILED_LOGINS[username_or_phone] = attempts
            else:
                FAILED_LOGINS.pop(username_or_phone, None)
            if len(attempts) >= MAX_FAILED_ATTEMPTS:
                remaining = max(1, int(LOCKOUT_DURATION - (now - attempts[0])))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Too many failed login attempts. Account temporarily locked. Please try again in {remaining} seconds."
                )

        if ip:
            ip_attempts = [t for t in IP_FAILED_LOGINS.get(ip, ()) if now - t < LOCKOUT_DURATION]
            if ip_attempts:
                IP_FAILED_LOGINS[ip] = ip_attempts
            else:
                IP_FAILED_LOGINS.pop(ip, None)
            if len(ip_attempts) >= MAX_FAILED_ATTEMPTS:
                remaining = max(1, int(LOCKOUT_DURATION - (now - ip_attempts[0])))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Too many failed login attempts from this IP. Locked out for {remaining} seconds."
                )


def log_failed_login(username_or_phone: str, ip: str = None):
    now = time.time()
    with _LOCKOUT_GUARD:
        _prune_buckets(now)
        if username_or_phone:
            FAILED_LOGINS[username_or_phone].append(now)
        if ip:
            IP_FAILED_LOGINS[ip].append(now)


def clear_failed_logins(username_or_phone: str, ip: str = None):
    with _LOCKOUT_GUARD:
        if username_or_phone in FAILED_LOGINS:
            del FAILED_LOGINS[username_or_phone]
        if ip in IP_FAILED_LOGINS:
            del IP_FAILED_LOGINS[ip]

def create_access_token(data: dict) -> str:
    payload = data.copy()
    payload["iat"] = datetime.now(timezone.utc).timestamp()
    payload["exp"] = datetime.now(timezone.utc) + timedelta(hours=TOKEN_EXPIRE_H)
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)

# ── Admin ─────────────────────────────────────────────────
def get_admin_by_username(username):
    rows = execute_query("SELECT * FROM admins WHERE username=%s AND is_active=TRUE", (username,))
    return rows[0] if rows else None

def get_admin_by_id(admin_id):
    rows = execute_query(f"SELECT {ADMIN_AUTH_FIELDS} FROM admins WHERE admin_id=%s AND is_active=TRUE", (admin_id,))
    return rows[0] if rows else None

def authenticate_admin(username, password, ip: str = None):
    check_brute_force_lockout(username, ip)
    admin = get_admin_by_username(username)
    if not admin or not verify_password(password, admin["password_hash"]):
        log_failed_login(username, ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password.")
    clear_failed_logins(username, ip)
    execute_query("UPDATE admins SET last_login=NOW() WHERE admin_id=%s", (admin["admin_id"],), fetch=False)
    return admin

def get_current_admin(token: str = Depends(oauth2_scheme)):
    exc = HTTPException(status.HTTP_401_UNAUTHORIZED, "Could not validate credentials.",
                        headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
        sub = payload.get("sub", "")
        if not isinstance(sub, str) or not sub.isdecimal():
            raise exc
        admin_id = sub
        if not admin_id:
            raise exc
    except (JWTError, ValueError, TypeError):
        raise exc
    admin = get_admin_by_id(int(admin_id))
    if not admin:
        raise exc
    validate_token_user(payload, admin)
    return admin

def require_superadmin(admin=Depends(get_current_admin)):
    if admin["role"] != "superadmin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Superadmin access required.")
    return admin

def register_admin(username, password, full_name, email, role="viewer", agency_id=None):
    if get_admin_by_username(username):
        raise ValueError(f"Username '{username}' already exists.")
    admin_id = execute_query(
        "INSERT INTO admins (username, password_hash, full_name, email, role, agency_id) VALUES (%s,%s,%s,%s,%s,%s)",
        (username, hash_password(password), full_name, email, role, agency_id), fetch=False,
    )
    return get_admin_by_id(admin_id)

# ── Consumer ──────────────────────────────────────────────
def get_consumer_by_phone_auth(phone):
    rows = execute_query("SELECT * FROM consumers WHERE phone=%s", (phone,))
    return rows[0] if rows else None

def get_consumer_by_phone_or_email_auth(phone_or_email):
    if "@" in phone_or_email:
        rows = execute_query("SELECT * FROM consumers WHERE email=%s", (phone_or_email,))
    else:
        rows = execute_query("SELECT * FROM consumers WHERE phone=%s", (phone_or_email,))
    return rows[0] if rows else None

def get_consumer_by_id_auth(consumer_id):
    rows = execute_query(f"SELECT {CONSUMER_AUTH_FIELDS} FROM consumers WHERE consumer_id=%s AND is_active=TRUE", (consumer_id,))
    return rows[0] if rows else None

def register_consumer_account(full_name, phone, address, password, consumer_type, agency_id, email=None):
    if consumer_type not in ("domestic", "essential", "commercial"):
        raise ValueError("Unknown consumer type.")
    if not re.fullmatch(r"[0-9]{10,15}", phone) or not full_name.strip() or not address.strip():
        raise ValueError("Provide a name, address and valid phone number.")
    if not execute_query("SELECT agency_id FROM agencies WHERE agency_id=%s AND is_active=TRUE", (agency_id,)):
        raise ValueError("Select an active agency.")
    existing = execute_query("SELECT consumer_id, full_name FROM consumers WHERE phone=%s", (phone,))
    if existing:
        raise ValueError(
            f"Account with phone {phone} already exists (Name: {existing[0]['full_name']}). Please login instead."
        )
    if email:
        existing_email = execute_query("SELECT consumer_id, full_name FROM consumers WHERE email=%s", (email,))
        if existing_email:
            raise ValueError(
                f"Account with email {email} already exists (Name: {existing_email[0]['full_name']}). Please login instead."
            )
    quota_map = {"domestic": 2, "essential": 5, "commercial": 10}
    quota = quota_map.get(consumer_type, 2)
    consumer_id = execute_query(
        "INSERT INTO consumers (full_name, email, phone, address, consumer_type, cylinder_quota, agency_id, password_hash) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
        (full_name, email, phone, address, consumer_type, quota, agency_id, hash_password(password)),
        fetch=False,
    )
    return get_consumer_by_id_auth(consumer_id)

def authenticate_consumer(phone_or_email, password, ip: str = None):
    check_brute_force_lockout(phone_or_email, ip)
    consumer = get_consumer_by_phone_or_email_auth(phone_or_email)
    if not consumer:
        log_failed_login(phone_or_email, ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Phone number or email not registered.")
    if not consumer.get("password_hash") or not verify_password(password, consumer["password_hash"]):
        log_failed_login(phone_or_email, ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect password.")
    if not consumer["is_active"]:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account is deactivated.")
    clear_failed_logins(phone_or_email, ip)
    return consumer

def create_consumer_token(consumer_id):
    return create_access_token({"sub": f"consumer:{consumer_id}"})

def get_current_consumer(token: str = Depends(oauth2_scheme)):
    exc = HTTPException(status.HTTP_401_UNAUTHORIZED, "Could not validate credentials.",
                        headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
        sub = payload.get("sub", "")
        if not sub.startswith("consumer:"):
            raise exc
        consumer_id = int(sub.split(":")[1])
    except (JWTError, ValueError):
        raise exc
    consumer = get_consumer_by_id_auth(consumer_id)
    if not consumer:
        raise exc
    validate_token_user(payload, consumer)
    return consumer

def create_agent_token(agent_id):
    return create_access_token({"sub": f"agent:{agent_id}"})

def get_current_agent(token: str = Depends(oauth2_scheme)):
    exc = HTTPException(status.HTTP_401_UNAUTHORIZED, "Could not validate credentials.",
                        headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
        sub = payload.get("sub", "")
        if not sub.startswith("agent:"):
            raise exc
        agent_id = int(sub.split(":")[1])
    except (JWTError, ValueError):
        raise exc
    from app.delivery_agents.service import get_agent_by_id
    agent = get_agent_by_id(agent_id)
    if not agent or not agent.get("is_active"):
        raise exc
    validate_token_user(payload, agent)
    return agent

def validate_token_user(payload, user):
    changed = user.get("password_changed_at")
    if changed:
        if changed.tzinfo is None:
            changed = changed.replace(tzinfo=timezone.utc)
        if payload.get("iat", 0) < changed.timestamp():
            raise HTTPException(401, "Password changed. Sign in again.")
