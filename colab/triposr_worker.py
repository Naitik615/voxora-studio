"""Self-contained TripoSR GPU Worker for RTX 4000 Ada / GridShare / Colab."""
from __future__ import annotations

import base64
import io
import os
import secrets
import sys
import tempfile
import threading
from pathlib import Path

import numpy as np
import torch
from fastapi import FastAPI, Header, HTTPException
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

TRIPOSR_DIR = Path(os.environ.get("TRIPOSR_DIR", "/workspace/TripoSR"))
if str(TRIPOSR_DIR) not in sys.path:
    sys.path.insert(0, str(TRIPOSR_DIR))

from tsr.system import TSR  # type: ignore  # noqa: E402
from tsr.utils import remove_background, resize_foreground  # type: ignore  # noqa: E402

app = FastAPI(title="Voxora TripoSR 3D Worker", version="1.0")
build_lock = threading.Lock()

model = TSR.from_pretrained("stabilityai/TripoSR", config_name="config.yaml", weight_name="model.ckpt")
model.renderer.set_chunk_size(8192)
device = "cuda" if torch.cuda.is_available() else "cpu"
model.to(device)


class ViewIn(BaseModel):
    angle: str = "front"
    azimuth_deg: float | None = None
    elevation_deg: float | None = None
    data_base64: str


class BuildIn(BaseModel):
    views: list[ViewIn] = Field(min_length=1, max_length=49)


@app.get("/health")
def health():
    return {
        "ok": True,
        "device": device,
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "engine": "triposr",
    }


@app.post("/build")
def build_3d(body: BuildIn, authorization: str | None = Header(None)):
    token = os.environ.get("VOXORA_GPU_TOKEN", "")
    if token and (not authorization or not secrets.compare_digest(authorization, f"Bearer {token}")):
        raise HTTPException(401, "Invalid worker token.")

    hero = next((v for v in body.views if v.angle == "front"), body.views[0])
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(base64.b64decode(hero.data_base64, validate=True)))).convert("RGB")
    im.thumbnail((1024, 1024))
    im = remove_background(im, None)
    im = resize_foreground(im, 0.85)
    arr = np.array(im).astype(np.float32) / 255.0
    rgb = arr[:, :, :3] * arr[:, :, 3:4] + (1.0 - arr[:, :, 3:4]) * 0.5
    prep = Image.fromarray((rgb * 255.0).astype(np.uint8))

    if not build_lock.acquire(blocking=False):
        raise HTTPException(429, "3D GPU worker is busy. Retry shortly.")

    try:
        with torch.no_grad():
            scene_codes = model([prep], device=device)
            meshes = model.extract_mesh(scene_codes, has_vertex_color=True, resolution=256)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "model.glb"
            meshes[0].export(str(out))
            return {"glb_base64": base64.b64encode(out.read_bytes()).decode("ascii")}
    finally:
        build_lock.release()
