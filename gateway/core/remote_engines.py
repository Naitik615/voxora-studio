"""Bridge between Core Gateway and remote Mac Engine Node (or local in-process fallback)."""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import httpx

from gateway.core.config import setting, test_mode


def mac_engine_url() -> str:
    return setting("MAC_ENGINE_URL").rstrip("/")


def _execution_url() -> str:
    base = mac_engine_url()
    if not base and not test_mode():
        raise RuntimeError("MAC_ENGINE_URL is required in production; local engine execution is restricted to test mode.")
    return base


def _headers() -> dict[str, str]:
    tok = setting("ENGINE_TOKEN")
    return {"Authorization": f"Bearer {tok}"} if tok else {}


def run_build_3d(
    views: list[dict[str, Any]],
    output: Path,
    product_name: str = "",
    product_description: str = "",
) -> dict[str, Any]:
    base = _execution_url()
    if not base:
        from engines.model_3d.engine import build_glb_from_views

        return build_glb_from_views(views, output, product_name=product_name, product_description=product_description)

    payload = {
        "product_name": product_name,
        "product_description": product_description,
        "views": [
            {
                "angle": v.get("angle", "other"),
                "azimuth_deg": v.get("azimuth_deg"),
                "elevation_deg": v.get("elevation_deg"),
                "data_base64": base64.b64encode(Path(v["path"]).read_bytes()).decode("ascii"),
                "mask_base64": base64.b64encode(Path(v["mask_path"]).read_bytes()).decode("ascii") if v.get("mask_path") else None,
                "auto_mask": bool(v.get("auto_mask", False)) or not v.get("mask_path"),
            }
            for v in views
        ],
    }
    with httpx.Client(timeout=1500) as client:
        r = client.post(f"{base}/model_3d/build", json=payload, headers=_headers())
        if r.status_code >= 400:
            detail = r.json().get("detail") if "application/json" in r.headers.get("content-type", "") else r.text
            raise RuntimeError(detail or f"Mac Engine Server returned {r.status_code}")
        data = r.json()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(base64.b64decode(data["glb_base64"]))
    return data["info"]


def run_edit_3d(glb_path: Path, instruction: str) -> dict[str, Any]:
    base = _execution_url()
    if not base:
        from engines.model_3d.engine import apply_ai_edit

        return apply_ai_edit(glb_path, instruction)

    payload = {
        "glb_base64": base64.b64encode(glb_path.read_bytes()).decode("ascii"),
        "instruction": instruction,
    }
    with httpx.Client(timeout=90) as client:
        r = client.post(f"{base}/model_3d/edit", json=payload, headers=_headers())
        r.raise_for_status()
        data = r.json()
    glb_path.write_bytes(base64.b64decode(data["glb_base64"]))
    return data["info"]


def run_pixel_preview(storyboard: dict[str, Any], photos: list[str], target: Path, color_mode: str) -> dict[str, Any]:
    base = _execution_url()
    if not base:
        from engines.pixel_preview.engine import render_pixel_preview

        return render_pixel_preview(storyboard, photos, target, color_mode=color_mode)

    payload = {
        "storyboard": storyboard,
        "photos_base64": [base64.b64encode(Path(p).read_bytes()).decode("ascii") for p in photos[:12]],
        "color_mode": color_mode,
    }
    with httpx.Client(timeout=180) as client:
        r = client.post(f"{base}/pixel_preview/render", json=payload, headers=_headers())
        r.raise_for_status()
        data = r.json()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(base64.b64decode(data["mp4_base64"]))
    return data["info"]


def run_video_gen(package: dict[str, Any], clean_target: Path, preview_target: Path) -> dict[str, Any]:
    base = _execution_url()
    if not base:
        from engines.video_gen.engine import generate_video_package

        return generate_video_package(package, clean_target, preview_target)

    glb_b64 = None
    if package.get("model_glb_path") and Path(package["model_glb_path"]).is_file():
        glb_b64 = base64.b64encode(Path(package["model_glb_path"]).read_bytes()).decode("ascii")

    payload = {
        "project_id": package["project_id"],
        "generator": package.get("generator", "local_photo_motion"),
        "product": package.get("product", {}),
        "photos": [
            {
                "angle": p.get("angle", "front"),
                "azimuth_deg": p.get("azimuth_deg"),
                "data_base64": base64.b64encode(Path(p["path"]).read_bytes()).decode("ascii"),
            }
            for p in package["photos"][:16]
        ],
        "model_glb_base64": glb_b64,
        "storyboard": package["storyboard"],
    }
    with httpx.Client(timeout=660) as client:
        r = client.post(f"{base}/video_gen/render", json=payload, headers=_headers())
        r.raise_for_status()
        data = r.json()
    clean_target.parent.mkdir(parents=True, exist_ok=True)
    clean_target.write_bytes(base64.b64decode(data["final_base64"]))
    preview_target.parent.mkdir(parents=True, exist_ok=True)
    preview_target.write_bytes(base64.b64decode(data["preview_base64"]))
    return data["info"]


def run_segment(photo: Path, points: list[dict], target: Path) -> dict:
    base = _execution_url()
    if not base:
        from engines.model_3d.segmentation import segment_photo
        return segment_photo(photo, points, target)
    with httpx.Client(timeout=180) as client:
        response = client.post(f"{base}/model_3d/segment", headers=_headers(), json={
            "data_base64": base64.b64encode(photo.read_bytes()).decode("ascii"), "points": points})
        if response.status_code >= 400:
            detail = response.json().get("detail") if "application/json" in response.headers.get("content-type", "") else "Segmentation worker unavailable."
            raise RuntimeError(str(detail))
        result = response.json()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(base64.b64decode(result["mask_base64"], validate=True))
    return result["info"]


def run_procedural(specification: dict, target: Path) -> dict:
    base = _execution_url()
    if not base:
        from gateway.core.procedural_spec import ProceduralSpec
        from engines.model_3d.procedural import generate_procedural
        return generate_procedural(ProceduralSpec.model_validate(specification), target)
    with httpx.Client(timeout=120) as client:
        response = client.post(f'{base}/model_3d/procedural', headers=_headers(), json=specification)
        response.raise_for_status()
        result = response.json()
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix('.tmp.glb')
    staged.write_bytes(base64.b64decode(result['glb_base64'], validate=True))
    staged.replace(target)
    return result['info']


def run_parametric_3d(spec: dict[str, Any], target: Path) -> dict[str, Any]:
    base = _execution_url()
    if not base:
        from engines.model_3d.parametric import build_parametric_glb
        return build_parametric_glb(spec, target)
    with httpx.Client(timeout=120) as client:
        response = client.post(f"{base}/model_3d/parametric", headers=_headers(), json={"spec": spec})
        response.raise_for_status()
        result = response.json()
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp.glb")
    staged.write_bytes(base64.b64decode(result["glb_base64"], validate=True))
    staged.replace(target)
    return result["info"]


def run_anim_2d(
    storyboard: dict[str, Any],
    product_name: str = "",
    on_progress: Any = None,
    load_scene: Any = None,
    save_scene: Any = None,
) -> list[dict[str, Any]]:
    base = _execution_url()
    if not base:
        from engines.storyboard_chat.engine import build_2d_animation_plan

        return build_2d_animation_plan(storyboard, product_name, on_progress=on_progress)

    from concurrent.futures import ThreadPoolExecutor
    from threading import Lock

    scenes = (storyboard.get("scenes") or [])[:12]
    total = len(scenes)
    if not total:
        raise RuntimeError("Storyboard has no scenes.")
    results: list[dict[str, Any] | None] = [None] * total
    done_lock = Lock()
    done_count = 0
    if on_progress:
        on_progress(0, total, "Checking saved scenes & connecting to Mac Engine...")

    def _call_scene(idx: int) -> None:
        nonlocal done_count
        cached_frame = load_scene(idx) if load_scene else None
        if isinstance(cached_frame, dict) and cached_frame.get("svg_markup"):
            frame = cached_frame
        else:
            with httpx.Client(timeout=180) as client:
                r = client.post(
                    f"{base}/anim_2d/build_scene",
                    headers=_headers(),
                    json={"storyboard": storyboard, "product_name": product_name, "scene_index": idx},
                )
                if r.status_code >= 400:
                    detail = r.json().get("detail") if "application/json" in r.headers.get("content-type", "") else r.text
                    raise RuntimeError(detail or f"Mac Engine Server returned {r.status_code}")
                frame = r.json()["frame"]
            if save_scene:
                save_scene(idx, frame)
        results[idx] = frame
        if on_progress:
            with done_lock:
                done_count += 1
                on_progress(done_count, total, str(frame.get("title") or f"Scene {idx + 1}"))

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(_call_scene, range(total)))
    return [r for r in results if r is not None]
