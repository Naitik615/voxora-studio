"""Finalization, quote-lock, video generation dispatch, Razorpay payments, and notifications."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from gateway.auth.router import current_user
from gateway.core import jobs, storage
from gateway.core.config import bool_setting, setting, test_mode
from gateway.core.db import db
from gateway.projects.router import require_project
from gateway.studio.router import compute_quote

router = APIRouter(prefix="/api", tags=["orders"])


def _send_email(uid: UUID, pid: UUID, stage: str) -> None:
    key = setting("RESEND_API_KEY")
    sender = setting("RESEND_FROM")
    origin = setting("VOXORA_PUBLIC_URL")
    if not key or not sender or not origin:
        return
    with db() as c:
        row = c.execute(
            "SELECT u.email, p.name FROM voxora_v2.users u JOIN voxora_v2.projects p ON p.user_id=u.id WHERE u.id=%s AND p.id=%s",
            (uid, pid),
        ).fetchone()
    if not row:
        return
    email, name = row
    subjects = {
        "submitted": ("Voxora order confirmed", f"Your video generation order for '{name}' has started."),
        "review": ("Your Voxora preview is ready", f"The watermarked preview for '{name}' is ready to review."),
        "paid": ("Your Voxora clean video is ready", f"Payment verified! Download your clean video for '{name}'."),
    }
    subject, body = subjects.get(stage, ("Voxora update", f"Update for '{name}'."))
    try:
        with httpx.Client(timeout=15) as client:
            r = client.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {key}",
                    "Idempotency-Key": f"voxora-{stage}-{pid}",
                },
                json={"from": sender, "to": [email], "subject": subject, "text": f"{body}\n\nStudio: {origin.rstrip('/')}/"},
            )
            r.raise_for_status()
    except Exception:
        logging.exception("Resend email failed for %s (%s)", pid, stage)


def _order_row(c, pid: UUID):
    return c.execute(
        """SELECT state, amount_paise, currency, generator, issue, details,
                  payment_ref, gateway_order_id, storyboard_hash, preview_key, final_key
           FROM voxora_v2.production_orders WHERE project_id=%s""",
        (pid,),
    ).fetchone()


def _order_dict(row) -> dict:
    if not row:
        return {"state": "none", "test_mode": test_mode()}
    return {
        "state": row[0],
        "amount_paise": row[1],
        "currency": row[2],
        "generator": row[3],
        "issue": row[4],
        "details": row[5],
        "payment_ref": row[6],
        "storyboard_hash": row[8],
        "test_mode": test_mode(),
    }


@router.get("/projects/{pid}/order")
def get_order(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        require_project(c, pid, uid)
        return _order_dict(_order_row(c, pid))


@router.post("/projects/{pid}/finalize")
def finalize_quote(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        proj = require_project(c, pid, uid)
        board_row = c.execute(
            "SELECT storyboard_hash, content FROM voxora_v2.storyboards WHERE project_id=%s",
            (pid,),
        ).fetchone()
        if not proj[2] or not board_row:
            raise HTTPException(409, "Import a product and generate a storyboard first.")
        current = _order_row(c, pid)
        if current and current[0] not in ("quoted", "failed"):
            raise HTTPException(409, "This order has already been submitted.")

        board_hash, board = board_row
        quote = compute_quote(board)
        use_gpu = bool(setting("GPU_URL")) and (not test_mode() or bool_setting("VOXORA_TEST_GPU", False))
        generator = "gpu_worker" if use_gpu else "local_photo_motion"
        c.execute(
            """INSERT INTO voxora_v2.production_orders
               (project_id, storyboard_hash, state, amount_paise, currency, generator, details)
               VALUES (%s, %s, 'quoted', %s, %s, %s, %s)
               ON CONFLICT (project_id) DO UPDATE
               SET storyboard_hash=excluded.storyboard_hash, state='quoted',
                   amount_paise=excluded.amount_paise, generator=excluded.generator,
                   details=excluded.details, issue=NULL, updated_at=now()""",
            (
                pid,
                board_hash,
                quote["amount_paise"],
                quote["currency"],
                generator,
                Jsonb({"seconds": quote["seconds"], "storyboard": board, "test": test_mode()}),
            ),
        )
        return _order_dict(_order_row(c, pid))


@router.post("/projects/{pid}/submit")
def submit_order(pid: UUID, uid: UUID = Depends(current_user)):
    from engines.video_gen.engine import generate_video_package

    with db() as c:
        proj = require_project(c, pid, uid)
        row = _order_row(c, pid)
        if not row or row[0] != "quoted":
            raise HTTPException(409, "Finalize and review your quote first.")
        product_id = proj[2]
        prod = c.execute("SELECT name, description FROM voxora_v2.products WHERE id=%s", (product_id,)).fetchone()
        prof = c.execute("SELECT details FROM voxora_v2.product_profiles WHERE product_id=%s", (product_id,)).fetchone()
        model_row = c.execute("SELECT storage_key FROM voxora_v2.product_models WHERE product_id=%s", (product_id,)).fetchone()
        photo_rows = c.execute(
            "SELECT angle, azimuth_deg, storage_key FROM voxora_v2.product_photos WHERE product_id=%s ORDER BY created_at LIMIT 8",
            (product_id,),
        ).fetchall()
        if not photo_rows:
            raise HTTPException(409, "Upload product photos first.")

        c.execute(
            "UPDATE voxora_v2.production_orders SET state='queued', updated_at=now() WHERE project_id=%s",
            (pid,),
        )
        generator = row[3]
        board = (row[5] or {}).get("storyboard") or {}

    preview_key = f"{uid}/projects/{pid}/preview.mp4"
    final_key = f"{uid}/projects/{pid}/final.mp4"
    package = {
        "project_id": str(pid),
        "generator": generator,
        "product": {
            "name": prod[0] if prod else "",
            "description": prod[1] if prod else "",
            "profile": prof[0] if prof else {},
        },
        "photos": [{"angle": r[0], "azimuth_deg": r[1], "path": str(storage.get_path(r[2]))} for r in photo_rows],
        "model_glb_path": str(storage.get_path(model_row[0])) if model_row else None,
        "storyboard": board,
    }

    def _run(_job_id: UUID, _payload: dict) -> dict:
        with db() as conn:
            conn.execute(
                "UPDATE voxora_v2.production_orders SET state='rendering', updated_at=now() WHERE project_id=%s",
                (pid,),
            )
        try:
            info = generate_video_package(package, storage.get_path(final_key), storage.get_path(preview_key))
            with db() as conn:
                conn.execute(
                    """UPDATE voxora_v2.production_orders
                       SET state='review', preview_key=%s, final_key=%s, details=%s, issue=NULL, updated_at=now()
                       WHERE project_id=%s""",
                    (preview_key, final_key, Jsonb(info), pid),
                )
            _send_email(uid, pid, "review")
            return info
        except Exception as exc:
            with db() as conn:
                conn.execute(
                    "UPDATE voxora_v2.production_orders SET state='failed', issue=%s, updated_at=now() WHERE project_id=%s",
                    (str(exc)[:300], pid),
                )
            raise

    _send_email(uid, pid, "submitted")
    job_id = jobs.enqueue("video_gen", pid, uid, {"generator": generator}, _run)
    return {"state": "queued", "job_id": str(job_id)}


@router.get("/projects/{pid}/preview")
def get_preview(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        require_project(c, pid, uid)
        row = _order_row(c, pid)
    if not row or row[0] not in ("review", "awaiting_payment", "paid") or not row[9]:
        raise HTTPException(404, "Preview not ready.")
    return FileResponse(storage.get_path(row[9]), media_type="video/mp4")


@router.post("/projects/{pid}/accept")
def accept_preview(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        require_project(c, pid, uid)
        row = _order_row(c, pid)
        if not row or row[0] != "review":
            raise HTTPException(409, "Review the watermarked preview first.")
        c.execute(
            "UPDATE voxora_v2.production_orders SET state='awaiting_payment', updated_at=now() WHERE project_id=%s",
            (pid,),
        )
    return {"state": "awaiting_payment"}


@router.post("/projects/{pid}/test-pay")
def test_pay(pid: UUID, uid: UUID = Depends(current_user)):
    if not test_mode():
        raise HTTPException(404)
    with db() as c:
        require_project(c, pid, uid)
        row = _order_row(c, pid)
        if not row or row[0] != "awaiting_payment":
            raise HTTPException(409, "Accept the preview first.")
        c.execute(
            "UPDATE voxora_v2.production_orders SET state='paid', payment_ref='LOCAL_TEST', updated_at=now() WHERE project_id=%s",
            (pid,),
        )
    _send_email(uid, pid, "paid")
    return {"state": "paid", "test_mode": True}


def _rzp_keys() -> tuple[str, str]:
    key, secret = setting("RAZORPAY_KEY_ID"), setting("RAZORPAY_KEY_SECRET")
    if not key or not secret:
        raise HTTPException(503, "Razorpay credentials are not configured.")
    return key, secret


@router.post("/projects/{pid}/checkout")
def checkout(pid: UUID, uid: UUID = Depends(current_user)):
    if test_mode():
        raise HTTPException(409, "Test mode uses simulated payment.")
    key, secret = _rzp_keys()
    with db() as c:
        require_project(c, pid, uid)
        row = _order_row(c, pid)
        if not row or row[0] != "awaiting_payment":
            raise HTTPException(409, "Accept the preview first.")
        if row[7]:
            return {"key": key, "order_id": row[7], "amount": row[1], "currency": row[2]}
        with httpx.Client(timeout=20, auth=(key, secret)) as client:
            r = client.post(
                "https://api.razorpay.com/v1/orders",
                json={"amount": row[1], "currency": row[2], "receipt": str(pid), "notes": {"voxora_project": str(pid)}},
            )
            r.raise_for_status()
            gw = r.json()
        c.execute("UPDATE voxora_v2.production_orders SET gateway_order_id=%s, updated_at=now() WHERE project_id=%s", (gw["id"], pid))
        return {"key": key, "order_id": gw["id"], "amount": row[1], "currency": row[2]}


class PaymentProof(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


@router.post("/projects/{pid}/verify-payment")
def verify_payment(pid: UUID, proof: PaymentProof, uid: UUID = Depends(current_user)):
    if test_mode():
        raise HTTPException(409, "Test mode uses simulated payment.")
    key, secret = _rzp_keys()
    with db() as c:
        require_project(c, pid, uid)
        row = _order_row(c, pid)
        if not row or row[0] != "awaiting_payment" or row[7] != proof.razorpay_order_id:
            raise HTTPException(409, "Payment order mismatch.")
        expected = hmac.new(secret.encode(), f"{row[7]}|{proof.razorpay_payment_id}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, proof.razorpay_signature):
            raise HTTPException(400, "Invalid payment signature.")
        with httpx.Client(timeout=20, auth=(key, secret)) as client:
            r = client.get(f"https://api.razorpay.com/v1/payments/{proof.razorpay_payment_id}")
            r.raise_for_status()
            payment = r.json()
        if payment.get("status") != "captured" or payment.get("order_id") != row[7] or payment.get("amount") != row[1] or payment.get("currency") != row[2]:
            raise HTTPException(409, "Payment is not captured for this order and amount.")
        c.execute(
            "UPDATE voxora_v2.production_orders SET state='paid', payment_ref=%s, updated_at=now() WHERE project_id=%s AND state='awaiting_payment'",
            (proof.razorpay_payment_id, pid),
        )
    _send_email(uid, pid, "paid")
    return {"state": "paid"}


@router.post("/payments/razorpay-webhook")
async def razorpay_webhook(request: Request):
    secret = setting("RAZORPAY_WEBHOOK_SECRET")
    if not secret:
        raise HTTPException(503, "Webhook secret is not configured.")
    body = await request.body()
    sig = request.headers.get("x-razorpay-signature", "")
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise HTTPException(400, "Invalid webhook signature.")
    event = json.loads(body)
    if event.get("event") != "payment.captured":
        return {"ok": True}
    payment = event.get("payload", {}).get("payment", {}).get("entity", {})
    uid = None
    pid = None
    with db() as c:
        row = c.execute(
            "SELECT project_id, amount_paise, currency, state FROM voxora_v2.production_orders WHERE gateway_order_id=%s",
            (payment.get("order_id"),),
        ).fetchone()
        if row and row[3] == "awaiting_payment" and payment.get("status") == "captured" and payment.get("amount") == row[1] and payment.get("currency") == row[2]:
            pid = row[0]
            c.execute(
                "UPDATE voxora_v2.production_orders SET state='paid', payment_ref=%s, updated_at=now() WHERE project_id=%s AND state='awaiting_payment'",
                (payment["id"], pid),
            )
            uid = c.execute("SELECT user_id FROM voxora_v2.projects WHERE id=%s", (pid,)).fetchone()[0]
    if uid and pid:
        _send_email(uid, pid, "paid")
    return {"ok": True}


@router.get("/projects/{pid}/final")
def get_final(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        require_project(c, pid, uid)
        row = _order_row(c, pid)
    if not row or row[0] != "paid" or not row[10]:
        raise HTTPException(403, "Complete payment to unlock the final video.")
    return FileResponse(storage.get_path(row[10]), media_type="video/mp4", filename="voxora-final.mp4")
