"""User authentication, session tokens, and anti-abuse device token checks."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import psycopg
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from gateway.core.config import setting, test_mode
from gateway.core.db import db

router = APIRouter(prefix="/api", tags=["auth"])


def _device_secret() -> bytes:
    return (setting("VOXORA_DEVICE_SECRET") or setting("VELONA_API_KEY") or "voxora-dev-device-secret").encode()


def _sign_device(device_id: str) -> str:
    sig = hmac.new(_device_secret(), device_id.encode(), hashlib.sha256).hexdigest()[:24]
    return f"{device_id}.{sig}"


def _verify_device(cookie_val: str | None) -> str | None:
    if not cookie_val or "." not in cookie_val:
        return None
    device_id, sig = cookie_val.rsplit(".", 1)
    expected = hmac.new(_device_secret(), device_id.encode(), hashlib.sha256).hexdigest()[:24]
    if hmac.compare_digest(expected, sig):
        return device_id
    return None


def canonicalize_email(email: str) -> str:
    local, domain = email.strip().lower().split("@", 1)
    if "+" in local:
        local = local.split("+", 1)[0]
    if domain in ("gmail.com", "googlemail.com"):
        local = local.replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"


def digest_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1).hex()
    return f"{salt.hex()}:{derived}"


def check_password(password: str, stored: str) -> bool:
    try:
        salt, expected = stored.split(":", 1)
        actual = digest_password(password, bytes.fromhex(salt)).split(":")[1]
        return secrets.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def _issue_cookies(response: Response, uid: UUID, device_id: str, ip_addr: str) -> None:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=14)
    with db() as c:
        c.execute(
            """INSERT INTO voxora_v2.sessions (token_hash, user_id, device_id, ip_addr, expires_at)
               VALUES (%s, %s, %s, %s, %s)""",
            (hashlib.sha256(token.encode()).hexdigest(), uid, device_id, ip_addr, expires),
        )
    cross_site = setting("VOXORA_PUBLIC_URL", "").startswith("https://")
    secure = (not test_mode()) or cross_site
    samesite = "none" if cross_site else "lax"
    response.set_cookie("voxora_session", token, httponly=True, samesite=samesite, secure=secure, max_age=14 * 86400)
    response.set_cookie(
        "voxora_device",
        _sign_device(device_id),
        httponly=True,
        samesite=samesite,
        secure=secure,
        max_age=365 * 86400,
    )


def current_user(voxora_session: str | None = Cookie(None)) -> UUID:
    if not voxora_session:
        raise HTTPException(401, "Sign in to continue.")
    with db() as c:
        row = c.execute(
            "SELECT user_id FROM voxora_v2.sessions WHERE token_hash=%s AND expires_at>now()",
            (hashlib.sha256(voxora_session.encode()).hexdigest(),),
        ).fetchone()
    if not row:
        raise HTTPException(401, "Session expired. Sign in again.")
    return row[0]


class Credentials(BaseModel):
    email: str
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        value = value.strip().lower()
        if len(value) > 254 or value.count("@") != 1 or "." not in value.split("@")[1]:
            raise ValueError("Enter a valid email address.")
        return value


@router.post("/auth/register")
def register(
    body: Credentials,
    request: Request,
    response: Response,
    voxora_device: str | None = Cookie(None),
):
    ip_addr = request.client.host if request.client else ""
    device_id = _verify_device(voxora_device) or secrets.token_hex(16)
    canon = canonicalize_email(body.email)
    uid = uuid4()

    with db() as c:
        if not test_mode():
            # Anti-abuse: block canonical email duplicates and >2 accounts per device
            if c.execute("SELECT 1 FROM voxora_v2.users WHERE canonical_email=%s", (canon,)).fetchone():
                raise HTTPException(409, "An account with this email already exists.")
            dev = c.execute("SELECT account_count FROM voxora_v2.device_tokens WHERE device_id=%s", (device_id,)).fetchone()
            if dev and dev[0] >= 2:
                raise HTTPException(429, "Device account limit reached. Sign in with your existing account.")

        try:
            c.execute(
                "INSERT INTO voxora_v2.users (id, email, canonical_email, password_hash) VALUES (%s, %s, %s, %s)",
                (uid, body.email, canon, digest_password(body.password)),
            )
        except psycopg.errors.UniqueViolation:
            raise HTTPException(409, "Email already registered.")

        c.execute(
            """INSERT INTO voxora_v2.device_tokens (device_id, first_user_id, account_count, last_ip)
               VALUES (%s, %s, 1, %s)
               ON CONFLICT (device_id) DO UPDATE
               SET account_count = voxora_v2.device_tokens.account_count + 1,
                   last_ip = excluded.last_ip,
                   updated_at = now()""",
            (device_id, uid, ip_addr),
        )

    _issue_cookies(response, uid, device_id, ip_addr)
    return {"id": str(uid), "email": body.email, "tier": "standard"}


@router.post("/auth/login")
def login(
    body: Credentials,
    request: Request,
    response: Response,
    voxora_device: str | None = Cookie(None),
):
    ip_addr = request.client.host if request.client else ""
    device_id = _verify_device(voxora_device) or secrets.token_hex(16)
    with db() as c:
        row = c.execute(
            "SELECT id, password_hash, tier FROM voxora_v2.users WHERE email=%s",
            (body.email,),
        ).fetchone()
    if not row or not check_password(body.password, row[1]):
        raise HTTPException(401, "Incorrect email or password.")
    _issue_cookies(response, row[0], device_id, ip_addr)
    return {"id": str(row[0]), "email": body.email, "tier": row[2]}


@router.post("/auth/logout")
def logout(response: Response, voxora_session: str | None = Cookie(None)):
    if voxora_session:
        with db() as c:
            c.execute(
                "DELETE FROM voxora_v2.sessions WHERE token_hash=%s",
                (hashlib.sha256(voxora_session.encode()).hexdigest(),),
            )
    response.delete_cookie("voxora_session")
    return {"ok": True}


@router.get("/me")
def me(uid: UUID = Depends(current_user)):
    with db() as c:
        row = c.execute("SELECT email, tier FROM voxora_v2.users WHERE id=%s", (uid,)).fetchone()
    if not row:
        raise HTTPException(401, "Account not found.")
    return {"id": str(uid), "email": row[0], "tier": row[1]}
