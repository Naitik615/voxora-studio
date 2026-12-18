"""Persistent Postgres-backed async job dispatcher for isolated engines."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .db import db

_executors: dict[str, ThreadPoolExecutor] = {
    "model_3d": ThreadPoolExecutor(max_workers=2, thread_name_prefix="eng-3d"),
    "pixel_preview": ThreadPoolExecutor(max_workers=2, thread_name_prefix="eng-px"),
    "video_gen": ThreadPoolExecutor(max_workers=1, thread_name_prefix="eng-vid"),
}


def enqueue(
    kind: str,
    ref_id: UUID,
    user_id: UUID,
    payload: dict[str, Any],
    runner: Callable[[UUID, dict[str, Any]], dict[str, Any]],
) -> UUID:
    job_id = uuid4()
    with db() as c:
        c.execute(
            """INSERT INTO voxora_v2.jobs (id, kind, ref_id, user_id, state, payload)
               VALUES (%s, %s, %s, %s, 'queued', %s)""",
            (job_id, kind, ref_id, user_id, Jsonb(payload)),
        )

    def _run() -> None:
        with db() as c:
            c.execute(
                "UPDATE voxora_v2.jobs SET state='running', updated_at=now() WHERE id=%s",
                (job_id,),
            )
        try:
            result = runner(job_id, payload)
            with db() as c:
                c.execute(
                    "UPDATE voxora_v2.jobs SET state='done', result=%s, error=NULL, updated_at=now() WHERE id=%s",
                    (Jsonb(result), job_id),
                )
        except Exception as exc:
            logging.exception("Engine job %s (%s) failed", job_id, kind)
            with db() as c:
                c.execute(
                    "UPDATE voxora_v2.jobs SET state='failed', error=%s, updated_at=now() WHERE id=%s",
                    (str(exc)[:400], job_id),
                )

    pool = _executors.get(kind) or _executors["model_3d"]
    pool.submit(_run)
    return job_id


def latest_job(kind: str, ref_id: UUID) -> dict[str, Any] | None:
    with db() as c:
        row = c.execute(
            """SELECT id, state, result, error, created_at, updated_at
               FROM voxora_v2.jobs
               WHERE kind=%s AND ref_id=%s
               ORDER BY created_at DESC LIMIT 1""",
            (kind, ref_id),
        ).fetchone()
    if not row:
        return None
    return {
        "id": str(row[0]),
        "state": row[1],
        "result": row[2],
        "error": row[3],
        "created_at": row[4].isoformat(),
        "updated_at": row[5].isoformat(),
    }
