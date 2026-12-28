"""Operator-only production queue. Drafts are never exposed by customer routes."""

import logging
import shutil
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from psycopg.types.json import Jsonb

from engines.video_gen import production
from engines.video_gen.engine import _burn_watermark
from gateway.auth.router import current_user
from gateway.core import storage
from gateway.core.db import db
from gateway.orders.router import _send_email

router = APIRouter(prefix="/api/production", tags=["production"])


@router.get("/access")
def access(uid: UUID = Depends(current_user)):
    from gateway.orders.router import operator_ids
    ids = operator_ids()
    return {"admin": uid in ids, "accepting": bool(ids)}


def operator(uid: UUID = Depends(current_user)):
    if not access(uid)["admin"]:
        raise HTTPException(403, "Operator access required.")
    return uid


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
            o.details->'product'->>'name',o.details->>'seconds',o.issue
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
            issue=r[8],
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
    return FileResponse(
        storage.get_path(d["folder"] + "/" + name),
        media_type=mime,
        filename=filename,
        headers=headers,
    )


def prepare(pid, d):
    try:
        plan, model = production.direction(d)
        data = production.payload(d, plan)
        for target in ("colab", "jupyter"):
            storage.put_bytes(
                d["folder"] + "/" + target + ".ipynb",
                production.notebook(data, target == "colab"),
            )
        with db() as c:
            c.execute(
                """UPDATE voxora_v2.production_orders SET state='production',details=%s,updated_at=now()
                         WHERE project_id=%s AND state='preparing'""",
                (Jsonb(dict(d, plan=plan, planner=model)), pid),
            )
    except Exception as exc:
        logging.exception("Production preparation failed for %s", pid)
        detail = getattr(exc, "detail", None) or str(exc) or exc.__class__.__name__
        issue = f"Preparation failed ({str(detail)[:220]}). Check Velona configuration, shot plan and product files, then retry."
        with db() as c:
            c.execute(
                """UPDATE voxora_v2.production_orders SET state='submitted',
                issue=%s,
                updated_at=now() WHERE project_id=%s AND state='preparing'""",
                (issue, pid),
            )


@router.post("/{pid}/approve")
def approve(pid: UUID, tasks: BackgroundTasks, uid: UUID = Depends(operator)):
    with db() as c:
        state, d, *_ = request_row(c, pid)
        if state != "submitted":
            raise HTTPException(409, "Already approved.")
        d["approved_by"] = str(uid)
        c.execute(
            """UPDATE voxora_v2.production_orders SET state='preparing',issue=NULL,
                     details=%s,updated_at=now() WHERE project_id=%s""",
            (Jsonb(d), pid),
        )
    tasks.add_task(prepare, pid, d)
    return {"state": "preparing"}


@router.post("/{pid}/upload")
def upload(pid: UUID, file: UploadFile, uid: UUID = Depends(operator)):
    with db() as c:
        state, d, _, previous, *_ = request_row(c, pid)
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
        _burn_watermark(src, storage.get_path(preview))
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


@router.post("/{pid}/send")
def publish(pid: UUID, draft: str, uid: UUID = Depends(operator)):
    with db() as c:
        state, d, owner, preview, clean, _ = request_row(c, pid)
        if (
            state != "staged"
            or draft != d.get("draft")
            or not all(storage.exists(k) for k in (preview, clean))
        ):
            raise HTTPException(409, "Upload and check a draft before sending.")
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
