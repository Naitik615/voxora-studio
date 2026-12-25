"""Engine 4: Video Generation Package Adapter (GridShare Serverless / GPU + Commercial Composer + Watermark)."""
from __future__ import annotations

import base64
import io
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageFont, ImageOps

from gateway.core.config import setting, test_mode


def _load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for path in (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ):
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default(size=size)


def _burn_watermark(source: Path, target: Path) -> None:
    """Burn a persistent watermark across the unpaid review preview; keep final.mp4 private."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        badge = Path(tmp) / "watermark.png"
        img = Image.new("RGBA", (720, 1280), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((70, 585, 650, 695), radius=16, fill=(0, 0, 0, 165))
        font = _load_font(30)
        bbox = d.textbbox((0, 0), "VOXORA  •  UNPAID PREVIEW", font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        d.text(((720 - tw) // 2, 640 - th // 2 - 4), "VOXORA  •  UNPAID PREVIEW", fill=(255, 255, 255, 240), font=font)
        img.save(badge)

        tmp_out = target.with_suffix(".tmp.mp4")
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(source), "-i", str(badge),
                "-filter_complex",
                "[0:v]scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2[base];"
                "[base][1:v]overlay=0:0:format=auto,format=yuv420p[out]",
                "-map", "[out]", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-c:a", "aac",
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
    if not url.startswith("https://") and not url.startswith("http://127.0.0.1:"):
        raise RuntimeError("GPU_URL must use HTTPS (or 127.0.0.1 SSH tunnel).")

    encoded_photos = []
    for item in package["photos"][:12]:
        with Image.open(item["path"]) as src:
            im = ImageOps.exif_transpose(src).convert("RGB")
            im.thumbnail((1600, 1600))
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=86)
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

    core_payload = {
        "project_id": package["project_id"],
        "product": package["product"],
        "storyboard": package["storyboard"],
        "photos": encoded_photos,
        "model_glb_base64": glb_b64,
        "output": "mp4",
    }
    # Wrap in {"input": ...} for GridShare Serverless invoke endpoints, or send flat for direct workers
    payload = {"input": core_payload} if "gridshare" in url.lower() else core_payload

    with httpx.Client(timeout=600) as client:
        r = client.post(url, headers={"Authorization": f"Bearer {token}"}, json=payload)
        r.raise_for_status()
        body = r.json()
        result = body.get("output") if isinstance(body.get("output"), dict) else body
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
    return {
        "kind": result.get("renderer") or "remote_video",
        "ai_generation": result.get("ai_generation") is True,
        "bytes": len(data),
    }


def _draw_scene_overlay(overlay_path: Path, text: str, w: int, h: int) -> None:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    clean = text.strip().strip("'\"")[:72]
    if clean and clean.lower() not in ("none", "n/a", "null", "-"):
        draw = ImageDraw.Draw(img)
        font = _load_font(34)
        bbox = draw.textbbox((0, 0), clean, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        bx0 = max(32, (w - tw) // 2 - 30)
        by0 = int(h * 0.78) - 18
        bx1 = min(w - 32, (w + tw) // 2 + 30)
        by1 = by0 + th + 38
        draw.rounded_rectangle((bx0, by0, bx1, by1), radius=18, fill=(19, 27, 46, 205), outline=(200, 138, 85, 255), width=2)
        draw.text(((w - tw) // 2, by0 + 16), clean, fill=(255, 248, 235, 255), font=font)
    img.save(overlay_path)


def _local_motion_generate(package: dict[str, Any], clean_target: Path) -> dict[str, Any]:
    """Render a 9:16 vertical commercial reel from real product photos, text overlays, and subtle ambient audio."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg is not installed.")
    scenes = (package.get("storyboard") or {}).get("scenes") or []
    photos = [Path(p["path"]).resolve() for p in package.get("photos") or []]
    if not scenes or not photos:
        raise ValueError("Storyboard and photos are required.")

    w, h = 720, 1280
    clean_target.parent.mkdir(parents=True, exist_ok=True)
    work = clean_target.parent / "vid-work"
    work.mkdir(exist_ok=True)
    clips: list[Path] = []
    total_secs = 0
    try:
        for i, scene in enumerate(scenes):
            secs = max(1, min(30, int(float(scene.get("seconds", 3)))))
            total_secs += secs
            frames = secs * 24
            src = photos[i % len(photos)]
            prep = work / f"src-{i:02d}.jpg"
            with Image.open(src) as im:
                ImageOps.exif_transpose(im).convert("RGB").save(prep, format="JPEG", quality=92)

            overlay = work / f"txt-{i:02d}.png"
            _draw_scene_overlay(overlay, str(scene.get("on_screen_text") or ""), w, h)

            clip = work / f"scene-{i:02d}.mp4"
            # Alternate subtle zoom-in and gentle pan across scenes for dynamic reel pacing
            zoom_expr = "min(zoom+0.0015,1.16)" if i % 2 == 0 else "if(eq(on,1),1.14,max(1.0,zoom-0.0012))"
            vf = (
                f"[0:v]scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},"
                f"zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps=24,"
                f"eq=contrast=1.05:saturation=1.10[bg];"
                f"[bg][1:v]overlay=0:0:format=auto,format=yuv420p[out]"
            )
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-loop", "1", "-i", str(prep), "-i", str(overlay),
                    "-filter_complex", vf, "-map", "[out]",
                    "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                    str(clip),
                ],
                check=True,
                timeout=max(60, secs * 8),
                capture_output=True,
            )
            clips.append(clip)

        listing = work / "clips.txt"
        listing.write_text("".join(f"file '{c}'\n" for c in clips))
        silent_out = work / "silent.mp4"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(silent_out)],
            check=True,
            timeout=90,
            capture_output=True,
        )

        # Add subtle warm ambient pad so output has a clean AAC audio track
        tmp_out = clean_target.with_suffix(".tmp.mp4")
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(silent_out),
                "-f", "lavfi", "-t", str(total_secs), "-i", "sine=frequency=220:sample_rate=44100",
                "-filter_complex", f"[1:a]volume=0.04,afade=t=in:st=0:d=1,afade=t=out:st={max(0, total_secs - 1)}:d=1[aud]",
                "-map", "0:v", "-map", "[aud]", "-c:v", "copy", "-c:a", "aac", "-shortest",
                str(tmp_out),
            ],
            check=True,
            timeout=90,
            capture_output=True,
        )
        tmp_out.replace(clean_target)
        return {
            "kind": "local_photo_motion",
            "ai_generation": False,
            "seconds": total_secs,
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
