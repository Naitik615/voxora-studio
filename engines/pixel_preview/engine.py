"""Engine 3: Low-Res Storyboard Composition Preview (B&W for standard, Warm Color for premium)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def _draw_hud_overlay(overlay_path: Path, scene: dict, idx: int, secs: int, color_mode: str, w: int, h: int) -> None:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()

    # Top scene tag
    draw.rounded_rectangle((16, 16, w - 16, 70), radius=10, fill=(15, 23, 42, 185))
    title = f"{idx + 1}. {str(scene.get('title', 'Scene'))[:32]} ({secs}s)"
    cam = f"CAM: {str(scene.get('camera', ''))[:38]}"
    accent = (245, 158, 11, 255) if color_mode == "color" else (226, 232, 240, 255)
    draw.text((28, 26), title, fill=accent, font=font)
    draw.text((28, 46), cam, fill=(203, 213, 225, 255), font=font)

    # Bottom on-screen text / preview badge
    overlay = str(scene.get("on_screen_text") or "").strip().strip("'\"")
    if overlay.lower() in ("none", "n/a", "null", "-"):
        overlay = ""
    draw.rounded_rectangle((16, h - 86, w - 16, h - 18), radius=10, fill=(15, 23, 42, 195))
    draw.text((28, h - 72), overlay[:44] if overlay else "[Storyboard Preview]", fill=(255, 255, 255, 255), font=font)
    draw.text((28, h - 46), "VOXORA LOW-RES PREVIEW", fill=(148, 163, 184, 255), font=font)
    img.save(overlay_path)


def render_pixel_preview(
    storyboard: dict,
    photos: list[str],
    target: Path,
    color_mode: str = "bw",
) -> dict:
    scenes = storyboard.get("scenes") or []
    if not scenes or not photos:
        raise ValueError("Storyboard and product photos are required for preview.")
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg is not installed.")

    w, h = 450, 800
    target = target.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    work = target.parent / f"px-work-{target.stem}"
    work.mkdir(parents=True, exist_ok=True)

    clips: list[Path] = []
    try:
        for i, scene in enumerate(scenes):
            secs = max(1, min(30, int(float(scene.get("seconds", 3)))))
            frames = secs * 16
            src = Path(photos[i % len(photos)]).resolve()
            prep = work / f"src-{i:02d}.jpg"
            with Image.open(src) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                if color_mode == "bw":
                    im = im.convert("L").convert("RGB")
                im.save(prep, format="JPEG", quality=88)

            hud = work / f"hud-{i:02d}.png"
            _draw_hud_overlay(hud, scene, i, secs, color_mode, w, h)

            clip_path = work / f"clip-{i:02d}.mp4"
            vf = (
                f"[0:v]scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},"
                f"zoompan=z='min(zoom+0.002,1.14)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps=16[bg];"
                f"[bg][1:v]overlay=0:0:format=auto,format=yuv420p[out]"
            )
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-loop", "1", "-i", str(prep), "-i", str(hud),
                    "-filter_complex", vf, "-map", "[out]",
                    "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                    str(clip_path),
                ],
                check=True,
                timeout=max(60, secs * 8),
                capture_output=True,
            )
            clips.append(clip_path)

        listing = work / "clips.txt"
        listing.write_text("".join(f"file '{c}'\n" for c in clips))
        tmp_out = target.with_suffix(".tmp.mp4")
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(tmp_out)],
            check=True,
            timeout=90,
            capture_output=True,
        )
        tmp_out.replace(target)
        return {
            "color_mode": color_mode,
            "seconds": sum(max(1, min(30, int(float(s.get("seconds", 3))))) for s in scenes),
            "bytes": target.stat().st_size,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)
