"""Shared email sender supporting Gmail/SMTP App Password and Resend API with branded HTML templates."""
from __future__ import annotations

import html as html_lib
import logging
import smtplib
from email.message import EmailMessage

import httpx

from gateway.core.config import int_setting, setting


def build_branded_email(
    title: str,
    greeting_name: str,
    paragraphs: list[str],
    highlight: str | None = None,
    cta_label: str | None = None,
    cta_url: str | None = None,
) -> tuple[str, str]:
    """Return (plain_text, html_body) for a consistent professional Voxora email."""
    name = (greeting_name or "there").strip()
    plain_lines = [f"Hi {name},", ""]
    for p in paragraphs:
        plain_lines.extend([p, ""])
    if highlight:
        plain_lines.extend([highlight, ""])
    if cta_label and cta_url:
        plain_lines.extend([f"{cta_label}: {cta_url}", ""])
    plain_lines.append("— The Voxora Team")
    plain_text = "\n".join(plain_lines)

    body_html = "".join(
        f'<p style="margin:0 0 14px;color:#334155;font-size:15px;line-height:1.6;">{html_lib.escape(p)}</p>'
        for p in paragraphs
    )
    hl_html = (
        f'<div style="margin:18px 0;padding:16px 20px;border-radius:12px;background:#f9f1e9;border:1px solid #e6cdb5;'
        f'text-align:center;font-size:24px;font-weight:800;letter-spacing:4px;color:#131b2e;">'
        f'{html_lib.escape(highlight)}</div>'
        if highlight
        else ""
    )
    cta_html = (
        f'<div style="margin:22px 0 8px;">'
        f'<a href="{html_lib.escape(cta_url)}" style="display:inline-block;padding:12px 22px;border-radius:10px;'
        f'background:#131b2e;color:#ffffff;text-decoration:none;font-weight:700;font-size:14px;">'
        f'{html_lib.escape(cta_label)}</a></div>'
        if cta_label and cta_url
        else ""
    )

    html_doc = f"""<!doctype html>
<html><body style="margin:0;padding:24px;background:#f6f6f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center">
    <table role="presentation" width="100%" style="max-width:560px;background:#ffffff;border:1px solid #e5e7ef;border-radius:16px;overflow:hidden;" cellspacing="0" cellpadding="0">
      <tr>
        <td style="background:linear-gradient(135deg,#131b2e 0%,#232b45 100%);padding:22px 28px;border-bottom:3px solid #c88a55;">
          <div style="font-size:11px;font-weight:700;letter-spacing:1.6px;color:#e4b584;text-transform:uppercase;">VOXORA STUDIO</div>
          <div style="font-size:20px;font-weight:700;color:#ffffff;margin-top:4px;">{html_lib.escape(title)}</div>
        </td>
      </tr>
      <tr>
        <td style="padding:28px;">
          <p style="margin:0 0 14px;color:#131b2e;font-size:15px;font-weight:600;">Hi {html_lib.escape(name)},</p>
          {body_html}
          {hl_html}
          {cta_html}
          <p style="margin:24px 0 0;padding-top:16px;border-top:1px solid #e5e7ef;color:#64748b;font-size:12px;">
            Voxora · AI Product Video Studio · This is an automated notification.
          </p>
        </td>
      </tr>
    </table>
  </td></tr></table>
</body></html>"""
    return plain_text, html_doc


def send_email(
    to_email: str,
    subject: str,
    text: str,
    idempotency_key: str | None = None,
    html: str | None = None,
) -> bool:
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
        if html:
            msg.add_alternative(html, subtype="html")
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
        payload: dict[str, object] = {"from": resend_from, "to": [to_email], "subject": subject, "text": text}
        if html:
            payload["html"] = html
        try:
            with httpx.Client(timeout=15) as client:
                r = client.post(
                    "https://api.resend.com/emails",
                    headers=headers,
                    json=payload,
                )
                r.raise_for_status()
            return True
        except Exception:
            logging.exception("Resend email failed to %s", to_email)
            return False

    return False
