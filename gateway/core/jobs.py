"""In-process dispatcher with 50% CPU-capped queue management and persistent job status."""
from __future__ import annotations

import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from typing import Any, Callable
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config import setting
from .db import db

_executors: dict[str, ThreadPoolExecutor] = {
    "model_3d": ThreadPoolExecutor(max_workers=1, thread_name_prefix="eng-3d"),
    "pixel_preview": ThreadPoolExecutor(max_workers=1, thread_name_prefix="eng-px"),
    "anim_2d": ThreadPoolExecutor(max_workers=1, thread_name_prefix="eng-2d"),
    "video_gen": ThreadPoolExecutor(max_workers=1, thread_name_prefix="eng-vid"),
}
_HEAVY_LOCK = Lock()
_LAST_PROC_STAT: tuple[int, int] | None = None


def max_cpu_pct() -> float:
    try:
        return max(20.0, min(95.0, float(setting("VOXORA_MAX_CPU_PCT", "50") or 50)))
    except ValueError:
        return 50.0


def cpu_usage_pct() -> float:
    """Measure live CPU utilization % (/proc/stat on Linux, loadavg fallback on macOS)."""
    global _LAST_PROC_STAT
    proc_stat = Path("/proc/stat")
    if proc_stat.is_file():
        try:
            parts = proc_stat.read_text(encoding="utf-8").splitlines()[0].split()[1:]
            nums = [int(x) for x in parts[:8]]
            idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
            total = sum(nums)
            prev = _LAST_PROC_STAT
            _LAST_PROC_STAT = (idle, total)
            if prev and total > prev[1]:
                d_total = total - prev[1]
                d_idle = idle - prev[0]
                return round(max(0.0, min(100.0, 100.0 * (1.0 - d_idle / d_total))), 1)
        except Exception:
            pass
    try:
        cores = max(1, os.cpu_count() or 1)
        load1 = os.getloadavg()[0]
        return round(max(0.0, min(100.0, (load1 / cores) * 100.0)), 1)
    except Exception:
        return 0.0


def _queue_position(job_id: UUID) -> int:
    try:
        with db() as c:
            row = c.execute(
                """SELECT count(*) FROM voxora_v2.jobs
                   WHERE state='queued' AND created_at <= (SELECT created_at FROM voxora_v2.jobs WHERE id=%s)""",
                (job_id,),
            ).fetchone()
        return max(1, int(row[0])) if row else 1
    except Exception:
        return 1


def _wait_for_cpu_headroom(job_id: UUID) -> None:
    limit = max_cpu_pct()
    while True:
        cpu = cpu_usage_pct()
        if cpu < limit:
            return
        pos = _queue_position(job_id)
        msg = (
            f"Our server is handling high demand right now (CPU {cpu:.0f}% / {limit:.0f}% limit). "
            f"Your request is safely queued at position #{pos} and will start automatically."
        )
        try:
            with db() as c:
                c.execute(
                    "UPDATE voxora_v2.jobs SET result=%s, updated_at=now() WHERE id=%s AND state='queued'",
                    (Jsonb({"queued": True, "position": pos, "cpu_pct": cpu, "max_cpu_pct": limit, "message": msg}), job_id),
                )
        except Exception:
            pass
        time.sleep(2.5)


def queue_overview() -> dict[str, Any]:
    cpu = cpu_usage_pct()
    limit = max_cpu_pct()
    queued = 0
    running = 0
    try:
        with db() as c:
            rows = c.execute(
                "SELECT state, count(*) FROM voxora_v2.jobs WHERE state IN ('queued','running') GROUP BY state"
            ).fetchall()
        for state, cnt in rows:
            if state == "queued":
                queued = int(cnt)
            elif state == "running":
                running = int(cnt)
    except Exception:
        pass
    throttled = cpu >= limit
    msg = (
        f"High server load ({cpu:.0f}% / {limit:.0f}% cap). New tasks are queued safely."
        if throttled
        else "Server capacity is healthy."
    )
    return {
        "cpu_pct": cpu,
        "max_cpu_pct": limit,
        "queued_jobs": queued,
        "running_jobs": running,
        "throttled": throttled,
        "message": msg,
    }


def enqueue(
    kind: str,
    ref_id: UUID,
    user_id: UUID,
    payload: dict[str, Any],
    runner: Callable[[UUID, dict[str, Any]], dict[str, Any]],
) -> UUID:
    if kind not in _executors:
        raise ValueError(f"Unknown engine job kind: {kind}")
    job_id = uuid4()
    with db() as c:
        c.execute(
            """INSERT INTO voxora_v2.jobs (id, kind, ref_id, user_id, state, payload)
               VALUES (%s, %s, %s, %s, 'queued', %s)""",
            (job_id, kind, ref_id, user_id, Jsonb(payload)),
        )

    def _fail(exc: Exception) -> None:
        with db() as c:
            c.execute(
                "UPDATE voxora_v2.jobs SET state='failed', error=%s, updated_at=now() WHERE id=%s",
                (str(exc)[:400], job_id),
            )
            if kind == "video_gen":
                c.execute(
                    "UPDATE voxora_v2.production_orders SET state='failed', issue=%s, updated_at=now() "
                    "WHERE project_id=%s AND state IN ('queued', 'rendering')",
                    (str(exc)[:300], ref_id),
                )

    def _run() -> None:
        try:
            with _HEAVY_LOCK:
                _wait_for_cpu_headroom(job_id)
                with db() as c:
                    c.execute(
                        "UPDATE voxora_v2.jobs SET state='running', updated_at=now() WHERE id=%s",
                        (job_id,),
                    )
                result = runner(job_id, payload)
            with db() as c:
                c.execute(
                    "UPDATE voxora_v2.jobs SET state='done', result=%s, error=NULL, updated_at=now() WHERE id=%s",
                    (Jsonb(result), job_id),
                )
        except Exception as exc:
            logging.exception("Engine job %s (%s) failed", job_id, kind)
            _fail(exc)

    try:
        _executors[kind].submit(_run)
    except Exception as exc:
        _fail(exc)
        raise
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
