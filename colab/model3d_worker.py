"""Colab GPU Worker for Engine 1 (Hunyuan3D-2 Image-to-3D) matching Voxora /build contract."""
from __future__ import annotations

import base64
import io
import os
import secrets
import tempfile
import threading
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

app = FastAPI(title="Voxora Colab 3D Worker (Hunyuan3D-2)", version="1.0")
build_lock = threading.Lock()
_shape_pipe = None
_tex_pipe = None


class ViewIn(BaseModel):
    angle: str = "front"
    azimuth_deg: float | None = None
    elevation_deg: float | None = None
    data_base64: str


class BuildIn(BaseModel):
    views: list[ViewIn] = Field(min_length=1, max_length=49)


def _get_pipelines():
    global _shape_pipe, _tex_pipe
    if _shape_pipe is None:
        from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline  # type: ignore

        model_id = os.environ.get("HUNYUAN3D_MODEL", "tencent/Hunyuan3D-2mini")
        subfolder = os.environ.get("HUNYUAN3D_SUBFOLDER", "hunyuan3d-dit-v2-mini")
        _shape_pipe = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(model_id, subfolder=subfolder)
    if _tex_pipe is None and os.environ.get("HUNYUAN3D_TEXTURE", "1") == "1":
        try:
            from hy3dgen.texgen import Hunyuan3DPaintPipeline  # type: ignore

            _tex_pipe = Hunyuan3DPaintPipeline.from_pretrained("tencent/Hunyuan3D-2")
        except Exception:
            _tex_pipe = False
    return _shape_pipe, _tex_pipe


@app.get("/health")
def health():
    import torch  # type: ignore

    return {
        "ok": True,
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "model": os.environ.get("HUNYUAN3D_MODEL", "tencent/Hunyuan3D-2mini"),
    }


@app.post("/build")
def build_3d(body: BuildIn, authorization: str | None = Header(None)):
    token = os.environ.get("VOXORA_GPU_TOKEN", "")
    if token and (not authorization or not secrets.compare_digest(authorization, f"Bearer {token}")):
        raise HTTPException(401, "Invalid worker token.")

    # Prefer the 'front' view as primary hero image for Hunyuan3D-2
    hero = next((v for v in body.views if v.angle == "front"), body.views[0])
    raw = base64.b64decode(hero.data_base64, validate=True)
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    im.thumbnail((1024, 1024))

    try:
        from rembg import remove  # type: ignore

        im = remove(im)
    except Exception:
        pass

    if not build_lock.acquire(blocking=False):
        raise HTTPException(429, "3D GPU worker is busy. Retry shortly.")

    try:
        shape_pipe, tex_pipe = _get_pipelines()
        mesh = shape_pipe(image=im)[0]
        if tex_pipe and tex_pipe is not False:
            mesh = tex_pipe(mesh, image=im)

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "model.glb"
            mesh.export(str(out))
            return {"glb_base64": base64.b64encode(out.read_bytes()).decode("ascii")}
    finally:
        build_lock.release()
