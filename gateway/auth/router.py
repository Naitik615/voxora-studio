"""User authentication, email OTP verification, session tokens, and anti-abuse device token checks."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from threading import Lock
from uuid import UUID, uuid4

import psycopg
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from gateway.core.config import setting, test_mode
from gateway.core.db import db
from gateway.core.mailer import build_branded_email, send_email

router = APIRouter(prefix="/api", tags=["auth"])
_AUTH_BUCKETS: dict[str, list[float]] = defaultdict(list)
_AUTH_LOCK = Lock()


def _rate_limit(key: str, limit: int, window_sec: int = 300) -> None:
    import time

    now = time.monotonic()
    with _AUTH_LOCK:
        hits = [t for t in _AUTH_BUCKETS[key] if now - t < window_sec]
        if len(hits) >= limit:
            _AUTH_BUCKETS[key] = hits
            raise HTTPException(429, "Too many attempts. Please wait a few minutes and try again.")
        hits.append(now)
        _AUTH_BUCKETS[key] = hits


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


def _send_otp_email(email: str, code: str, full_name: str = "") -> bool:
    text, html = build_branded_email(
        "Verify your Voxora account",
        full_name or email.split("@")[0],
        [
            "Use the 6-digit verification code below to complete your Voxora account registration.",
            "This code expires in 15 minutes. If you did not request this, you can safely ignore this email.",
        ],
        highlight=code,
    )
    return send_email(email, "Verify your Voxora account", text, html=html)


def _send_application_submitted_email(email: str, full_name: str = "") -> bool:
    origin = setting("VOXORA_PUBLIC_URL", "https://voxora-studio-mu.vercel.app").rstrip("/")
    text, html = build_branded_email(
        "Application received — Pending approval",
        full_name or email.split("@")[0],
        [
            "Your application has been successfully submitted and your email is verified.",
            "Our admin team is reviewing your request and will let you into Voxora Studio soon. You will receive another email as soon as your account is approved.",
        ],
        cta_label="Visit Voxora Studio",
        cta_url=f"{origin}/",
    )
    return send_email(email, "Your Voxora application has been submitted", text, html=html)


def _create_and_send_otp(c, email: str, full_name: str = "") -> tuple[bool, str | None]:
    code = f"{secrets.randbelow(900000) + 100000}"
    code_hash = hashlib.sha256(code.encode()).hexdigest()
    expires = datetime.now(timezone.utc) + timedelta(minutes=15)
    c.execute(
        """INSERT INTO voxora_v2.email_otps (email, code_hash, expires_at, attempts)
           VALUES (%s, %s, %s, 0)
           ON CONFLICT (email) DO UPDATE
           SET code_hash=excluded.code_hash, expires_at=excluded.expires_at, attempts=0, created_at=now()""",
        (email, code_hash, expires),
    )
    sent = _send_otp_email(email, code, full_name=full_name)
    # In test_mode when Resend isn't configured, return dev_code so flows remain testable
    return sent, (code if (not sent and test_mode()) else None)


def _sign_session(token: str, uid: UUID) -> str:
    sig = hmac.new(_device_secret(), f"{token}:{uid}".encode(), hashlib.sha256).hexdigest()[:24]
    return f"{token}.{sig}"


def _parse_session_cookie(cookie_val: str | None) -> str | None:
    if not cookie_val:
        return None
    if "." in cookie_val:
        token, _sig = cookie_val.rsplit(".", 1)
        return token
    return cookie_val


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
    response.set_cookie(
        "voxora_session",
        _sign_session(token, uid),
        httponly=True,
        samesite=samesite,
        secure=secure,
        max_age=14 * 86400,
    )
    response.set_cookie(
        "voxora_device",
        _sign_device(device_id),
        httponly=True,
        samesite=samesite,
        secure=secure,
        max_age=365 * 86400,
    )


def session_user(voxora_session: str | None = Cookie(None)) -> UUID:
    token = _parse_session_cookie(voxora_session)
    if not token:
        raise HTTPException(401, "Sign in to continue.")
    with db() as c:
        row = c.execute(
            "SELECT user_id FROM voxora_v2.sessions WHERE token_hash=%s AND expires_at>now()",
            (hashlib.sha256(token.encode()).hexdigest(),),
        ).fetchone()
    if not row:
        raise HTTPException(401, "Session expired. Sign in again.")
    uid = row[0]
    if voxora_session and "." in voxora_session:
        expected = _sign_session(token, uid)
        if not hmac.compare_digest(expected, voxora_session):
            raise HTTPException(401, "Invalid session signature. Sign in again.")
    return uid


def _is_operator(uid: UUID) -> bool:
    from gateway.orders.router import operator_ids

    return uid in operator_ids()


def current_user(uid: UUID = Depends(session_user)) -> UUID:
    with db() as c:
        row = c.execute("SELECT email_verified, approved FROM voxora_v2.users WHERE id=%s", (uid,)).fetchone()
    if not row:
        raise HTTPException(401, "Account not found.")
    if not row[0]:
        raise HTTPException(403, "Verify your email address to continue.")
    if not row[1] and not _is_operator(uid):
        raise HTTPException(403, "Your application is pending admin approval.")
    return uid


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


class RegisterIn(Credentials):
    full_name: str = Field(default="", max_length=120)


class VerifyOtpIn(BaseModel):
    email: str
    code: str = Field(min_length=6, max_length=6)


class ResendOtpIn(BaseModel):
    email: str


@router.post("/auth/register")
def register(
    body: RegisterIn,
    request: Request,
    response: Response,
    voxora_device: str | None = Cookie(None),
):
    ip_addr = request.client.host if request.client else ""
    _rate_limit(f"login:{ip_addr}:{body.email}", limit=10, window_sec=300)
    device_id = _verify_device(voxora_device) or secrets.token_hex(16)
    canon = canonicalize_email(body.email)
    full_name = body.full_name.strip()[:120] or body.email.split("@")[0]
    expires = datetime.now(timezone.utc) + timedelta(hours=24)

    with db() as c:
        if c.execute("SELECT 1 FROM voxora_v2.users WHERE email=%s", (body.email,)).fetchone():
            raise HTTPException(409, "An account with this email already exists.")
        if not test_mode():
            if c.execute("SELECT 1 FROM voxora_v2.users WHERE canonical_email=%s", (canon,)).fetchone():
                raise HTTPException(409, "An account with this email already exists.")
            dev = c.execute("SELECT account_count FROM voxora_v2.device_tokens WHERE device_id=%s", (device_id,)).fetchone()
            if dev and dev[0] >= 2:
                raise HTTPException(429, "Device account limit reached. Sign in with your existing account.")

        c.execute(
            """INSERT INTO voxora_v2.pending_signups
               (email, canonical_email, full_name, password_hash, device_id, ip_addr, expires_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (email) DO UPDATE
               SET canonical_email=excluded.canonical_email,
                   full_name=excluded.full_name,
                   password_hash=excluded.password_hash,
                   device_id=excluded.device_id,
                   ip_addr=excluded.ip_addr,
                   expires_at=excluded.expires_at,
                   created_at=now()""",
            (body.email, canon, full_name, digest_password(body.password), device_id, ip_addr, expires),
        )
        sent, dev_code = _create_and_send_otp(c, body.email, full_name=full_name)

    return {
        "verification_required": True,
        "email": body.email,
        "email_sent": sent,
        "dev_code": dev_code,
    }


@router.post("/auth/verify-email")
def verify_email(
    body: VerifyOtpIn,
    request: Request,
    response: Response,
    voxora_device: str | None = Cookie(None),
):
    email = body.email.strip().lower()
    code_hash = hashlib.sha256(body.code.strip().encode()).hexdigest()
    with db() as c:
        otp = c.execute(
            "SELECT code_hash, expires_at, attempts FROM voxora_v2.email_otps WHERE email=%s",
            (email,),
        ).fetchone()
        if not otp:
            raise HTTPException(404, "No verification code found. Request a new one.")
        if otp[2] >= 5:
            raise HTTPException(429, "Too many wrong attempts. Request a new code.")
        if otp[1] < datetime.now(timezone.utc):
            raise HTTPException(400, "Verification code expired. Request a new one.")
        if not hmac.compare_digest(otp[0], code_hash):
            c.execute("UPDATE voxora_v2.email_otps SET attempts=attempts+1 WHERE email=%s", (email,))
            raise HTTPException(400, "Invalid verification code.")

        pending = c.execute(
            "SELECT canonical_email, full_name, password_hash, device_id, ip_addr FROM voxora_v2.pending_signups WHERE email=%s",
            (email,),
        ).fetchone()
        if pending:
            uid = uuid4()
            is_approved = _is_operator(uid)
            try:
                c.execute(
                    """INSERT INTO voxora_v2.users
                       (id, email, canonical_email, full_name, password_hash, email_verified, approved)
                       VALUES (%s, %s, %s, %s, %s, true, %s)""",
                    (uid, email, pending[0], pending[1], pending[2], is_approved),
                )
            except psycopg.errors.UniqueViolation:
                raise HTTPException(409, "Account already verified. Please sign in.")
            dev_id = pending[3] or _verify_device(voxora_device) or secrets.token_hex(16)
            ip_val = pending[4] or (request.client.host if request.client else "")
            c.execute(
                """INSERT INTO voxora_v2.device_tokens (device_id, first_user_id, account_count, last_ip)
                   VALUES (%s, %s, 1, %s)
                   ON CONFLICT (device_id) DO UPDATE
                   SET account_count = voxora_v2.device_tokens.account_count + 1,
                       last_ip = excluded.last_ip,
                       updated_at = now()""",
                (dev_id, uid, ip_val),
            )
            c.execute("DELETE FROM voxora_v2.pending_signups WHERE email=%s", (email,))
            full_name = pending[1]
            tier = "standard"
            approved = is_approved
        else:
            row = c.execute(
                "UPDATE voxora_v2.users SET email_verified=true WHERE email=%s RETURNING id, tier, full_name, approved",
                (email,),
            ).fetchone()
            if not row:
                raise HTTPException(404, "Account not found.")
            uid, tier, full_name, approved = row[0], row[1], row[2] or "", bool(row[3])
            dev_id = _verify_device(voxora_device) or secrets.token_hex(16)
            ip_val = request.client.host if request.client else ""
        c.execute("DELETE FROM voxora_v2.email_otps WHERE email=%s", (email,))

    if not approved:
        _send_application_submitted_email(email, full_name=full_name)
    _issue_cookies(response, uid, dev_id, ip_val)
    return {
        "id": str(uid),
        "email": email,
        "full_name": full_name,
        "tier": tier,
        "email_verified": True,
        "approved": approved,
    }


@router.post("/auth/resend-code")
def resend_code(body: ResendOtpIn, request: Request):
    email = body.email.strip().lower()
    ip_addr = request.client.host if request.client else ""
    _rate_limit(f"resend:{ip_addr}:{email}", limit=5, window_sec=300)
    with db() as c:
        pend = c.execute("SELECT full_name FROM voxora_v2.pending_signups WHERE email=%s", (email,)).fetchone()
        if pend:
            sent, dev_code = _create_and_send_otp(c, email, full_name=pend[0])
            return {"email_sent": sent, "dev_code": dev_code}
        user_row = c.execute("SELECT email_verified, full_name FROM voxora_v2.users WHERE email=%s", (email,)).fetchone()
        if not user_row:
            raise HTTPException(404, "Account not found.")
        if user_row[0]:
            raise HTTPException(400, "Email is already verified.")
        sent, dev_code = _create_and_send_otp(c, email, full_name=user_row[1] or "")
    return {"email_sent": sent, "dev_code": dev_code}


@router.post("/auth/login")
def login(
    body: Credentials,
    request: Request,
    response: Response,
    voxora_device: str | None = Cookie(None),
):
    ip_addr = request.client.host if request.client else ""
    _rate_limit(f"login:{ip_addr}:{body.email}", limit=10, window_sec=300)
    device_id = _verify_device(voxora_device) or secrets.token_hex(16)
    with db() as c:
        row = c.execute(
            "SELECT id, password_hash, tier, email_verified, full_name, approved FROM voxora_v2.users WHERE email=%s",
            (body.email,),
        ).fetchone()
        if not row:
            pend = c.execute(
                "SELECT password_hash, full_name FROM voxora_v2.pending_signups WHERE email=%s",
                (body.email,),
            ).fetchone()
            if pend and check_password(body.password, pend[0]):
                sent, dev_code = _create_and_send_otp(c, body.email, full_name=pend[1])
                return {
                    "verification_required": True,
                    "email": body.email,
                    "email_sent": sent,
                    "dev_code": dev_code,
                }
            raise HTTPException(401, "Incorrect email or password.")
        if not check_password(body.password, row[1]):
            raise HTTPException(401, "Incorrect email or password.")
        if not row[3]:
            sent, dev_code = _create_and_send_otp(c, body.email, full_name=row[4] or "")
            return {
                "verification_required": True,
                "email": body.email,
                "email_sent": sent,
                "dev_code": dev_code,
            }
    approved = bool(row[5]) or _is_operator(row[0])
    _issue_cookies(response, row[0], device_id, ip_addr)
    return {
        "id": str(row[0]),
        "email": body.email,
        "full_name": row[4] or "",
        "tier": row[2],
        "email_verified": True,
        "approved": approved,
    }


@router.post("/auth/logout")
def logout(response: Response, voxora_session: str | None = Cookie(None)):
    token = _parse_session_cookie(voxora_session)
    if token:
        with db() as c:
            c.execute(
                "DELETE FROM voxora_v2.sessions WHERE token_hash=%s",
                (hashlib.sha256(token.encode()).hexdigest(),),
            )
    cross_site = setting("VOXORA_PUBLIC_URL", "").startswith("https://")
    secure = (not test_mode()) or cross_site
    samesite = "none" if cross_site else "lax"
    response.delete_cookie("voxora_session", httponly=True, samesite=samesite, secure=secure)
    return {"ok": True}


@router.get("/me")
def me(uid: UUID = Depends(session_user)):
    with db() as c:
        row = c.execute(
            "SELECT email, tier, email_verified, full_name, approved, product_slots FROM voxora_v2.users WHERE id=%s",
            (uid,),
        ).fetchone()
    if not row:
        raise HTTPException(401, "Account not found.")
    return {
        "id": str(uid),
        "email": row[0],
        "tier": row[1],
        "email_verified": row[2],
        "full_name": row[3] or "",
        "approved": bool(row[4]) or _is_operator(uid),
        "product_slots": int(row[5] or 3),
    }
