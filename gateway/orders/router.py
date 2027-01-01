"""Finalization, quote-lock, video generation dispatch, Razorpay payments, and notifications."""
from __future__ import annotations

import hashlib
import hmac
import json
from uuid import UUID, uuid4
import shutil

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, StrictBool
from typing import Literal
from datetime import datetime, timezone

from gateway.auth.router import current_user
from gateway.core import storage
from gateway.core.config import setting, test_mode
from gateway.core.db import db
from gateway.core.mailer import build_branded_email, send_email
from gateway.projects.router import require_project
from gateway.studio.router import compute_quote

router = APIRouter(prefix="/api", tags=["orders"])


def operator_ids() -> set[UUID]:
    ids = set()
    for item in setting("VOXORA_ADMIN_IDS").split(","):
        try:
            ids.add(UUID(item.strip()))
        except ValueError:
            continue
    return ids


def _send_email(uid: UUID, pid: UUID, stage: str) -> bool:
    origin = setting("VOXORA_PUBLIC_URL").rstrip("/") or "https://voxora-studio-mu.vercel.app"
    with db() as c:
        row = c.execute(
            "SELECT u.email, u.full_name, p.name FROM voxora_v2.users u JOIN voxora_v2.projects p ON p.user_id=u.id WHERE u.id=%s AND p.id=%s",
            (uid, pid),
        ).fetchone()
    if not row:
        return False
    email, full_name, name = row
    display_name = full_name or email.split("@")[0]
    subjects = {
        "submitted": (
            "Voxora order confirmed",
            "Order confirmed",
            [
                f"Your video production request for '{name}' has been received.",
                "Our team is reviewing your storyboard and product photos. We will notify you as soon as your preview is ready.",
            ],
        ),
        "review": (
            "Your Voxora preview is ready",
            "Preview ready for review",
            [
                f"The watermarked preview for '{name}' is now ready in your Voxora Studio.",
                "Watch the preview and approve it to unlock your clean final HD download.",
            ],
        ),
        "paid": (
            "Your Voxora clean video is ready",
            "Payment verified — Clean video unlocked",
            [
                f"Thank you! Payment has been verified for '{name}'.",
                "Your clean, unwatermarked 1080p commercial video is ready to download in Voxora Studio.",
            ],
        ),
    }
    subject, title, paragraphs = subjects.get(
        stage,
        ("Voxora update", "Project update", [f"There is a new update for your project '{name}'."]),
    )
    text, html = build_branded_email(
        title,
        display_name,
        paragraphs,
        cta_label="Open Voxora Studio",
        cta_url=f"{origin}/",
    )
    return send_email(email, subject, text, idempotency_key=f"voxora-{stage}-{pid}", html=html)


def model_digest(key):
    if not key:
        return None
    try:
        with storage.get_path(key).open("rb") as f:
            h=hashlib.sha256()
            for block in iter(lambda:f.read(1024*1024), b""):
                h.update(block)
            return h.hexdigest()
    except OSError as exc:
        raise HTTPException(409,"The product model is missing. Restore it and refresh the quote.") from exc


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
        "issue": row[4] if row[0] == "failed" else None,
        "details": {k:(row[5] or {}).get(k) for k in ("seconds","quality","quote_id","confirmed_at")},
        "payment_ref": row[6],
        "storyboard_hash": row[8],
        "test_mode": test_mode(),
    }


@router.get("/projects/{pid}/order")
def get_order(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        require_project(c, pid, uid)
        return _order_dict(_order_row(c, pid))


class QualitySelection(BaseModel):
    quality: Literal["standard","high","cinema"]
    storyboard_hash: str


class GenerationConsent(BaseModel):
    quote_id: UUID
    confirmed: StrictBool


@router.post("/projects/{pid}/finalize")
def finalize_quote(pid: UUID, body: QualitySelection, uid: UUID = Depends(current_user)):
    with db() as c:
        proj = require_project(c, pid, uid)
        c.execute("SELECT id FROM voxora_v2.projects WHERE id=%s FOR UPDATE", (pid,))
        board_row = c.execute(
            """SELECT s.storyboard_hash, s.content, COALESCE(b.updated_at>s.updated_at,false)
               FROM voxora_v2.storyboards s LEFT JOIN voxora_v2.briefs b ON b.project_id=s.project_id
               WHERE s.project_id=%s""",
            (pid,),
        ).fetchone()
        if not proj[2] or not proj[3] or not board_row:
            raise HTTPException(409, "Import a product and generate a storyboard first.")
        current = _order_row(c, pid)
        if current and current[0] not in ("quoted", "failed"):
            raise HTTPException(409, "This order has already been submitted.")

        board_hash, board, stale = board_row
        if stale:
            raise HTTPException(409, "The direction has changed. Regenerate the storyboard before locking the quote.")
        if board_hash != body.storyboard_hash:
            raise HTTPException(409,"Storyboard changed. Reload before pricing.")
        quote = compute_quote(board,quality=body.quality)
        model_row=c.execute("SELECT storage_key FROM voxora_v2.product_models WHERE product_id=%s",(proj[2],)).fetchone()
        digest=model_digest(model_row[0] if model_row else None)
        generator = "operator"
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
                Jsonb({"model_digest":digest,"quality":body.quality,"quote_id":str(uuid4()),"product_id": str(proj[2]), "seconds": quote["seconds"], "storyboard": board, "test": test_mode()}),
            ),
        )
        return _order_dict(_order_row(c, pid))


@router.post("/projects/{pid}/submit")
def submit_order(pid: UUID, body: GenerationConsent, uid: UUID = Depends(current_user)):
    if not operator_ids():
        raise HTTPException(503, "Studio submissions are unavailable until an operator is assigned.")
    with db() as c:
        c.execute("SELECT id FROM voxora_v2.projects WHERE id=%s AND user_id=%s FOR UPDATE", (pid,uid))
        proj = require_project(c, pid, uid)
        row = _order_row(c, pid)
        if not row or row[0] != "quoted":
            raise HTTPException(409, "Finalize and review your quote first.")
        details = row[5]
        if not body.confirmed:
            raise HTTPException(422,"Confirm video generation before submitting.")
        if details.get("quote_id") != str(body.quote_id) or details.get("test")!=test_mode():
            raise HTTPException(409,"Your quote changed. Reload and confirm the current price.")
        details.update(confirmed_at=datetime.now(timezone.utc).isoformat(),confirmed_by=str(uid))
        product = proj[2]
        current = c.execute("SELECT storyboard_hash FROM voxora_v2.storyboards WHERE project_id=%s", (pid,)).fetchone()
        if not current or current[0] != row[8] or details.get("product_id",str(product)) != str(product):
            raise HTTPException(409, "The project changed. Refresh the quote.")
        prod = c.execute("""SELECT p.name,p.description,f.details,m.storage_key FROM voxora_v2.products p
            LEFT JOIN voxora_v2.product_profiles f ON f.product_id=p.id
            LEFT JOIN voxora_v2.product_models m ON m.product_id=p.id WHERE p.id=%s AND p.user_id=%s""",(product,uid)).fetchone()
        photos = c.execute("""SELECT filename, angle, storage_key FROM voxora_v2.product_photos
            WHERE product_id=%s ORDER BY created_at,id""",(product,)).fetchall()
        if not prod or not photos:
            raise HTTPException(409, "Upload product photographs first.")
        folder = f"{uid}/projects/{pid}/submission-{uuid4()}"
        originals = set()
        try:
            for i, (_,_,key) in enumerate(photos):
                shutil.copyfile(storage.get_path(key),storage.get_path(f"{folder}/photo-{i}"))
                if storage.exists(key+".original"):
                    shutil.copyfile(storage.get_path(key+".original"),storage.get_path(f"{folder}/original-{i}"))
                    originals.add(i)
            if prod[3]:
                shutil.copyfile(storage.get_path(prod[3]),storage.get_path(f"{folder}/model.glb"))
        except OSError as exc:
            shutil.rmtree(storage.get_path(folder),ignore_errors=True)
            raise HTTPException(409,"Could not preserve the product files. Check storage and retry.") from exc
        snapshot_digest=model_digest(f"{folder}/model.glb" if prod[3] else None)
        if snapshot_digest!=details.get("model_digest"):
            shutil.rmtree(storage.get_path(folder),ignore_errors=True)
            raise HTTPException(409,"The 3D model changed. Lock and confirm a fresh quote.")
        details.update(folder=folder,product=dict(name=prod[0],description=prod[1],profile=prod[2] or {}),
                       photos=[dict(filename=f,angle=a,original=i in originals) for i,(f,a,_) in enumerate(photos)],model=bool(prod[3]))
        c.execute("""UPDATE voxora_v2.production_orders SET state='submitted',generator='operator',details=%s,
            updated_at=now() WHERE project_id=%s""", (Jsonb(details),pid))
    _send_email(uid,pid,"submitted")
    return {"state":"submitted"}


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


@router.get("/projects/{pid}/upi-info")
def order_upi_info(pid: UUID, uid: UUID = Depends(current_user)):
    from gateway.products.router import build_upi_uri

    with db() as c:
        require_project(c, pid, uid)
        row = _order_row(c, pid)
        if not row or row[0] not in ("awaiting_payment", "payment_verifying"):
            raise HTTPException(409, "Accept the preview first.")
    upi_id, upi_name, uri = build_upi_uri(row[1], f"Voxora Order {str(pid)[:8]}")
    return {
        "upi_id": upi_id,
        "upi_name": upi_name,
        "upi_uri": uri,
        "amount_paise": row[1],
        "amount_inr": round(row[1] / 100, 2),
        "state": row[0],
        "pending_utr": row[8] if row[0] == "payment_verifying" else None,
    }


class OrderUpiIn(BaseModel):
    utr: str = Field(min_length=6, max_length=40)


@router.post("/projects/{pid}/upi-submit")
def submit_order_upi(pid: UUID, body: OrderUpiIn, uid: UUID = Depends(current_user)):
    import re

    utr = body.utr.strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{6,40}", utr):
        raise HTTPException(400, "Enter a valid UPI UTR / Transaction ID (letters & numbers only).")
    with db() as c:
        require_project(c, pid, uid)
        row = _order_row(c, pid)
        if not row or row[0] != "awaiting_payment":
            raise HTTPException(409, "Order is not awaiting payment.")
        if c.execute(
            "SELECT 1 FROM voxora_v2.production_orders WHERE payment_ref=%s AND state IN ('payment_verifying','paid')",
            (utr,),
        ).fetchone():
            raise HTTPException(409, "This UTR has already been submitted.")
        c.execute(
            "UPDATE voxora_v2.production_orders SET state='payment_verifying', payment_ref=%s, updated_at=now() WHERE project_id=%s",
            (utr, pid),
        )
    return {"state": "payment_verifying", "pending_utr": utr}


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
