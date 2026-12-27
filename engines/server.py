"""Standalone Mac Engine Node (model_3d, pixel_preview, video_gen) over HTTP."""
from __future__ import annotations

import base64
import secrets
import tempfile
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from engines.model_3d.engine import apply_ai_edit, build_glb_from_views
from engines.pixel_preview.engine import render_pixel_preview
from engines.video_gen.engine import generate_video_package
from gateway.core.config import setting
from gateway.core.capabilities import local_capabilities

app = FastAPI(title="Voxora Mac Engine Node", version="3.0.0")


def require_token(authorization: str | None = Header(None)) -> None:
    expected = setting("ENGINE_TOKEN")
    if not expected:
        return
    if not authorization or not secrets.compare_digest(authorization, f"Bearer {expected}"):
        raise HTTPException(401, "Invalid ENGINE_TOKEN.")


class ViewPayload(BaseModel):
    angle: str = "other"
    azimuth_deg: float | None = None
    elevation_deg: float | None = None
    data_base64: str
    mask_base64: str | None = None
    auto_mask: bool = False


class Build3DIn(BaseModel):
    product_name: str = ""
    product_description: str = ""
    views: list[ViewPayload] = Field(min_length=12, max_length=80)


class Edit3DIn(BaseModel):
    glb_base64: str
    instruction: str = Field(min_length=2, max_length=500)


class PixelPreviewIn(BaseModel):
    storyboard: dict[str, Any]
    photos_base64: list[str] = Field(min_length=1, max_length=12)
    color_mode: str = "bw"


class VideoPhotoIn(BaseModel):
    angle: str = "front"
    azimuth_deg: float | None = None
    data_base64: str


class VideoGenIn(BaseModel):
    project_id: str
    generator: str = "local_photo_motion"
    product: dict[str, Any] = Field(default_factory=dict)
    photos: list[VideoPhotoIn] = Field(min_length=1, max_length=16)
    model_glb_base64: str | None = None
    storyboard: dict[str, Any]


@app.get("/health")
def health():
    return {
        "ok": True,
        "node": "mac_engine_server",
        "engines": ["model_3d", "pixel_preview", "anim_2d", "video_gen"],
        "model_3d_backend": "apple_realitykit",
        **local_capabilities(),
        "gpu_video_configured": bool(setting("GPU_URL") and setting("GPU_TOKEN")),
        "ai_generation_verified": False,
    }


@app.post("/model_3d/build", dependencies=[Depends(require_token)])
def api_build_3d(body: Build3DIn):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        views = []
        for i, v in enumerate(body.views):
            p = root / f"view-{i:02d}.jpg"
            p.write_bytes(base64.b64decode(v.data_base64, validate=True))
            item: dict[str, Any] = {
                "angle": v.angle,
                "azimuth_deg": v.azimuth_deg,
                "elevation_deg": v.elevation_deg,
                "path": str(p),
            }
            if v.mask_base64:
                mask = root / f"mask-{i:02d}.png"
                mask.write_bytes(base64.b64decode(v.mask_base64, validate=True))
                item["mask_path"] = str(mask)
            else:
                item["auto_mask"] = True
            views.append(item)
        out = root / "model.glb"
        try:
            info = build_glb_from_views(
                views,
                out,
                product_name=body.product_name,
                product_description=body.product_description,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"info": info, "glb_base64": base64.b64encode(out.read_bytes()).decode("ascii")}


class MaskPoint(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    label: Literal[0, 1]


class SegmentIn(BaseModel):
    data_base64: str
    points: list[MaskPoint] = Field(min_length=1, max_length=64)


@app.post("/model_3d/segment", dependencies=[Depends(require_token)])
def api_segment(body: SegmentIn):
    from engines.model_3d.segmentation import segment_photo
    with tempfile.TemporaryDirectory() as tmp:
        photo, mask = Path(tmp) / "photo.png", Path(tmp) / "mask.png"
        try:
            photo.write_bytes(base64.b64decode(body.data_base64, validate=True))
            info = segment_photo(photo, [p.model_dump() for p in body.points], mask)
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from exc
        return {"mask_base64": base64.b64encode(mask.read_bytes()).decode("ascii"), "info": info}


@app.post("/model_3d/edit", dependencies=[Depends(require_token)])
def api_edit_3d(body: Edit3DIn):
    with tempfile.TemporaryDirectory() as tmp:
        glb_path = Path(tmp) / "model.glb"
        glb_path.write_bytes(base64.b64decode(body.glb_base64))
        info = apply_ai_edit(glb_path, body.instruction)
        return {"info": info, "glb_base64": base64.b64encode(glb_path.read_bytes()).decode("ascii")}


@app.post("/pixel_preview/render", dependencies=[Depends(require_token)])
def api_pixel_preview(body: PixelPreviewIn):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        photos = []
        for i, b64 in enumerate(body.photos_base64):
            p = root / f"photo-{i:02d}.jpg"
            p.write_bytes(base64.b64decode(b64))
            photos.append(str(p))
        out = root / "preview.mp4"
        info = render_pixel_preview(body.storyboard, photos, out, color_mode=body.color_mode)
        return {"info": info, "mp4_base64": base64.b64encode(out.read_bytes()).decode("ascii")}


@app.post("/video_gen/render", dependencies=[Depends(require_token)])
def api_video_gen(body: VideoGenIn):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        photos = []
        for i, item in enumerate(body.photos):
            p = root / f"photo-{i:02d}.jpg"
            p.write_bytes(base64.b64decode(item.data_base64))
            photos.append({"angle": item.angle, "azimuth_deg": item.azimuth_deg, "path": str(p)})
        glb_path = None
        if body.model_glb_base64:
            glb_path = root / "model.glb"
            glb_path.write_bytes(base64.b64decode(body.model_glb_base64))

        package = {
            "project_id": body.project_id,
            "generator": body.generator,
            "product": body.product,
            "photos": photos,
            "model_glb_path": str(glb_path) if glb_path else None,
            "storyboard": body.storyboard,
        }
        clean_out = root / "final.mp4"
        preview_out = root / "preview.mp4"
        info = generate_video_package(package, clean_out, preview_out)
        return {
            "info": info,
            "final_base64": base64.b64encode(clean_out.read_bytes()).decode("ascii"),
            "preview_base64": base64.b64encode(preview_out.read_bytes()).decode("ascii"),
        }


from gateway.core.procedural_spec import ProceduralSpec


@app.post('/model_3d/procedural', dependencies=[Depends(require_token)])
def api_procedural(body: ProceduralSpec):
    from engines.model_3d.procedural import generate_procedural
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / 'model.glb'
        info = generate_procedural(body, target)
        return {'info': info, 'glb_base64': base64.b64encode(target.read_bytes()).decode('ascii')}


class ParametricIn(BaseModel):
    spec: dict[str, Any]


class Anim2DSceneIn(BaseModel):
    storyboard: dict[str, Any]
    product_name: str = ""
    scene_index: int = Field(ge=0, le=11)


@app.post("/anim_2d/build_scene", dependencies=[Depends(require_token)])
def api_anim_2d_scene(body: Anim2DSceneIn):
    from engines.storyboard_chat.engine import build_2d_animation_scene

    frame = build_2d_animation_scene(body.storyboard, body.product_name, body.scene_index)
    return {"frame": frame}


@app.post('/model_3d/parametric', dependencies=[Depends(require_token)])
def api_parametric(body: ParametricIn):
    from engines.model_3d.parametric import build_parametric_glb
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / 'model.glb'
        info = build_parametric_glb(body.spec, target)
        return {'info': info, 'glb_base64': base64.b64encode(target.read_bytes()).decode('ascii')}
