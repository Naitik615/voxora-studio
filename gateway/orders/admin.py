"""Operator-only production queue. Drafts are never exposed by customer routes."""

import logging
import json
import subprocess
from datetime import datetime, timezone
from pydantic import BaseModel, StrictInt, StrictBool
import shutil
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from psycopg.types.json import Jsonb

from engines.video_gen import production
from engines.video_gen.hardware import Hardware
from engines.video_gen.engine import _burn_watermark
from gateway.auth.router import current_user, session_user
from gateway.core import storage
from gateway.core.config import setting
from gateway.core.db import db
from gateway.core.mailer import build_branded_email, send_email
from gateway.orders.router import _send_email

router = APIRouter(prefix="/api/production", tags=["production"])


@router.get("/access")
def access(uid: UUID = Depends(session_user)):
    from gateway.orders.router import operator_ids
    ids = operator_ids()
    return {"admin": uid in ids, "accepting": bool(ids)}


def operator(uid: UUID = Depends(session_user)):
    if not access(uid)["admin"]:
        raise HTTPException(403, "Operator access required.")
    return uid


@router.get("/users")
def list_users(_uid: UUID = Depends(operator)):
    with db() as c:
        rows = c.execute(
            """SELECT id, email, full_name, email_verified, approved, tier, created_at
               FROM voxora_v2.users ORDER BY approved ASC, created_at DESC LIMIT 200"""
        ).fetchall()
    return [
        {
            "id": str(r[0]),
            "email": r[1],
            "full_name": r[2] or "",
            "email_verified": bool(r[3]),
            "approved": bool(r[4]),
            "tier": r[5],
            "created_at": r[6].isoformat(),
        }
        for r in rows
    ]


@router.post("/users/{target_uid}/approve")
def approve_user(target_uid: UUID, _uid: UUID = Depends(operator)):
    with db() as c:
        row = c.execute(
            "UPDATE voxora_v2.users SET approved=true WHERE id=%s RETURNING email, full_name",
            (target_uid,),
        ).fetchone()
    if not row:
        raise HTTPException(404, "User not found.")
    email, full_name = row
    origin = setting("VOXORA_PUBLIC_URL", "https://voxora-studio-mu.vercel.app").rstrip("/")
    text, html = build_branded_email(
        "Your Voxora account is approved",
        full_name or email.split("@")[0],
        [
            "Great news! Your Voxora Studio account has been approved by our admin team.",
            "You can now sign in, add your products, and create studio-grade ad videos.",
        ],
        cta_label="Open Voxora Studio",
        cta_url=f"{origin}/",
    )
    emailed = send_email(email, "Welcome to Voxora — Account Approved", text, html=html)
    return {"approved": True, "emailed": emailed}


@router.post("/users/{target_uid}/revoke")
def revoke_user(target_uid: UUID, uid: UUID = Depends(operator)):
    if target_uid == uid:
        raise HTTPException(400, "Cannot revoke your own admin access.")
    with db() as c:
        row = c.execute("UPDATE voxora_v2.users SET approved=false WHERE id=%s RETURNING id", (target_uid,)).fetchone()
        if not row:
            raise HTTPException(404, "User not found.")
        c.execute("DELETE FROM voxora_v2.sessions WHERE user_id=%s", (target_uid,))
    return {"approved": False}


@router.get("/payments")
def list_upi_payments(_uid: UUID = Depends(operator)):
    with db() as c:
        slot_rows = c.execute(
            """SELECT s.id, u.email, u.full_name, s.amount_paise, s.state, s.payment_ref, s.updated_at
               FROM voxora_v2.product_slot_orders s
               JOIN voxora_v2.users u ON u.id=s.user_id
               WHERE s.state IN ('pending_verification', 'paid', 'rejected')
                 AND s.payment_ref IS NOT NULL AND s.payment_ref <> 'LOCAL_TEST'
               ORDER BY (s.state = 'pending_verification') DESC, s.updated_at DESC
               LIMIT 100"""
        ).fetchall()
        order_rows = c.execute(
            """SELECT o.project_id, p.name, u.email, u.full_name, o.amount_paise, o.state, o.payment_ref, o.updated_at
               FROM voxora_v2.production_orders o
               JOIN voxora_v2.projects p ON p.id=o.project_id
               JOIN voxora_v2.users u ON u.id=p.user_id
               WHERE o.state IN ('payment_verifying', 'paid')
                 AND o.payment_ref IS NOT NULL AND o.payment_ref <> 'LOCAL_TEST'
               ORDER BY (o.state = 'payment_verifying') DESC, o.updated_at DESC
               LIMIT 100"""
        ).fetchall()
    items = [
        {
            "kind": "slot",
            "id": str(r[0]),
            "title": "Extra Product Slot",
            "user_email": r[1],
            "user_name": r[2] or "",
            "amount_inr": round(r[3] / 100, 2),
            "pending": r[4] == "pending_verification",
            "status": r[4],
            "utr": r[5] or "",
            "updated_at": r[6].isoformat(),
        }
        for r in slot_rows
    ] + [
        {
            "kind": "order",
            "id": str(r[0]),
            "title": f"Video Order · {r[1]}",
            "user_email": r[2],
            "user_name": r[3] or "",
            "amount_inr": round(r[4] / 100, 2),
            "pending": r[5] == "payment_verifying",
            "status": r[5],
            "utr": r[6] or "",
            "updated_at": r[7].isoformat(),
        }
        for r in order_rows
    ]
    items.sort(key=lambda x: (not x["pending"], x["updated_at"]), reverse=False)
    return items


@router.post("/payments/slot/{soid}/approve")
def approve_slot_upi(soid: UUID, _uid: UUID = Depends(operator)):
    with db() as c:
        row = c.execute(
            """UPDATE voxora_v2.product_slot_orders
               SET state='paid', updated_at=now()
               WHERE id=%s AND state='pending_verification'
               RETURNING user_id""",
            (soid,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Pending slot payment not found.")
        owner_uid = row[0]
        c.execute("UPDATE voxora_v2.users SET product_slots = product_slots + 1 WHERE id=%s", (owner_uid,))
        u = c.execute("SELECT email, full_name FROM voxora_v2.users WHERE id=%s", (owner_uid,)).fetchone()
    if u:
        origin = setting("VOXORA_PUBLIC_URL", "https://voxora-studio-mu.vercel.app").rstrip("/")
        text, html = build_branded_email(
            "Product slot unlocked!",
            u[1] or u[0].split("@")[0],
            [
                "Your ₹50 UPI payment has been verified.",
                "1 extra product slot has been added to your Voxora Studio account.",
            ],
            cta_label="Add Your Product",
            cta_url=f"{origin}/",
        )
        send_email(u[0], "Product Slot Unlocked — Voxora", text, html=html)
    return {"approved": True}


@router.post("/payments/slot/{soid}/reject")
def reject_slot_upi(soid: UUID, _uid: UUID = Depends(operator)):
    with db() as c:
        row = c.execute(
            """UPDATE voxora_v2.product_slot_orders
               SET state='rejected', updated_at=now()
               WHERE id=%s AND state='pending_verification'
               RETURNING id""",
            (soid,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Pending slot payment not found.")
    return {"rejected": True}


@router.post("/payments/order/{pid}/approve")
def approve_order_upi(pid: UUID, _uid: UUID = Depends(operator)):
    with db() as c:
        row = c.execute(
            """UPDATE voxora_v2.production_orders
               SET state='paid', updated_at=now()
               WHERE project_id=%s AND state='payment_verifying'
               RETURNING project_id""",
            (pid,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Pending order payment not found.")
        owner_uid = c.execute("SELECT user_id FROM voxora_v2.projects WHERE id=%s", (pid,)).fetchone()[0]
    _send_email(owner_uid, pid, "paid")
    return {"approved": True}


@router.post("/payments/order/{pid}/reject")
def reject_order_upi(pid: UUID, _uid: UUID = Depends(operator)):
    with db() as c:
        row = c.execute(
            """UPDATE voxora_v2.production_orders
               SET state='awaiting_payment', payment_ref=NULL, updated_at=now()
               WHERE project_id=%s AND state='payment_verifying'
               RETURNING project_id""",
            (pid,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Pending order payment not found.")
    return {"rejected": True}


@router.get("/models")
def list_model_requests(_uid: UUID = Depends(operator)):
    with db() as c:
        rows = c.execute(
            """SELECT p.id, p.name, p.description, p.status, p.confirmed, p.created_at,
                      u.email, u.full_name,
                      EXISTS(SELECT 1 FROM voxora_v2.product_models m WHERE m.product_id=p.id)
               FROM voxora_v2.products p
               JOIN voxora_v2.users u ON u.id=p.user_id
               WHERE p.status IN ('model_requested', 'model_ready', 'confirmed')
               ORDER BY (p.status = 'model_requested') DESC, p.created_at DESC
               LIMIT 200"""
        ).fetchall()
        out = []
        for r in rows:
            photos = c.execute(
                """SELECT id, filename, angle
                   FROM voxora_v2.product_photos
                   WHERE product_id=%s ORDER BY created_at""",
                (r[0],),
            ).fetchall()
            out.append(
                {
                    "id": str(r[0]),
                    "name": r[1],
                    "description": r[2],
                    "status": r[3],
                    "confirmed": bool(r[4]),
                    "created_at": r[5].isoformat(),
                    "user_email": r[6],
                    "user_name": r[7] or "",
                    "has_model": bool(r[8]),
                    "photos": [
                        {"id": str(ph[0]), "filename": ph[1], "angle": ph[2]}
                        for ph in photos
                    ],
                }
            )
    return out


@router.get("/models/{pid}/photos/{photo_id}")
def download_model_photo(pid: UUID, photo_id: UUID, _uid: UUID = Depends(operator)):
    with db() as c:
        row = c.execute(
            "SELECT storage_key, filename FROM voxora_v2.product_photos WHERE id=%s AND product_id=%s",
            (photo_id, pid),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Photo not found.")
    path = storage.get_path(row[0])
    if not path.is_file():
        raise HTTPException(404, "Photo file not found.")
    return FileResponse(path, filename=row[1])


@router.get("/models/{pid}/model")
def download_admin_model(pid: UUID, _uid: UUID = Depends(operator)):
    with db() as c:
        row = c.execute(
            "SELECT storage_key FROM voxora_v2.product_models WHERE product_id=%s",
            (pid,),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Model not found.")
    path = storage.get_path(row[0])
    if not path.is_file():
        raise HTTPException(404, "Model file not found.")
    return FileResponse(path, media_type="model/gltf-binary", headers={"Cache-Control": "no-store"})


@router.post("/models/{pid}/upload")
async def upload_crafted_model(pid: UUID, file: UploadFile, _uid: UUID = Depends(operator)):
    fname = (file.filename or "").lower()
    if not fname.endswith(".glb"):
        raise HTTPException(400, "Upload a .glb 3D model file.")
    raw = await file.read(50 * 1024 * 1024 + 1)
    if not raw or len(raw) > 50 * 1024 * 1024:
        raise HTTPException(400, "Model file must be between 1 byte and 50 MB.")
    with db() as c:
        row = c.execute(
            """SELECT p.user_id, p.name, u.email, u.full_name
               FROM voxora_v2.products p
               JOIN voxora_v2.users u ON u.id=p.user_id
               WHERE p.id=%s""",
            (pid,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Product not found.")
        owner_uid, prod_name, email, full_name = row
        model_key = f"{owner_uid}/products/{pid}/models/studio-{uuid4()}.glb"
        out_path = storage.get_path(model_key)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(raw)
        c.execute(
            """INSERT INTO voxora_v2.product_models (product_id, quality, storage_key, details)
               VALUES (%s, 'studio', %s, %s)
               ON CONFLICT (product_id) DO UPDATE
               SET quality='studio', storage_key=excluded.storage_key,
                   details=excluded.details, created_at=now()""",
            (pid, model_key, Jsonb({"method": "studio_crafted"})),
        )
        c.execute(
            "UPDATE voxora_v2.products SET status='model_ready', confirmed=false WHERE id=%s",
            (pid,),
        )
    origin = setting("VOXORA_PUBLIC_URL", "https://voxora-studio-mu.vercel.app").rstrip("/")
    text, html = build_branded_email(
        "Your 3D model is ready!",
        full_name or email.split("@")[0],
        [
            f"Your 3D model for {prod_name} is ready! Check it out in Voxora Studio.",
            "Sign in to rotate and inspect your 3D model, then click Confirm & Save to use it in your ad videos.",
        ],
        cta_label="Check Your 3D Model",
        cta_url=f"{origin}/",
    )
    emailed = send_email(email, f"Your 3D model for {prod_name} is ready — Voxora", text, html=html)
    return {"status": "model_ready", "emailed": emailed}


def request_row(c, pid):
    row = c.execute(
        """SELECT o.state,o.details,p.user_id,o.preview_key,o.final_key,o.issue
        FROM voxora_v2.production_orders o JOIN voxora_v2.projects p ON p.id=o.project_id
        WHERE o.project_id=%s AND o.generator='operator' AND o.state<>'quoted' FOR UPDATE OF o""",
        (pid,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Production request not found.")
    return row


@router.get("")
def queue(uid: UUID = Depends(operator)):
    with db() as c:
        rows = c.execute("""SELECT o.project_id,p.name,u.email,o.state,o.updated_at,o.amount_paise,
            o.details->'product'->>'name',o.details->>'seconds',o.issue,o.details->>'quality'
            FROM voxora_v2.production_orders o JOIN voxora_v2.projects p ON p.id=o.project_id
            JOIN voxora_v2.users u ON u.id=p.user_id
            WHERE o.generator='operator' AND o.state<>'quoted' ORDER BY o.updated_at DESC""").fetchall()
    return [
        dict(
            id=r[0],
            name=r[1],
            email=r[2],
            state=r[3],
            updated=r[4],
            amount=r[5],
            product=r[6],
            seconds=r[7],
            issue=r[8],quality=r[9],
        )
        for r in rows
    ]


@router.get("/{pid}")
def inspect_request(pid: UUID, uid: UUID = Depends(operator)):
    with db() as c:
        state, details, *_ = request_row(c, pid)
    return {k: v for k, v in details.items() if k != "folder"} | {"state": state}


@router.get("/{pid}/files/{name}")
def asset(pid: UUID, name: str, uid: UUID = Depends(operator)):
    with db() as c:
        state, d, _, preview, clean, _ = request_row(c, pid)
    files = {f"photo-{i}": ("image/png", None) for i in range(len(d["photos"]))}
    for i, photo in enumerate(d["photos"]):
        if photo.get("original"):
            files[f"original-{i}"] = (
                "application/octet-stream",
                f"photo-{i + 1}-"
                + photo["filename"].replace("/", "_").replace(chr(92), "_")[:100],
            )
    if d["model"]:
        files["model.glb"] = ("model/gltf-binary", "model.glb")
    if d.get("plan"):
        for target in ("colab", "jupyter"):
            files[target + ".ipynb"] = (
                "application/octet-stream",
                f"voxora-{pid}-{target}.ipynb",
            )
    headers = {
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if name in ("preview", "master") and preview and clean:
        return FileResponse(
            storage.get_path(preview if name == "preview" else clean),
            media_type="video/mp4",
            headers=headers,
        )
    if name not in files:
        raise HTTPException(404, "File not found.")
    mime, filename = files[name]
    if name.endswith(".ipynb") and d.get("edition"):
        name = d["edition"] + "/" + name
    return FileResponse(
        storage.get_path(d["folder"] + "/" + name),
        media_type=mime,
        filename=filename,
        headers=headers,
    )


def prepare(pid, d):
    try:
        data, model, files, review = production.reviewed_notebooks(d)
        plan = data["plan"]
        edition = data["run"]
        for target in ("colab", "jupyter"):
            storage.put_bytes(
                d["folder"] + "/" + edition + "/" + target + ".ipynb",
                files[target],
            )
        with db() as c:
            c.execute(
                """UPDATE voxora_v2.production_orders SET state='production',details=%s,updated_at=now()
                         WHERE project_id=%s AND state='preparing'""",
                (Jsonb(dict(d, plan=plan, planner=model, edition=edition, review=review)), pid),
            )
    except Exception as exc:
        logging.exception("Production preparation failed for %s", pid)
        detail = getattr(exc, "detail", None) or str(exc) or exc.__class__.__name__
        issue = f"Preparation failed ({str(detail)[:220]}). Check Velona configuration, shot plan and product files, then retry."
        with db() as c:
            c.execute(
                """UPDATE voxora_v2.production_orders SET state=%s,
                issue=%s,
                updated_at=now() WHERE project_id=%s AND state='preparing'""",
                ("production" if d.get("plan") else "submitted", issue, pid),
            )


@router.post("/hardware")
def recommend(hardware: Hardware, uid: UUID = Depends(operator)):
    return hardware.profile()


def order_profile(hardware,details):
    try:
        return hardware.profile(details.get("quality"))
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


@router.post("/{pid}/hardware")
def order_hardware(pid: UUID,hardware: Hardware,uid: UUID=Depends(operator)):
    with db() as c:
        _,details,*_=request_row(c,pid)
    return order_profile(hardware,details)


@router.post("/{pid}/approve")
def approve(pid: UUID, tasks: BackgroundTasks, hardware: Hardware, uid: UUID = Depends(operator), rebuild: bool = False):
    with db() as c:
        state, d, *_ = request_row(c, pid)
        if state != ("production" if rebuild else "submitted"):
            raise HTTPException(409, "Already approved.")
        profile=order_profile(hardware,d)
        d["approved_by"] = str(uid)
        c.execute(
            """UPDATE voxora_v2.production_orders SET state='preparing',issue=NULL,
                     details=%s,updated_at=now() WHERE project_id=%s""",
            (Jsonb(d), pid),
        )
    # Publish hardware only with a successfully reviewed edition.
    tasks.add_task(prepare, pid, dict(d, hardware=profile))
    return {"state": "preparing"}


@router.post("/{pid}/upload")
def upload(pid: UUID, file: UploadFile, uid: UUID = Depends(operator)):
    with db() as c:
        state, d, owner, previous, *_ = request_row(c, pid)
        urow = c.execute("SELECT email FROM voxora_v2.users WHERE id=%s", (owner,)).fetchone()
        owner_email = urow[0] if urow else ""
    if state not in ("production", "staged"):
        raise HTTPException(409, "Approve this request before uploading.")
    if not file.size or file.size > 512 * 1024**2:
        raise HTTPException(413, "Choose a nonempty MP4 up to 512 MB.")
    path = d["folder"] + "/draft-" + str(uuid4())
    final, preview = path + "/final.mp4", path + "/preview.mp4"
    src = storage.get_path(final)
    try:
        with src.open("wb") as f:
            shutil.copyfileobj(file.file, f)
        with src.open("rb") as f:
            if f.read(12)[4:8] != b"ftyp":
                raise HTTPException(422, "Upload an MP4 video.")
        seconds = sum(scene["seconds"] for scene in d["storyboard"]["scenes"])
        info = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=nb_frames,avg_frame_rate,duration",
            "-of", "json", str(src)
        ], timeout=60))["streams"][0]
        if (info.get("avg_frame_rate") != "30/1" or
                info.get("nb_frames") != str(30 * seconds) or
                abs(float(info["duration"]) - seconds) > 0.001):
            raise HTTPException(422, f"Expected the approved {seconds}s at 30 fps.")
        _burn_watermark(src, storage.get_path(preview), user_id=str(owner), email=owner_email)
        with db() as c:
            current = request_row(c, pid)
            if current[0] != state or current[3] != previous:
                raise HTTPException(409, "The draft changed. Refresh and retry.")
            c.execute(
                """UPDATE voxora_v2.production_orders SET state='staged',details=%s,preview_key=%s,
                       final_key=%s,updated_at=now() WHERE project_id=%s""",
                (Jsonb(dict(d, draft=src.parent.name)), preview, final, pid),
            )
    except Exception as exc:
        shutil.rmtree(src.parent, ignore_errors=True)
        if isinstance(exc, HTTPException):
            raise
        if isinstance(exc, FileNotFoundError):
            raise HTTPException(503, "FFmpeg is required on the gateway.") from exc
        raise HTTPException(
            422, "Unable to prepare a video preview. Check the MP4 and server logs."
        ) from exc
    return {"state": "staged"}


class VisualReview(BaseModel):
    product: StrictBool
    scenes: list[StrictInt]


@router.post("/{pid}/send")
def publish(pid: UUID, draft: str, uid: UUID = Depends(operator), body: VisualReview | None = None):
    with db() as c:
        state, d, owner, preview, clean, _ = request_row(c, pid)
        if (
            state != "staged"
            or draft != d.get("draft")
            or not all(storage.exists(k) for k in (preview, clean))
        ):
            raise HTTPException(409, "Upload and check a draft before sending.")
        required = list(range(1, len(d["storyboard"]["scenes"]) + 1))
        if not body or not body.product or not required or body.scenes != required:
            raise HTTPException(422, "Verify the product and each approved scene for this draft.")
        d["visual_review"] = dict(draft=draft, operator=str(uid), product=True,
                                  scenes=required, at=datetime.now(timezone.utc).isoformat())
        c.execute(
            """UPDATE voxora_v2.production_orders SET state='review',details=%s,updated_at=now()
                     WHERE project_id=%s""",
            (Jsonb(dict(d, sent_by=str(uid))), pid),
        )
    sent = _send_email(owner, pid, "review")
    if not sent:
        with db() as c:
            c.execute(
                """UPDATE voxora_v2.production_orders SET issue='Preview published. Email delivery failed.'
                         WHERE project_id=%s""",
                (pid,),
            )
    return {"state": "review", "emailed": sent}
