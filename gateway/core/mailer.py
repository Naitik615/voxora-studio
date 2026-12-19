"""Shared email sender supporting Gmail/SMTP App Password and Resend API."""
from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

import httpx

from gateway.core.config import int_setting, setting


def send_email(to_email: str, subject: str, text: str, idempotency_key: str | None = None) -> bool:
    smtp_user = setting("SMTP_USER")
    smtp_pass = setting("SMTP_PASS")
    if smtp_user and smtp_pass:
        host = setting("SMTP_HOST", "smtp.gmail.com")
        port = int_setting("SMTP_PORT", 465)
        sender = setting("SMTP_FROM") or smtp_user
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = sender
        msg["To"] = to_email
        msg.set_content(text)
        try:
            with smtplib.SMTP_SSL(host, port, timeout=15) as server:
                server.login(smtp_user, smtp_pass)
                server.send_message(msg)
            return True
        except Exception:
            logging.exception("SMTP email failed to %s", to_email)
            return False

    resend_key = setting("RESEND_API_KEY")
    resend_from = setting("RESEND_FROM")
    if resend_key and resend_from:
        headers = {"Authorization": f"Bearer {resend_key}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        try:
            with httpx.Client(timeout=15) as client:
                r = client.post(
                    "https://api.resend.com/emails",
                    headers=headers,
                    json={"from": resend_from, "to": [to_email], "subject": subject, "text": text},
                )
                r.raise_for_status()
            return True
        except Exception:
            logging.exception("Resend email failed to %s", to_email)
            return False

    return False
