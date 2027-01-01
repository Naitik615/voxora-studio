"""Standalone Mac Engine Node (model_3d, pixel_preview, video_gen) over HTTP."""
from __future__ import annotations

import base64
import secrets
import tempfile
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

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
        "engines": ["pixel_preview", "anim_2d", "video_gen"],
        "model_3d_backend": "admin_crafted",
        **local_capabilities(),
        "gpu_video_configured": bool(setting("GPU_URL") and setting("GPU_TOKEN")),
        "ai_generation_verified": False,
    }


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


class Anim2DSceneIn(BaseModel):
    storyboard: dict[str, Any]
    product_name: str = ""
    scene_index: int = Field(ge=0, le=11)


@app.post("/anim_2d/build_scene", dependencies=[Depends(require_token)])
def api_anim_2d_scene(body: Anim2DSceneIn):
    from engines.storyboard_chat.engine import build_2d_animation_scene

    frame = build_2d_animation_scene(body.storyboard, body.product_name, body.scene_index)
    return {"frame": frame}
