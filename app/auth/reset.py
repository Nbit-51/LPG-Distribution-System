import hashlib
import secrets
import smtplib
from email.message import EmailMessage
from datetime import datetime, timedelta, timezone
from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from app.config import settings
from app.database import execute_query, transaction
from app.auth.service import validate_password_strength, hash_password, check_brute_force_lockout, log_failed_login, client_ip
from app.core.events import audit

router = APIRouter(prefix="/auth/password-reset", tags=["Password reset"])
TABLES = {"admin": ("admins","admin_id","username"), "consumer": ("consumers","consumer_id","email"), "agent": ("delivery_agents","agent_id","phone")}


class ResetRequest(BaseModel):
    kind: Literal["consumer", "admin"] = "consumer"
    account: str = Field(min_length=1, max_length=100)


class ResetConfirm(BaseModel):
    token: str = Field(min_length=32, max_length=200)
    password: str = Field(min_length=8, max_length=72)


@router.post("/request")
def request_reset(body: ResetRequest, request: Request):
    ip = client_ip(request) or "unknown"
    check_brute_force_lockout("reset:" + body.account, ip)
    log_failed_login("reset:" + body.account, ip)
    if not settings.smtp_host or not settings.smtp_from:
        raise HTTPException(503, "Email password reset is not configured. Contact your administrator.")
    table, key, login = TABLES[body.kind]
    rows = execute_query(f"SELECT {key}, email FROM {table} WHERE {login}=%s AND is_active=TRUE", (body.account,))
    if rows and rows[0].get("email"):
        token = secrets.token_urlsafe(40)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with transaction():
            execute_query("UPDATE password_reset_tokens SET used_at=UTC_TIMESTAMP() WHERE actor_type=%s AND actor_id=%s AND used_at IS NULL", (body.kind,rows[0][key]), fetch=False)
            execute_query("INSERT INTO password_reset_tokens(token_hash,actor_type,actor_id,expires_at) VALUES (%s,%s,%s,%s)",
                          (token_hash,body.kind,rows[0][key],datetime.now(timezone.utc).replace(tzinfo=None)+timedelta(minutes=settings.reset_token_minutes)),fetch=False)
        message = EmailMessage()
        message["Subject"] = "LPG System password reset"
        message["From"] = settings.smtp_from
        message["To"] = rows[0]["email"]
        message.set_content(f"Your single-use password reset token is:\n{token}\nExpires in {settings.reset_token_minutes} minutes. Enter it on the password reset screen.")
        try:
            # Perform network SMTP outside the DB transaction so slow relays never exhaust the pool.
            with smtplib.SMTP(settings.smtp_host,settings.smtp_port,timeout=10) as smtp:
                smtp.starttls()
                if settings.smtp_username:
                    smtp.login(settings.smtp_username,settings.smtp_password)
                smtp.send_message(message)
        except (OSError,smtplib.SMTPException):
            execute_query("DELETE FROM password_reset_tokens WHERE token_hash=%s", (token_hash,), fetch=False)
            raise HTTPException(503,"Reset email could not be sent. Try again later.")
    return {"message":"If the account has a registered email, a reset token has been sent."}


@router.post("/confirm")
def confirm_reset(body: ResetConfirm):
    validate_password_strength(body.password)
    with transaction():
        rows = execute_query("SELECT * FROM password_reset_tokens WHERE token_hash=%s FOR UPDATE", (hashlib.sha256(body.token.encode()).hexdigest(),))
        if not rows or rows[0]["used_at"] or rows[0]["expires_at"] <= datetime.now(timezone.utc).replace(tzinfo=None):
            raise HTTPException(400,"Reset token is invalid or expired.")
        row=rows[0]
        table,key,_=TABLES[row["actor_type"]]
        execute_query(f"UPDATE {table} SET password_hash=%s,password_changed_at=UTC_TIMESTAMP(6) WHERE {key}=%s", (hash_password(body.password),row["actor_id"]),fetch=False)
        execute_query("UPDATE password_reset_tokens SET used_at=UTC_TIMESTAMP() WHERE actor_type=%s AND actor_id=%s AND used_at IS NULL",(row["actor_type"],row["actor_id"]),fetch=False)
        audit({"kind":row["actor_type"],"id":row["actor_id"]},"password_reset","account",row["actor_id"])
    return {"message":"Password changed. Sign in with your new password."}
