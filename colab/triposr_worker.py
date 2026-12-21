"""Self-contained TripoSR GPU Worker with CLIPSeg hand/background filtering."""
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

app = FastAPI(title="Voxora TripoSR 3D Worker", version="1.1")
build_lock = threading.Lock()
device = "cuda" if torch.cuda.is_available() else "cpu"

model = TSR.from_pretrained("stabilityai/TripoSR", config_name="config.yaml", weight_name="model.ckpt")
model.renderer.set_chunk_size(8192)
model.to(device)

_clipseg_proc = None
_clipseg_model = None
try:
    from transformers import CLIPSegForImageSegmentation, CLIPSegProcessor

    _clipseg_proc = CLIPSegProcessor.from_pretrained("CIDAS/clipseg-rd64-refined")
    _clipseg_model = CLIPSegForImageSegmentation.from_pretrained("CIDAS/clipseg-rd64-refined").to(device)
except Exception:
    _clipseg_proc = None
    _clipseg_model = None


def _isolate_product(im: Image.Image, product_name: str, product_desc: str) -> Image.Image:
    """Remove background with rembg, fill interior gem/label holes, and suppress hands only if clearly present."""
    from scipy.ndimage import binary_fill_holes

    rgba = remove_background(im, None)
    arr = np.array(rgba)
    # Fill interior holes (shiny gems/labels inside the silhouette) so they don't turn gray/white
    alpha_mask = binary_fill_holes(arr[:, :, 3] > 80)
    arr[:, :, 3] = np.where(alpha_mask, np.maximum(arr[:, :, 3], 255), 0).astype(np.uint8)
    rgba = Image.fromarray(arr)

    if _clipseg_proc is None or _clipseg_model is None or not product_name.strip():
        return rgba

    try:
        target_prompt = f"{product_name.strip()} {product_desc.strip()[:60]}".strip()
        prompts = [target_prompt, "human hand, fingers, skin, arm"]
        inputs = _clipseg_proc(text=prompts, images=[im, im], padding="max_length", return_tensors="pt").to(device)
        with torch.no_grad():
            logits = _clipseg_model(**inputs).logits
            probs = torch.sigmoid(logits)
        prod_prob = torch.nn.functional.interpolate(
            probs[0].unsqueeze(0).unsqueeze(0), size=(im.height, im.width), mode="bilinear"
        )[0, 0].cpu().numpy()
        hand_prob = torch.nn.functional.interpolate(
            probs[1].unsqueeze(0).unsqueeze(0), size=(im.height, im.width), mode="bilinear"
        )[0, 0].cpu().numpy()

        hand_detected = int((hand_prob > 0.45).sum()) > im.width * im.height * 0.08
        if not hand_detected:
            return rgba
        keep_product = (prod_prob > 0.12) & (prod_prob >= hand_prob * 0.7)
        if int(keep_product.sum()) > im.width * im.height * 0.015:
            arr[:, :, 3] = np.where(keep_product, arr[:, :, 3], 0)
            return Image.fromarray(arr)
    except Exception:
        pass
    return rgba


class ViewIn(BaseModel):
    angle: str = "front"
    azimuth_deg: float | None = None
    elevation_deg: float | None = None
    data_base64: str


class BuildIn(BaseModel):
    product_name: str = ""
    product_description: str = ""
    views: list[ViewIn] = Field(min_length=1, max_length=49)


@app.get("/health")
def health():
    return {
        "ok": True,
        "device": device,
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "engine": "triposr",
        "hand_filter": _clipseg_model is not None,
    }


@app.post("/build")
def build_3d(body: BuildIn, authorization: str | None = Header(None)):
    token = os.environ.get("VOXORA_GPU_TOKEN", "")
    if token and (not authorization or not secrets.compare_digest(authorization, f"Bearer {token}")):
        raise HTTPException(401, "Invalid token.")

    hero = next((v for v in body.views if v.angle == "front"), body.views[0])
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(base64.b64decode(hero.data_base64, validate=True)))).convert("RGB")
    im.thumbnail((1024, 1024))
    im = _isolate_product(im, body.product_name, body.product_description)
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
