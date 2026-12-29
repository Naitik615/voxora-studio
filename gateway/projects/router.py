"""Project CRUD, product linking, and canvas product verification."""
from __future__ import annotations

from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from gateway.auth.router import current_user
from gateway.core.db import db

router = APIRouter(prefix="/api", tags=["projects"])


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    product_id: UUID | None = None


class LinkProductIn(BaseModel):
    product_id: UUID


def require_project(c, pid: UUID, uid: UUID) -> tuple:
    row = c.execute(
        """SELECT p.id, p.name, p.product_id, p.product_verified, p.status
           FROM voxora_v2.projects p WHERE p.id=%s AND p.user_id=%s""",
        (pid, uid),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Project not found.")
    return row


@router.get("/projects")
def list_projects(uid: UUID = Depends(current_user)):
    with db() as c:
        rows = c.execute(
            """SELECT p.id, p.name, p.status, p.product_id, pr.name, p.product_verified,
                      o.state, o.amount_paise
               FROM voxora_v2.projects p
               LEFT JOIN voxora_v2.products pr ON pr.id=p.product_id
               LEFT JOIN voxora_v2.production_orders o ON o.project_id=p.id
               WHERE p.user_id=%s
               ORDER BY p.created_at DESC""",
            (uid,),
        ).fetchall()
    return [
        {
            "id": str(r[0]),
            "name": r[1],
            "status": r[2],
            "product_id": str(r[3]) if r[3] else None,
            "product_name": r[4],
            "product_verified": r[5],
            "order_state": r[6] or "none",
            "amount_paise": r[7],
        }
        for r in rows
    ]


@router.post("/projects")
def create_project(body: ProjectIn, uid: UUID = Depends(current_user)):
    with db() as c:
        if body.product_id and not c.execute(
            "SELECT 1 FROM voxora_v2.products WHERE id=%s AND user_id=%s", (body.product_id, uid)
        ).fetchone():
            raise HTTPException(404, "Product not found.")
        pid = uuid4()
        verified = body.product_id is not None
        status = "product_verified" if verified else "draft"
        c.execute(
            "INSERT INTO voxora_v2.projects (id, user_id, name, product_id, product_verified, status) VALUES (%s, %s, %s, %s, %s, %s)",
            (pid, uid, body.name.strip(), body.product_id, verified, status),
        )
    return {"id": str(pid), "status": status, "product_verified": verified}


def ensure_editable(c, pid, *, invalidate_quote=True):
    c.execute("SELECT id FROM voxora_v2.projects WHERE id=%s FOR UPDATE", (pid,))
    order = c.execute("SELECT state FROM voxora_v2.production_orders WHERE project_id=%s", (pid,)).fetchone()
    if order and order[0] in ("submitted","preparing","production","staged","review","awaiting_payment","paid","queued","rendering"):
        raise HTTPException(409, "This production is locked. Use a new project for another version.")
    if invalidate_quote and order and order[0] == "quoted":
        c.execute("DELETE FROM voxora_v2.production_orders WHERE project_id=%s AND state='quoted'", (pid,))


@router.put("/projects/{pid}/product")
def link_product(pid: UUID, body: LinkProductIn, uid: UUID = Depends(current_user)):
    with db() as c:
        require_project(c, pid, uid)
        ensure_editable(c, pid)
        if not c.execute(
            "SELECT 1 FROM voxora_v2.products WHERE id=%s AND user_id=%s", (body.product_id, uid)
        ).fetchone():
            raise HTTPException(404, "Product not found.")
        for table in ("storyboards","briefs","story_messages"):
            c.execute(f"DELETE FROM voxora_v2.{table} WHERE project_id=%s AND EXISTS (SELECT 1 FROM voxora_v2.projects WHERE id=%s AND product_id IS DISTINCT FROM %s)", (pid,pid,body.product_id))
        c.execute(
            "UPDATE voxora_v2.projects SET product_id=%s, product_verified=false WHERE id=%s",
            (body.product_id, pid),
        )
    return {"ok": True, "product_id": str(body.product_id), "product_verified": False}


@router.post("/projects/{pid}/verify-product")
def verify_product(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        proj = require_project(c, pid, uid)
        if not proj[2]:
            raise HTTPException(409, "Import a product into this project first.")
        c.execute(
            "UPDATE voxora_v2.projects SET product_verified=true, status='product_verified' WHERE id=%s",
            (pid,),
        )
    return {"product_verified": True}


@router.delete("/projects/{pid}")
def delete_project(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        require_project(c, pid, uid)
        ensure_editable(c, pid)
        c.execute("DELETE FROM voxora_v2.projects WHERE id=%s", (pid,))
    return {"ok": True}
