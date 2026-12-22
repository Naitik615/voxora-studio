"""Colab GPU Worker receiving full Voxora Generation Package (product + photos + .glb + storyboard)."""
from __future__ import annotations

import base64
import io
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

app = FastAPI(title="Voxora Colab GPU Worker", version="3.0")
render_lock = threading.Lock()


class PhotoIn(BaseModel):
    angle: str = "front"
    azimuth_deg: float | None = None
    data_base64: str


class JobIn(BaseModel):
    project_id: str
    product: dict = Field(default_factory=dict)
    storyboard: dict
    photos: list[PhotoIn] = Field(min_length=1, max_length=16)
    model_glb_base64: str | None = None
    output: str = "mp4"


@app.get("/health")
def health():
    try:
        import torch  # type: ignore

        gpu = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    except ImportError:
        gpu = None
    return {"ok": True, "gpu_detected": gpu, "renderer": "local_photo_motion", "ai_generation": False, "uses_model_glb": False}


def render_video(job: JobIn, folder: Path) -> Path:
    """Replace with 3D-depth ControlNet + Reference I2V diffusion pipeline for AI footage."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg is not installed.")
    scenes = job.storyboard.get("scenes") or []
    if not scenes or len(scenes) > 12:
        raise ValueError("Storyboard must contain 1–12 scenes.")

    if job.model_glb_base64:
        (folder / "product.glb").write_bytes(base64.b64decode(job.model_glb_base64, validate=True))

    images: list[Path] = []
    for i, photo in enumerate(job.photos):
        raw = base64.b64decode(photo.data_base64, validate=True)
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
        im.thumbnail((1600, 1600))
        p = folder / f"photo-{i}.jpg"
        im.save(p, quality=90)
        images.append(p)

    clips: list[Path] = []
    for i, scene in enumerate(scenes):
        secs = max(1, min(30, int(float(scene.get("seconds", 3)))))
        frames = secs * 24
        clip = folder / f"scene-{i:02d}.mp4"
        vf = (
            f"scale=800:800:force_original_aspect_ratio=increase,crop=800:800,"
            f"zoompan=z='min(zoom+0.0018,1.16)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=720x720:fps=24,format=yuv420p"
        )
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-loop", "1", "-i", str(images[i % len(images)]), "-vf", vf, "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", str(clip)],
            check=True,
            timeout=max(90, secs * 12),
            capture_output=True,
        )
        clips.append(clip)

    listing = folder / "clips.txt"
    listing.write_text("".join(f"file '{c}'\n" for c in clips))
    out = folder / "result.mp4"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(out)],
        check=True,
        timeout=90,
        capture_output=True,
    )
    return out


@app.post("/generate")
def generate(job: JobIn, authorization: str | None = Header(None)):
    token = os.environ.get("VOXORA_GPU_TOKEN", "")
    if not token or not authorization or not secrets.compare_digest(authorization, f"Bearer {token}"):
        raise HTTPException(401, "Invalid worker token.")
    if job.output != "mp4":
        raise HTTPException(422, "Only mp4 is supported.")
    if not render_lock.acquire(blocking=False):
        raise HTTPException(429, "Worker is busy. Retry shortly.")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            res = render_video(job, Path(tmp))
            data = res.read_bytes()
            return {"video_base64": base64.b64encode(data).decode("ascii"), "renderer": "local_photo_motion", "ai_generation": False}
    finally:
        render_lock.release()
