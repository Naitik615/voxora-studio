"""Engine 4: Video Generation Package Adapter (GPU/Colab + Local Fallback + Low-Level Watermark)."""
from __future__ import annotations

import base64
import io
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageOps

from gateway.core.config import setting, test_mode


def _burn_watermark(source: Path, target: Path) -> None:
    """Burn a persistent watermark across the unpaid review preview; keep final.mp4 private."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        badge = Path(tmp) / "watermark.png"
        img = Image.new("RGBA", (720, 720), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((85, 315, 635, 405), radius=14, fill=(0, 0, 0, 155))
        d.text((155, 348), "VOXORA  •  UNPAID PREVIEW", fill=(255, 255, 255, 240))
        img.save(badge)

        tmp_out = target.with_suffix(".tmp.mp4")
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(source), "-i", str(badge),
                "-filter_complex",
                "[0:v]scale=720:720:force_original_aspect_ratio=decrease,pad=720:720:(ow-iw)/2:(oh-ih)/2[base];"
                "[base][1:v]overlay=0:0:format=auto,format=yuv420p[out]",
                "-map", "[out]", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "25", "-c:a", "aac",
                str(tmp_out),
            ],
            check=True,
            timeout=600,
            capture_output=True,
        )
        tmp_out.replace(target)


def _gpu_generate(package: dict[str, Any], clean_target: Path) -> dict[str, Any]:
    url = setting("GPU_URL")
    token = setting("GPU_TOKEN")
    if not url or not token:
        raise RuntimeError("GPU_URL and GPU_TOKEN must be configured for GPU rendering.")
    if not url.startswith("https://") and not (test_mode() and url.startswith("http://127.0.0.1:")):
        raise RuntimeError("GPU_URL must use HTTPS.")

    encoded_photos = []
    for item in package["photos"][:8]:
        with Image.open(item["path"]) as src:
            im = ImageOps.exif_transpose(src).convert("RGB")
            im.thumbnail((1600, 1600))
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=84)
        encoded_photos.append(
            {
                "angle": item.get("angle", "front"),
                "azimuth_deg": item.get("azimuth_deg"),
                "data_base64": base64.b64encode(buf.getvalue()).decode("ascii"),
            }
        )

    glb_b64 = None
    if package.get("model_glb_path") and Path(package["model_glb_path"]).is_file():
        glb_b64 = base64.b64encode(Path(package["model_glb_path"]).read_bytes()).decode("ascii")

    payload = {
        "project_id": package["project_id"],
        "product": package["product"],
        "storyboard": package["storyboard"],
        "photos": encoded_photos,
        "model_glb_base64": glb_b64,
        "output": "mp4",
    }
    with httpx.Client(timeout=600) as client:
        r = client.post(url, headers={"Authorization": f"Bearer {token}"}, json=payload)
        r.raise_for_status()
        result = r.json()
        encoded = result.get("video_base64")
    if not isinstance(encoded, str):
        raise RuntimeError("GPU worker did not return video_base64.")
    data = base64.b64decode(encoded, validate=True)
    clean_target.parent.mkdir(parents=True, exist_ok=True)
    clean_target.write_bytes(data)
    subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name", "-of", "default=noprint_wrappers=1", str(clean_target)],
        check=True,
        timeout=30,
        capture_output=True,
    )
    return {"kind": result.get("renderer") or "remote_video", "ai_generation": result.get("ai_generation") is True, "bytes": len(data)}


def _local_motion_generate(package: dict[str, Any], clean_target: Path) -> dict[str, Any]:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg is not installed.")
    scenes = (package.get("storyboard") or {}).get("scenes") or []
    photos = [Path(p["path"]).resolve() for p in package.get("photos") or []]
    if not scenes or not photos:
        raise ValueError("Storyboard and photos are required.")

    clean_target.parent.mkdir(parents=True, exist_ok=True)
    work = clean_target.parent / "vid-work"
    work.mkdir(exist_ok=True)
    clips: list[Path] = []
    try:
        for i, scene in enumerate(scenes):
            secs = max(1, min(30, int(float(scene.get("seconds", 3)))))
            frames = secs * 24
            src = photos[i % len(photos)]
            clip = work / f"scene-{i:02d}.mp4"
            vf = (
                f"scale=800:800:force_original_aspect_ratio=increase,crop=800:800,"
                f"zoompan=z='min(zoom+0.0015,1.16)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=720x720:fps=24,format=yuv420p"
            )
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-loop", "1", "-i", str(src), "-vf", vf,
                    "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
                    str(clip),
                ],
                check=True,
                timeout=max(60, secs * 8),
                capture_output=True,
            )
            clips.append(clip)

        listing = work / "clips.txt"
        listing.write_text("".join(f"file '{c}'\n" for c in clips))
        tmp_out = clean_target.with_suffix(".tmp.mp4")
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(tmp_out)],
            check=True,
            timeout=90,
            capture_output=True,
        )
        tmp_out.replace(clean_target)
        return {
            "kind": "local_photo_motion",
            "seconds": sum(max(1, min(30, int(float(s.get("seconds", 3))))) for s in scenes),
            "bytes": clean_target.stat().st_size,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


def generate_video_package(package: dict[str, Any], clean_target: Path, preview_target: Path) -> dict[str, Any]:
    if package.get("generator") == "gpu_worker":
        try:
            info = _gpu_generate(package, clean_target)
        except Exception:
            if not test_mode():
                raise
            info = _local_motion_generate(package, clean_target)
            info["gpu_fallback"] = True
    else:
        info = _local_motion_generate(package, clean_target)
    _burn_watermark(clean_target, preview_target)
    return info
