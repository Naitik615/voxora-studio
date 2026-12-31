"""Single Mac worker. Keep requests short across the gateway tunnel."""

import secrets
from threading import Lock, Thread, Timer

from fastapi import APIRouter, HTTPException

from .automatic import Upload, run_build

router = APIRouter(prefix="/model_3d/isolated")
_lock = Lock()
_results = {}


def _expire(key):
    with _lock:
        _results.pop(key, None)


def _run(key, body):
    try:
        data = run_build(body, studio=True)
        data["info"].pop("mask", None)
        result = {"state": "done", **data}
    except HTTPException as exc:
        result = {"state": "failed", "error": str(exc.detail)[:250]}
    except Exception:
        result = {
            "state": "failed",
            "error": "Isolated build failed. No model was published.",
        }
    with _lock:
        _results[key] = result
    timer = Timer(300, _expire, args=(key,))
    timer.daemon = True
    timer.start()


@router.post("", status_code=202)
def submit(body: Upload):
    key = secrets.token_hex(20)
    with _lock:
        if len(_results) >= 4 or any(
            v["state"] == "running" for v in _results.values()
        ):
            raise HTTPException(
                429, "3D worker busy. Try again when the current build finishes."
            )
        _results[key] = {"state": "running"}
    request = body.model_copy(
        update={
            "isolated": True,
            "refinement_passes": body.refinement_passes
            if body.refinement_passes is not None
            else 2,
        }
    )
    try:
        Thread(target=_run, args=(key, request), daemon=True).start()
    except Exception:
        _expire(key)
        raise
    return {"id": key}


@router.get("/{key}")
def poll(key: str):
    with _lock:
        if key not in _results:
            raise HTTPException(404, "Build expired or Mac restarted.")
        return _results[key]


@router.delete("/{key}")
def release(key: str):
    with _lock:
        if key in _results and _results[key]["state"] != "running":
            _results.pop(key)
    return {"ok": True}
