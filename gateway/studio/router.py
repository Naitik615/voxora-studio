"""Storyboard Studio APIs: brief, 100% understanding chat, storyboard, pixel preview, and dynamic billing."""

from __future__ import annotations

import hashlib
import json
from uuid import UUID
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from gateway.auth.router import current_user
from gateway.core import jobs, remote_engines, storage
from gateway.core.config import int_setting, setting, test_mode
from gateway.core.db import db
from gateway.projects.router import require_project, ensure_editable

router = APIRouter(prefix="/api", tags=["studio"])


class BriefIn(BaseModel):
    video_type: str = Field(default="", max_length=120)
    duration_seconds: int = Field(default=15, ge=5, le=180)
    theme: str = Field(default="", max_length=250)
    audience: str = Field(default="", max_length=250)
    goal: str = Field(default="", max_length=2000)
    key_angles: str = Field(default="", max_length=3000)
    cta: str = Field(default="", max_length=500)
    direction: str = Field(default="", max_length=4000)
    speech: Literal["off", "auto"] = "auto"
    music: Literal["off", "auto"] = "auto"
    revision: str | None = None


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    revision: str | None = None


class StoryboardIn(BaseModel):
    hook_strategy: str = Field(default="", max_length=400)
    color_lighting: str = Field(default="", max_length=400)
    music_style: str = Field(default="", max_length=300)
    summary: str = Field(default="", max_length=1200)
    scenes: list[dict] = Field(min_length=1, max_length=12)


def compute_storyboard_hash(board: dict) -> str:
    canonical = json.dumps(board, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(canonical).hexdigest()[:16]


def compute_quote(board: dict | None, duration_fallback: int = 15, quality: str = "standard") -> dict:
    scenes = (board or {}).get("scenes") or []
    secs = sum(max(1, min(180, int(float(s.get("seconds", 3))))) for s in scenes) if scenes else duration_fallback
    if test_mode():
        base = int_setting("VOXORA_TEST_BASE_INR", 49)
        per_sec = int_setting("VOXORA_TEST_PER_SECOND_INR", 5)
    else:
        base = int_setting("VOXORA_BASE_PRICE_INR", 299)
        per_sec = int_setting("VOXORA_PER_SECOND_INR", 25)
    scene_count = max(1, len(scenes))
    complexity_inr = max(0, scene_count - 3) * 15
    high = max(101, int_setting("VOXORA_HIGH_PERCENT",140))
    cinema = max(high+1, int_setting("VOXORA_CINEMA_PERCENT",250))
    hq_multiplier = {"standard":100, "high":high, "cinema":cinema}[quality]/100
    total_inr = round((base + per_sec * secs + complexity_inr) * hq_multiplier)
    return {
        "amount_paise": int(total_inr * 100),
        "amount_inr": total_inr,
        "currency": "INR",
        "seconds": secs,
        "scene_count": scene_count,
        "test_mode": test_mode(),
    }


def _revision(c, pid):
    row = c.execute(
        """SELECT p.product_id,p.product_verified,b.updated_at,s.updated_at,
                  (SELECT max(id) FROM voxora_v2.story_messages WHERE project_id=p.id)
           FROM voxora_v2.projects p
           LEFT JOIN voxora_v2.briefs b ON b.project_id=p.id
           LEFT JOIN voxora_v2.storyboards s ON s.project_id=p.id WHERE p.id=%s""",
        (pid,),
    ).fetchone()
    return hashlib.sha256(str(row).encode()).hexdigest()


def _check_revision(c, pid, expected):
    if expected and _revision(c, pid) != expected:
        raise HTTPException(
            409, "The project changed. Reload the studio before continuing."
        )


def _story_context(pid: UUID, uid: UUID, *, writing=False, expected=None):
    from engines.storyboard_chat.engine import compute_understanding

    with db() as c:
        require_project(c, pid, uid)
        _check_revision(c, pid, expected)
        revision = expected or _revision(c, pid)
        row = c.execute(
            """SELECT p.product_id, p.product_verified,
                      b.video_type, b.duration_seconds, b.theme, b.audience, b.goal,
                      b.slots, b.understanding_pct, pp.details, pr.name, pr.description, s.content, s.storyboard_hash, COALESCE(b.updated_at>s.updated_at,false), o.state
               FROM voxora_v2.projects p
               LEFT JOIN voxora_v2.briefs b ON b.project_id=p.id
               LEFT JOIN voxora_v2.products pr ON pr.id=p.product_id
               LEFT JOIN voxora_v2.storyboards s ON s.project_id=p.id
               LEFT JOIN voxora_v2.production_orders o ON o.project_id=p.id
               LEFT JOIN voxora_v2.product_profiles pp ON pp.product_id=p.product_id
               WHERE p.id=%s AND p.user_id=%s""",
            (pid, uid),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Project not found.")
        if not row[0]:
            raise HTTPException(409, "Import a product into this project first.")
        if not row[1]:
            raise HTTPException(409, "Verify the imported product on the canvas first.")
        if writing and row[15] not in (None, "quoted", "failed"):
            raise HTTPException(409, "This production is locked.")
        history = [
            {"role": r[0], "content": r[1]}
            for r in c.execute(
                "SELECT role, content FROM voxora_v2.story_messages WHERE project_id=%s ORDER BY id",
                (pid,),
            ).fetchall()
        ]
        _check_revision(c, pid, revision)
    profile = {**(row[9] or {}), "product_name": row[10], "description": row[11]}
    brief = {
        "video_type": row[2] or "",
        "duration_seconds": row[3] or 15,
        "theme": row[4] or "",
        "audience": row[5] or "",
        "goal": row[6] or "",
        "slots": row[7] or {},
        "understanding_pct": row[8] or 0,
    }
    # Older chat responses stored corrections only in slots.
    slots, _ = compute_understanding(brief, {})
    slots, pct = compute_understanding({}, {**slots, **brief["slots"]})
    brief.update(slots=slots, understanding_pct=pct)
    for key in ("video_type", "theme", "audience", "goal"):
        brief[key] = slots.get(key, "")
    brief["duration_seconds"] = int(slots.get("duration", "15s")[:-1])
    return profile, brief, history, bool(row[9]), row[12:15], revision


def _write_brief(c, pid, slots, pct):
    c.execute(
        """INSERT INTO voxora_v2.briefs
               (project_id, video_type, duration_seconds, theme, audience, goal, slots, understanding_pct)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (project_id) DO UPDATE
               SET video_type=excluded.video_type, duration_seconds=excluded.duration_seconds,
                   theme=excluded.theme, audience=excluded.audience, goal=excluded.goal,
                   slots=excluded.slots, understanding_pct=excluded.understanding_pct,
                   updated_at=now()""",
        (
            pid,
            slots.get("video_type", ""),
            int(slots.get("duration", "15s")[:-1]),
            slots.get("theme", ""),
            slots.get("audience", ""),
            slots.get("goal", ""),
            Jsonb(slots),
            pct,
        ),
    )


@router.put("/projects/{pid}/brief")
def save_brief(pid: UUID, body: BriefIn, uid: UUID = Depends(current_user)):
    from engines.storyboard_chat.engine import compute_understanding

    with db() as c:
        require_project(c, pid, uid)
        ensure_editable(c, pid)
        _check_revision(c, pid, body.revision)
        prior = c.execute(
            "SELECT slots FROM voxora_v2.briefs WHERE project_id=%s", (pid,)
        ).fetchone()
        existing = prior[0] if prior else {}
        slots, pct = compute_understanding(
            body.model_dump(exclude_unset=True), {"duration": "15s", **existing}
        )
        _write_brief(c, pid, slots, pct)
        revision = _revision(c, pid)
    return {
        "revision": revision,
        "saved": True,
        "understanding_pct": pct,
        "slots": slots,
    }


@router.get("/projects/{pid}/story")
def get_story(pid: UUID, uid: UUID = Depends(current_user)):
    profile, brief, history, has_profile, row, revision = _story_context(pid, uid)
    board, board_hash, stale = row
    return {
        "revision": revision,
        "has_profile": has_profile,
        "profile": profile,
        "brief": brief,
        "messages": history,
        "storyboard": board,
        "storyboard_stale": bool(stale),
        "storyboard_hash": board_hash,
        "quote": compute_quote(board, brief["duration_seconds"]),
        "quality_quotes": {
            q: compute_quote(board, brief["duration_seconds"], q)
            for q in ("standard", "high", "cinema")
        },
    }


@router.post("/projects/{pid}/chat")
def studio_chat(pid: UUID, body: ChatIn, uid: UUID = Depends(current_user)):
    from engines.storyboard_chat.engine import creative_turn

    profile, brief, history, _, board, revision = _story_context(
        pid, uid, writing=True, expected=body.revision
    )
    if not body.message.strip():
        raise HTTPException(422, "Enter a message.")
    turn = creative_turn(
        profile, brief, history, body.message.strip(), previous_board=board[0]
    )
    changed = turn["slots"] != brief["slots"]

    with db() as c:
        ensure_editable(c, pid, invalidate_quote=changed)
        _check_revision(c, pid, revision)
        c.execute(
            "INSERT INTO voxora_v2.story_messages (project_id, role, content) VALUES (%s, %s, %s)",
            (pid, "user", body.message.strip()),
        )
        c.execute(
            "INSERT INTO voxora_v2.story_messages (project_id, role, content) VALUES (%s, %s, %s)",
            (pid, "assistant", turn["reply"]),
        )
        if changed:
            _write_brief(c, pid, turn["slots"], turn["understanding_pct"])
        turn["revision"] = _revision(c, pid)
    return turn


@router.post("/projects/{pid}/storyboard")
def generate_storyboard(
    pid: UUID, uid: UUID = Depends(current_user), revision: str | None = None
):
    from engines.storyboard_chat.engine import build_storyboard

    profile, brief, history, _, previous, revision = _story_context(
        pid, uid, writing=True, expected=revision
    )
    if brief["understanding_pct"] < 100:
        raise HTTPException(409, "Complete the required creative brief fields first.")
    board = build_storyboard(profile, brief, history, previous_board=previous[0])
    board_hash = compute_storyboard_hash(board)
    with db() as c:
        ensure_editable(c, pid)
        _check_revision(c, pid, revision)
        c.execute(
            """INSERT INTO voxora_v2.storyboards (project_id, storyboard_hash, content)
               VALUES (%s, %s, %s)
               ON CONFLICT (project_id) DO UPDATE
               SET storyboard_hash=excluded.storyboard_hash, content=excluded.content, updated_at=now()""",
            (pid, board_hash, Jsonb(board)),
        )
        c.execute("UPDATE voxora_v2.projects SET status='storyboard_ready' WHERE id=%s", (pid,))
    return {"storyboard": board, "storyboard_hash": board_hash, "quote": compute_quote(board, brief["duration_seconds"])}


@router.put("/projects/{pid}/storyboard")
def update_storyboard(pid: UUID, body: StoryboardIn, uid: UUID = Depends(current_user)):
    from engines.storyboard_chat.audio import normalize_audio
    board = body.model_dump(exclude_unset=True)
    board["summary"] = body.summary
    try:
        for scene in board["scenes"]:
            if not isinstance(scene.get("visual"),str) or not scene["visual"].strip():
                raise HTTPException(422,"Every scene needs a visual description.")
            seconds = float(scene["seconds"])
            if not seconds.is_integer() or not 1 <= seconds <= 180:
                raise ValueError
            scene["seconds"] = int(seconds)
        if sum(s["seconds"] for s in board["scenes"]) > 180:
            raise ValueError
        normalize_audio(board["scenes"])
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(422, "Use whole seconds per scene and at most 180 seconds total.") from exc
    board_hash = compute_storyboard_hash(board)
    with db() as c:
        require_project(c, pid, uid)
        ensure_editable(c,pid)
        c.execute(
            """INSERT INTO voxora_v2.storyboards (project_id, storyboard_hash, content)
               VALUES (%s, %s, %s)
               ON CONFLICT (project_id) DO UPDATE
               SET storyboard_hash=excluded.storyboard_hash, content=excluded.content, updated_at=now()""",
            (pid, board_hash, Jsonb(board)),
        )
    return {"storyboard": board, "storyboard_hash": board_hash, "quote": compute_quote(board)}


# --- Engine 3 (pixel_preview): Apply Changes -> Cached B&W / Colored Pixel MP4 ---


@router.post("/projects/{pid}/pixel-preview")
def apply_pixel_preview(pid: UUID, uid: UUID = Depends(current_user)):
    from gateway.core.remote_engines import run_pixel_preview

    with db() as c:
        proj = require_project(c, pid, uid)
        board_row = c.execute(
            "SELECT storyboard_hash, content FROM voxora_v2.storyboards WHERE project_id=%s",
            (pid,),
        ).fetchone()
        if not board_row:
            raise HTTPException(409, "Generate a storyboard first.")
        tier_row = c.execute("SELECT tier FROM voxora_v2.users WHERE id=%s", (uid,)).fetchone()
        user_tier = tier_row[0] if tier_row else "standard"
        photos = [
            str(storage.get_path(r[0]))
            for r in c.execute(
                "SELECT storage_key FROM voxora_v2.product_photos WHERE product_id=%s ORDER BY created_at LIMIT 6",
                (proj[2],),
            ).fetchall()
        ]

    board_hash, board = board_row
    color_mode = "color" if user_tier == "premium" else "bw"
    preview_key = f"cache/pixel/{pid}/{board_hash}_{color_mode}.mp4"

    if storage.exists(preview_key):
        return {"state": "done", "cached": True, "color_mode": color_mode, "storyboard_hash": board_hash}

    def _run(_job_id: UUID, _payload: dict) -> dict:
        out_path = storage.get_path(preview_key)
        return run_pixel_preview(board, photos, out_path, color_mode=color_mode)

    job_id = jobs.enqueue("pixel_preview", pid, uid, {"hash": board_hash, "mode": color_mode}, _run)
    return {"job_id": str(job_id), "state": "queued", "cached": False, "color_mode": color_mode}


@router.get("/projects/{pid}/pixel-preview/status")
def pixel_preview_status(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        require_project(c, pid, uid)
    return jobs.latest_job("pixel_preview", pid) or {"state": "none"}


@router.get("/projects/{pid}/pixel-preview/video")
def pixel_preview_video(pid: UUID, uid: UUID = Depends(current_user)):
    with db() as c:
        require_project(c, pid, uid)
        board_row = c.execute("SELECT storyboard_hash FROM voxora_v2.storyboards WHERE project_id=%s", (pid,)).fetchone()
        tier_row = c.execute("SELECT tier FROM voxora_v2.users WHERE id=%s", (uid,)).fetchone()
    if not board_row:
        raise HTTPException(404)
    color_mode = "color" if (tier_row and tier_row[0] == "premium") else "bw"
    key = f"cache/pixel/{pid}/{board_row[0]}_{color_mode}.mp4"
    if not storage.exists(key):
        raise HTTPException(404, "Click Apply Changes to render pixel preview.")
    return FileResponse(storage.get_path(key), media_type="video/mp4")


def _anim2d_context(pid: UUID, uid: UUID) -> tuple[str, dict, str, list[str], bool]:
    with db() as c:
        proj = require_project(c, pid, uid)
        board_row = c.execute(
            "SELECT storyboard_hash, content FROM voxora_v2.storyboards WHERE project_id=%s",
            (pid,),
        ).fetchone()
        if not board_row:
            raise HTTPException(409, "Generate a storyboard first.")
        prod_name = ""
        photo_ids: list[str] = []
        has_model = False
        if proj[2]:
            pr = c.execute("SELECT name FROM voxora_v2.products WHERE id=%s", (proj[2],)).fetchone()
            prod_name = pr[0] if pr else ""
            photo_ids = [
                str(r[0])
                for r in c.execute(
                    "SELECT id FROM voxora_v2.product_photos WHERE product_id=%s ORDER BY created_at LIMIT 8",
                    (proj[2],),
                ).fetchall()
            ]
            has_model = c.execute("SELECT 1 FROM voxora_v2.product_models WHERE product_id=%s", (proj[2],)).fetchone() is not None
    return board_row[0], board_row[1], str(proj[2]) if proj[2] else "", photo_ids, has_model, prod_name


@router.post("/projects/{pid}/preview-2d")
def get_2d_animated_preview(pid: UUID, uid: UUID = Depends(current_user)):
    """Queue or return cached 2D animated storyboard keyframes via Mac Engine Server."""
    board_hash, board, prod_id, photo_ids, has_model, prod_name = _anim2d_context(pid, uid)
    cache_key = f"cache/anim2d/{pid}/{board_hash}_v4.json"
    if storage.exists(cache_key):
        try:
            frames = json.loads(storage.get_path(cache_key).read_text(encoding="utf-8"))
            if isinstance(frames, list) and frames:
                return {
                    "state": "done",
                    "cached": True,
                    "storyboard_hash": board_hash,
                    "product_id": prod_id or None,
                    "photo_ids": photo_ids,
                    "has_model": has_model,
                    "frames": frames,
                }
        except Exception:
            pass

    def _run(job_id: UUID, _payload: dict) -> dict:
        def _progress(completed: int, total: int, current: str) -> None:
            pct = int(completed * 100 / max(1, total))
            try:
                with db() as c:
                    c.execute(
                        "UPDATE voxora_v2.jobs SET result=%s, updated_at=now() WHERE id=%s",
                        (Jsonb({"completed": completed, "total": total, "pct": pct, "current": current}), job_id),
                    )
            except Exception:
                pass

        def _load_scene(idx: int) -> dict | None:
            skey = f"cache/anim2d/{pid}/{board_hash}_s{idx}.json"
            if not storage.exists(skey):
                return None
            try:
                return json.loads(storage.get_path(skey).read_text(encoding="utf-8"))
            except Exception:
                return None

        def _save_scene(idx: int, frame: dict) -> None:
            skey = f"cache/anim2d/{pid}/{board_hash}_s{idx}.json"
            try:
                storage.put_bytes(skey, json.dumps(frame, ensure_ascii=False).encode("utf-8"))
            except Exception:
                pass

        frames = remote_engines.run_anim_2d(
            board,
            prod_name,
            on_progress=_progress,
            load_scene=_load_scene,
            save_scene=_save_scene,
        )
        storage.put_bytes(cache_key, json.dumps(frames, ensure_ascii=False).encode("utf-8"))
        return {"hash": board_hash, "count": len(frames), "completed": len(frames), "total": len(frames), "pct": 100}

    job_id = jobs.enqueue("anim_2d", pid, uid, {"hash": board_hash}, _run)
    return {"job_id": str(job_id), "state": "queued", "cached": False}


@router.get("/projects/{pid}/preview-2d/status")
def get_2d_animated_preview_status(pid: UUID, uid: UUID = Depends(current_user)):
    board_hash, _board, prod_id, photo_ids, has_model, _prod_name = _anim2d_context(pid, uid)
    cache_key = f"cache/anim2d/{pid}/{board_hash}_v4.json"
    if storage.exists(cache_key):
        try:
            frames = json.loads(storage.get_path(cache_key).read_text(encoding="utf-8"))
            if isinstance(frames, list) and frames:
                return {
                    "state": "done",
                    "storyboard_hash": board_hash,
                    "product_id": prod_id or None,
                    "photo_ids": photo_ids,
                    "has_model": has_model,
                    "frames": frames,
                }
        except Exception:
            pass
    return jobs.latest_job("anim_2d", pid) or {"state": "none"}
