"""Engine 3: Deterministic Pixel-Style Storyboard Preview (B&W for standard, Colored for premium)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw


def render_pixel_preview(
    storyboard: dict,
    photos: list[str],
    target: Path,
    color_mode: str = "bw",
) -> dict:
    scenes = storyboard.get("scenes") or []
    if not scenes or not photos:
        raise ValueError("Storyboard and product photos are required for pixel preview.")
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg is not installed.")

    target = target.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    work = target.parent / f"px-work-{target.stem}"
    work.mkdir(parents=True, exist_ok=True)

    clips: list[Path] = []
    try:
        for i, scene in enumerate(scenes):
            secs = max(1, min(30, int(float(scene.get("seconds", 3)))))
            frames = secs * 12
            src = Path(photos[i % len(photos)]).resolve()

            # Create crisp pixel-art frame (downscale to 48x48, upscale nearest-neighbor) + HUD text
            with Image.open(src) as im:
                im = im.convert("RGB")
                small = im.resize((48, 48), Image.Resampling.BILINEAR)
                if color_mode == "bw":
                    small = small.convert("L").convert("RGB")
                pixel_img = small.resize((480, 480), Image.Resampling.NEAREST)

            canvas = Image.new("RGB", (640, 480), (18, 17, 26) if color_mode == "color" else (16, 16, 16))
            canvas.paste(pixel_img, (80, 0))
            draw = ImageDraw.Draw(canvas)
            draw.rectangle((0, 0, 640, 52), fill=(15, 14, 22))
            draw.rectangle((0, 420, 640, 480), fill=(15, 14, 22))
            title = f"{i+1}. {str(scene.get('title', 'Scene'))[:38]} ({secs}s)"
            cam = f"CAM: {str(scene.get('camera', ''))[:44]}"
            text = str(scene.get("on_screen_text", ""))[:50]
            accent = (146, 118, 255) if color_mode == "color" else (225, 225, 225)
            draw.text((16, 10), title, fill=accent)
            draw.text((16, 30), cam, fill=(185, 182, 200))
            draw.text((16, 442), text or "[Pixel Storyboard Preview]", fill=(255, 255, 255))

            frame_path = work / f"frame-{i:02d}.png"
            canvas.save(frame_path)
            clip_path = work / f"clip-{i:02d}.mp4"
            vf = f"zoompan=z='min(zoom+0.002,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=640x480:fps=12,format=yuv420p"
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-loop", "1", "-i", str(frame_path), "-vf", vf,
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
