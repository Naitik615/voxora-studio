"""Voxora Serverless GPU Video Worker (port 8080) — Wan 2.1 AI Scenes + Real-Product Macro Composition."""
from __future__ import annotations

import base64
import io
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from threading import Lock
from typing import Any

import torch
from fastapi import FastAPI, Header, HTTPException
from PIL import Image, ImageDraw, ImageFont, ImageOps
from pydantic import BaseModel

app = FastAPI(title="Voxora Serverless Video Worker")

_PIPE = None
_PIPE_LOCK = Lock()
MODEL_ID = os.getenv("VIDEO_MODEL_ID", "Wan-AI/Wan2.1-T2V-1.3B-Diffusers")
WORKER_TOKEN = os.getenv("VOXORA_GPU_TOKEN", "")


def _check_auth(auth: str | None) -> None:
    if not WORKER_TOKEN:
        return
    if not auth or auth != f"Bearer {WORKER_TOKEN}":
        raise HTTPException(401, "Invalid worker token.")


def _get_pipeline():
    global _PIPE
    if _PIPE is not None:
        return _PIPE
    with _PIPE_LOCK:
        if _PIPE is not None:
            return _PIPE
        from diffusers import AutoencoderKLWan, WanPipeline  # type: ignore

        vae = AutoencoderKLWan.from_pretrained(MODEL_ID, subfolder="vae", torch_dtype=torch.float32)
        pipe = WanPipeline.from_pretrained(MODEL_ID, vae=vae, torch_dtype=torch.bfloat16)
        pipe.to("cuda")
        pipe.enable_attention_slicing()
        _PIPE = pipe
        return _PIPE


@app.get("/health")
def health():
    return {
        "ok": True,
        "cuda": torch.cuda.is_available(),
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu",
        "model": MODEL_ID,
    }


def _burn_text_overlay(clip_in: Path, clip_out: Path, text: str, w: int, h: int) -> None:
    if not text.strip():
        shutil.copyfile(clip_in, clip_out)
        return
    badge = clip_out.with_suffix(".png")
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 34)
    except Exception:
        font = ImageFont.load_default()
    clean = text.strip().strip("'\"")[:72]
    bbox = draw.textbbox((0, 0), clean, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    bx0 = max(24, (w - tw) // 2 - 24)
    by0 = int(h * 0.78) - 14
    bx1 = min(w - 24, (w + tw) // 2 + 24)
    by1 = by0 + th + 28
    draw.rounded_rectangle((bx0, by0, bx1, by1), radius=14, fill=(15, 23, 42, 175))
    draw.text(((w - tw) // 2, by0 + 14), clean, fill=(255, 248, 235, 255), font=font)
    img.save(badge)

    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(clip_in), "-i", str(badge),
            "-filter_complex", "[0:v][1:v]overlay=0:0:format=auto,format=yuv420p[out]",
            "-map", "[out]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            str(clip_out),
        ],
        check=True,
        timeout=120,
    )


def _render_real_photo_scene(photo_path: Path, out_clip: Path, seconds: int, w: int, h: int) -> None:
    """Animate real product photo with smooth studio push-in & warm color grade (zero hallucination)."""
    frames = max(24, seconds * 24)
    vf = (
        f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,"
        f"crop={w * 2}:{h * 2},"
        f"zoompan=z='min(zoom+0.0018,1.18)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps=24,"
        f"eq=contrast=1.05:saturation=1.12,format=yuv420p"
    )
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-loop", "1", "-i", str(photo_path), "-vf", vf,
            "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            str(out_clip),
        ],
        check=True,
        timeout=120,
    )


def _render_ai_scene(prompt: str, out_clip: Path, seconds: int, w: int, h: int) -> None:
    from diffusers.utils import export_to_video  # type: ignore

    pipe = _get_pipeline()
    num_frames = min(81, max(33, ((seconds * 16) // 4) * 4 + 1))
    gen_w, gen_h = (480, 832) if h > w else (640, 640)
    with torch.inference_mode():
        output = pipe(
            prompt=prompt,
            negative_prompt="blurry, distorted, low quality, text, watermark, ugly, deformed hands",
            height=gen_h,
            width=gen_w,
            num_frames=num_frames,
            num_inference_steps=28,
            guidance_scale=5.0,
        ).frames[0]

    raw_clip = out_clip.with_suffix(".raw.mp4")
    export_to_video(output, str(raw_clip), fps=16)
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(raw_clip),
            "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=24,format=yuv420p",
            "-t", str(seconds), "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            str(out_clip),
        ],
        check=True,
        timeout=120,
    )


def _generate_reel(payload: dict[str, Any]) -> dict[str, Any]:
    storyboard = payload.get("storyboard") or {}
    scenes = storyboard.get("scenes") or []
    photos_in = payload.get("photos") or []
    product = payload.get("product") or {}

    if not scenes:
        return {"ok": True, "echo": payload, "note": "No storyboard scenes provided."}

    # Vertical 9:16 Reels by default (720x1280)
    w, h = 720, 1280
    color_lighting = str(storyboard.get("color_lighting") or "warm 3200K candlelit luxury glow")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        photo_paths: list[Path] = []
        for idx, ph in enumerate(photos_in[:12]):
            b64 = ph.get("data_base64")
            if not b64:
                continue
            p = root / f"prod_{idx:02d}.jpg"
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(base64.b64decode(b64)))).convert("RGB")
            im.save(p, format="JPEG", quality=92)
            photo_paths.append(p)

        final_clips: list[Path] = []
        for i, sc in enumerate(scenes[:12]):
            secs = max(1, min(6, int(float(sc.get("seconds", 3)))))
            visual = str(sc.get("visual") or "")
            camera = str(sc.get("camera") or "")
            lighting = str(sc.get("lighting") or color_lighting)
            angle = str(sc.get("product_angle") or "").strip().lower()
            overlay = str(sc.get("on_screen_text") or "")

            base_clip = root / f"base_{i:02d}.mp4"
            is_product_macro = bool(photo_paths) and (
                (angle not in ("", "n/a", "none") and ("close-up" in angle or "macro" in angle or "hero" in angle))
                or ("macro" in camera.lower() and i in (2, 3, len(scenes) - 1))
            )

            if is_product_macro or not torch.cuda.is_available():
                src_photo = photo_paths[i % len(photo_paths)] if photo_paths else None
                if src_photo:
                    _render_real_photo_scene(src_photo, base_clip, secs, w, h)
                else:
                    subprocess.run(
                        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color=c=#131b2e:s={w}x{h}:d={secs}:r=24", "-c:v", "libx264", str(base_clip)],
                        check=True,
                    )
            else:
                prompt = f"Cinematic luxury commercial shot of {product.get('name', 'jewelry')}. {visual}. Camera: {camera}. Lighting: {lighting}. Photorealistic, 4k, film grain."
                _render_ai_scene(prompt, base_clip, secs, w, h)

            labeled_clip = root / f"clip_{i:02d}.mp4"
            _burn_text_overlay(base_clip, labeled_clip, overlay, w, h)
            final_clips.append(labeled_clip)

        listing = root / "concat.txt"
        listing.write_text("".join(f"file '{c}'\n" for c in final_clips))
        out_mp4 = root / "final.mp4"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(out_mp4)],
            check=True,
            timeout=120,
        )
        return {
            "video_base64": base64.b64encode(out_mp4.read_bytes()).decode("ascii"),
            "renderer": "wan21_hybrid_reel",
            "ai_generation": torch.cuda.is_available(),
            "scenes_rendered": len(final_clips),
        }


class InvokeBody(BaseModel):
    input: dict[str, Any] | None = None
    project_id: str | None = None
    product: dict[str, Any] | None = None
    storyboard: dict[str, Any] | None = None
    photos: list[dict[str, Any]] | None = None


@app.post("/run")
@app.post("/")
def run_endpoint(body: InvokeBody, authorization: str | None = Header(default=None)):
    _check_auth(authorization)
    payload = body.input if isinstance(body.input, dict) else body.model_dump(exclude_none=True)
    return _generate_reel(payload)
