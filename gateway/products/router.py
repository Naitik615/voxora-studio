"""Product CRUD, photo uploads, Level 2 capture sessions, 3D model build/edit, and confirmation."""
from __future__ import annotations

import io
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, Field, field_validator

from gateway.auth.router import current_user
from gateway.core import jobs, storage
from gateway.core.db import db

router = APIRouter(prefix="/api", tags=["products"])

VALID_ANGLES = ("front", "back", "left", "right", "top", "other")


class ProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)


class PhotoAngle(BaseModel):
    angle: str

    @field_validator("angle")
    @classmethod
    def valid_angle(cls, v: str) -> str:
        if v not in VALID_ANGLES and not v.startswith("orbit_"):
            raise ValueError("Invalid photo angle.")
        return v


class ModelEditIn(BaseModel):
    instruction: str = Field(min_length=2, max_length=500)


def _require_product(c, pid: UUID, uid: UUID) -> tuple:
    row = c.execute(
        "SELECT id, name, description, status, confirmed FROM voxora_v2.products WHERE id=%s AND user_id=%s",
        (pid, uid),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Product not found.")
    return row


@router.get("/products")
def list_products(uid: UUID = Depends(current_user)):
    with db() as c:
        rows = c.execute(
            """SELECT p.id, p.name, p.description, p.status, p.confirmed, count(f.id)
               FROM voxora_v2.products p
               LEFT JOIN voxora_v2.product_photos f ON f.product_id=p.id
               WHERE p.user_id=%s
               GROUP BY p.id
               ORDER BY p.created_at DESC""",
            (uid,),
        ).fetchall()
    return [
        {
            "id": str(r[0]),
            "name": r[1],
            "description": r[2],
            "status": r[3],
            "confirmed": r[4],
            "photo_count": r[5],
        }
        for r in rows
    ]


@router.post("/products")
def create_product(body: ProductIn, uid: UUID = Depends(current_user)):
    pid = uuid4()
    with db() as c:
        c.execute(
            "INSERT INTO voxora_v2.products (id, user_id, name, description) VALUES (%s, %s, %s, %s)",
            (pid, uid, body.name.strip(), body.description.strip()),
        )
    return {"id": str(pid), "status": "photos_needed", "confirmed": False}


@router.put("/products/{pid}")
def update_product(pid: UUID, body: ProductIn, uid: UUID = Depends(current_user)):
    with db() as c:
        _require_product(c, pid, uid)
        c.execute(
            "UPDATE voxora_v2.products SET name=%s, description=%s WHERE id=%s",
            (body.name.strip(), body.description.strip(), pid),
        )
    return {"ok": True}


@router.delete("/products/{pid}")
def delete_product(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        _require_product(c, pid, uid)
        c.execute("DELETE FROM voxora_v2.products WHERE id=%s", (pid,))
    return {"ok": True}


def _save_photo(
    uid: UUID,
    pid: UUID,
    raw: bytes,
    filename: str,
    angle: str,
    azimuth_deg: float | None = None,
    elevation_deg: float | None = None,
) -> dict:
    if len(raw) > 25 * 1024 * 1024:
        raise HTTPException(413, "Maximum photo size is 25 MB.")
    try:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
        im.verify()
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
        if im.width * im.height > 50_000_000:
            raise ValueError("Image too large")
    except Exception:
        raise HTTPException(400, "Upload a valid JPEG or PNG under 50 megapixels.")

    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=92)
    photo_id = uuid4()
    key = f"{uid}/products/{pid}/photos/{photo_id}.jpg"
    storage.put_bytes(key, buf.getvalue())

    with db() as c:
        c.execute(
            """INSERT INTO voxora_v2.product_photos
               (id, product_id, filename, angle, azimuth_deg, elevation_deg, storage_key)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (photo_id, pid, filename or "photo.jpg", angle.strip()[:40], azimuth_deg, elevation_deg, key),
        )
        c.execute(
            "UPDATE voxora_v2.products SET status='photos_uploaded', confirmed=false WHERE id=%s",
            (pid,),
        )
    return {"id": str(photo_id), "angle": angle, "azimuth_deg": azimuth_deg}


@router.post("/products/{pid}/photos")
async def upload_photo(
    pid: UUID,
    file: UploadFile = File(),
    angle: str = Form("other"),
    azimuth_deg: float | None = Form(None),
    elevation_deg: float | None = Form(None),
    uid: UUID = Depends(current_user),
):
    with db() as c:
        _require_product(c, pid, uid)
    raw = await file.read(25 * 1024 * 1024 + 1)
    return _save_photo(uid, pid, raw, file.filename or "photo.jpg", angle, azimuth_deg, elevation_deg)


@router.get("/products/{pid}/photos")
def list_photos(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        _require_product(c, pid, uid)
        rows = c.execute(
            """SELECT id, filename, angle, azimuth_deg, elevation_deg
               FROM voxora_v2.product_photos WHERE product_id=%s ORDER BY created_at""",
            (pid,),
        ).fetchall()
    return [
        {
            "id": str(r[0]),
            "filename": r[1],
            "angle": r[2],
            "azimuth_deg": r[3],
            "elevation_deg": r[4],
        }
        for r in rows
    ]


@router.put("/products/{pid}/photos/{photo_id}/angle")
def set_photo_angle(pid: UUID, photo_id: UUID, body: PhotoAngle, uid: UUID = Depends(current_user)):
    with db() as c:
        row = c.execute(
            """UPDATE voxora_v2.product_photos f SET angle=%s
               FROM voxora_v2.products p
               WHERE f.id=%s AND f.product_id=p.id AND p.id=%s AND p.user_id=%s
               RETURNING f.id""",
            (body.angle, photo_id, pid, uid),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Photo not found.")
    return {"id": str(photo_id), "angle": body.angle}


@router.get("/products/{pid}/photos/{photo_id}")
def get_photo_file(pid: UUID, photo_id: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        row = c.execute(
            """SELECT f.storage_key FROM voxora_v2.product_photos f
               JOIN voxora_v2.products p ON p.id=f.product_id
               WHERE f.id=%s AND p.id=%s AND p.user_id=%s""",
            (photo_id, pid, uid),
        ).fetchone()
    if not row:
        raise HTTPException(404)
    return FileResponse(storage.get_path(row[0]))


# --- Level 2 Guided Live Camera Capture Sessions ---


@router.post("/products/{pid}/capture-session")
def create_capture_session(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        _require_product(c, pid, uid)
        token = secrets.token_urlsafe(24)
        expires = datetime.now(timezone.utc) + timedelta(minutes=30)
        c.execute(
            """INSERT INTO voxora_v2.capture_sessions (token, product_id, user_id, expires_at)
               VALUES (%s, %s, %s, %s)""",
            (token, pid, uid, expires),
        )
    return {"token": token, "capture_path": f"/capture/{token}", "expires_at": expires.isoformat()}


@router.get("/capture/{token}")
def get_capture_session(token: str):
    with db() as c:
        row = c.execute(
            """SELECT cs.product_id, p.name, cs.status, cs.captured_count
               FROM voxora_v2.capture_sessions cs
               JOIN voxora_v2.products p ON p.id=cs.product_id
               WHERE cs.token=%s AND cs.expires_at>now()""",
            (token,),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Capture link expired or invalid.")
    return {"product_id": str(row[0]), "product_name": row[1], "status": row[2], "captured_count": row[3]}


@router.post("/capture/{token}/plan")
async def plan_capture_session(token: str, file: UploadFile = File()):
    """Analyze Shot #1 with Vision AI and return a dynamic product-specific shot plan."""
    from engines.storyboard_chat.engine import plan_capture_from_first_photo

    with db() as c:
        row = c.execute(
            """SELECT cs.product_id, cs.user_id, p.name, p.description
               FROM voxora_v2.capture_sessions cs
               JOIN voxora_v2.products p ON p.id=cs.product_id
               WHERE cs.token=%s AND cs.expires_at>now()""",
            (token,),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Capture session expired.")
    pid, uid, name, desc = row
    raw = await file.read(25 * 1024 * 1024 + 1)
    saved = _save_photo(uid, pid, raw, file.filename or "front.jpg", "front", 0.0, 15.0)
    with db() as c:
        c.execute("UPDATE voxora_v2.capture_sessions SET captured_count=captured_count+1 WHERE token=%s", (token,))
    plan = plan_capture_from_first_photo(name, desc, raw)
    return {"saved": saved, "plan": plan}


@router.post("/capture/{token}/photos")
async def upload_capture_photo(
    token: str,
    file: UploadFile = File(),
    angle: str = Form("orbit"),
    azimuth_deg: float | None = Form(None),
    elevation_deg: float | None = Form(None),
):
    with db() as c:
        row = c.execute(
            """SELECT cs.product_id, cs.user_id
               FROM voxora_v2.capture_sessions cs
               WHERE cs.token=%s AND cs.expires_at>now()""",
            (token,),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Capture session expired.")
    pid, uid = row
    raw = await file.read(25 * 1024 * 1024 + 1)
    saved = _save_photo(uid, pid, raw, file.filename or f"{angle}.jpg", angle, azimuth_deg, elevation_deg)
    with db() as c:
        cnt = c.execute(
            "UPDATE voxora_v2.capture_sessions SET captured_count=captured_count+1 WHERE token=%s RETURNING captured_count",
            (token,),
        ).fetchone()
    return {"saved": saved, "captured_count": cnt[0] if cnt else 1}


@router.post("/capture/{token}/analyze-coverage")
def analyze_capture_coverage(token: str):
    """Dynamic 2-3s periodic coverage analysis across captured frames."""
    from engines.storyboard_chat.engine import analyze_scan_coverage

    with db() as c:
        row = c.execute(
            """SELECT cs.product_id, p.name, p.description
               FROM voxora_v2.capture_sessions cs
               JOIN voxora_v2.products p ON p.id=cs.product_id
               WHERE cs.token=%s AND cs.expires_at>now()""",
            (token,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Capture session expired.")
        pid, prod_name, prod_desc = row
        rows = c.execute(
            """SELECT storage_key, angle, azimuth_deg, elevation_deg
               FROM voxora_v2.product_photos
               WHERE product_id=%s ORDER BY created_at""",
            (pid,),
        ).fetchall()

    photos = [
        {
            "path": storage.get_path(r[0]),
            "angle": r[1],
            "azimuth_deg": r[2],
            "elevation_deg": r[3],
        }
        for r in rows
    ]
    return analyze_scan_coverage(prod_name, prod_desc, photos)


@router.post("/capture/{token}/complete")
def complete_capture_session(token: str):
    with db() as c:
        row = c.execute(
            "UPDATE voxora_v2.capture_sessions SET status='completed' WHERE token=%s RETURNING product_id, captured_count",
            (token,),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Capture session not found.")
    return {"ok": True, "product_id": str(row[0]), "captured_count": row[1]}


# --- Engine 1 (model_3d) & AI Product Analysis ---


@router.post("/products/{pid}/analyze")
def analyze_product(pid: UUID, uid: UUID = Depends(current_user)):
    from engines.storyboard_chat.engine import analyze_product_photos

    with db() as c:
        prod = _require_product(c, pid, uid)
        rows = c.execute(
            "SELECT storage_key FROM voxora_v2.product_photos WHERE product_id=%s ORDER BY created_at LIMIT 4",
            (pid,),
        ).fetchall()
    paths = [storage.get_path(r[0]) for r in rows]
    profile = analyze_product_photos(prod[1], prod[2], paths)
    with db() as c:
        from psycopg.types.json import Jsonb

        c.execute(
            """INSERT INTO voxora_v2.product_profiles (product_id, details) VALUES (%s, %s)
               ON CONFLICT (product_id) DO UPDATE SET details=excluded.details, updated_at=now()""",
            (pid, Jsonb(profile)),
        )
    return profile


@router.get("/products/{pid}/profile")
def get_product_profile(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        _require_product(c, pid, uid)
        row = c.execute("SELECT details FROM voxora_v2.product_profiles WHERE product_id=%s", (pid,)).fetchone()
    if not row:
        raise HTTPException(404, "Analyze the product first.")
    return row[0]


@router.post("/products/{pid}/model")
def build_product_model(pid: UUID, uid: UUID = Depends(current_user)):
    from gateway.core.remote_engines import run_build_3d

    with db() as c:
        prod = _require_product(c, pid, uid)
        rows = c.execute(
            """SELECT angle, azimuth_deg, elevation_deg, storage_key
               FROM voxora_v2.product_photos WHERE product_id=%s ORDER BY created_at""",
            (pid,),
        ).fetchall()
    if not rows:
        raise HTTPException(409, "Upload or capture product photos first.")

    views = [
        {
            "angle": r[0],
            "azimuth_deg": r[1],
            "elevation_deg": r[2],
            "path": str(storage.get_path(r[3])),
        }
        for r in rows
    ]
    model_key = f"{uid}/products/{pid}/model.glb"

    def _run(_job_id: UUID, _payload: dict) -> dict:
        out_path = storage.get_path(model_key)
        info = run_build_3d(views, out_path, product_name=prod[1], product_description=prod[2])
        from psycopg.types.json import Jsonb

        with db() as conn:
            conn.execute(
                """INSERT INTO voxora_v2.product_models (product_id, quality, storage_key, details)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (product_id) DO UPDATE
                   SET quality=excluded.quality, storage_key=excluded.storage_key,
                       details=excluded.details, created_at=now()""",
                (pid, info["quality"], model_key, Jsonb(info)),
            )
            conn.execute("UPDATE voxora_v2.products SET status='model_ready' WHERE id=%s", (pid,))
        return info

    job_id = jobs.enqueue("model_3d", pid, uid, {"view_count": len(views)}, _run)
    return {"job_id": str(job_id), "state": "queued"}


@router.get("/products/{pid}/model/status")
def product_model_status(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        _require_product(c, pid, uid)
    return jobs.latest_job("model_3d", pid) or {"state": "none"}


@router.post("/products/{pid}/model/edit")
def edit_product_model(pid: UUID, body: ModelEditIn, uid: UUID = Depends(current_user)):
    from gateway.core.remote_engines import run_edit_3d

    with db() as c:
        _require_product(c, pid, uid)
        row = c.execute(
            "SELECT storage_key, details FROM voxora_v2.product_models WHERE product_id=%s",
            (pid,),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Build the 3D model first.")
    glb_path = storage.get_path(row[0])
    result = run_edit_3d(glb_path, body.instruction)
    with db() as c:
        from psycopg.types.json import Jsonb

        c.execute(
            "UPDATE voxora_v2.product_models SET details=%s, created_at=now() WHERE product_id=%s",
            (Jsonb(result), pid),
        )
    return result


@router.get("/products/{pid}/model")
def get_product_model(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        row = c.execute(
            """SELECT m.storage_key FROM voxora_v2.product_models m
               JOIN voxora_v2.products p ON p.id=m.product_id
               WHERE p.id=%s AND p.user_id=%s""",
            (pid, uid),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Model not built yet.")
    return FileResponse(storage.get_path(row[0]), media_type="model/gltf-binary")


@router.post("/products/{pid}/confirm")
def confirm_product(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        _require_product(c, pid, uid)
        c.execute(
            "UPDATE voxora_v2.products SET confirmed=true, status='confirmed' WHERE id=%s",
            (pid,),
        )
    return {"confirmed": True}
