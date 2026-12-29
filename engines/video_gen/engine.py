"""Engine 4: Video Generation Package Adapter (GridShare Serverless / GPU + Commercial Composer + Watermark)."""
from __future__ import annotations

import base64
import io
import json
from uuid import UUID
import shutil
import subprocess
import tempfile
from datetime import datetime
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


def _burn_watermark(source: Path, target: Path, user_id: str = "", email: str = "") -> None:
    """Burn parallel diagonal exam-style grey watermarks (UID, email, timestamp) across preview.mp4."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        badge = Path(tmp) / "watermark.png"
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        parts = ["VOXORA PREVIEW"]
        if user_id:
            parts.append(f"ID:{str(user_id)[:18]}")
        if email:
            parts.append(str(email).strip()[:42])
        parts.append(stamp)
        line = "   •   ".join(parts)

        tile = Image.new("RGBA", (1700, 1700), (0, 0, 0, 0))
        d = ImageDraw.Draw(tile)
        font = _load_font(20)
        bbox = d.textbbox((0, 0), line, font=font)
        tw = max(240, bbox[2] - bbox[0])
        step_x = tw + 80
        step_y = 140
        for row_idx, y in enumerate(range(40, 1660, step_y)):
            x_offset = -((row_idx % 2) * (step_x // 2))
            for x in range(x_offset, 1680, step_x):
                d.text((x + 1, y + 1), line, fill=(18, 22, 28, 45), font=font)
                d.text((x, y), line, fill=(185, 190, 198, 92), font=font)

        rotated = tile.rotate(32, resample=Image.Resampling.BICUBIC, expand=False)
        cx, cy = rotated.width // 2, rotated.height // 2
        img = rotated.crop((cx - 360, cy - 640, cx + 360, cy + 640))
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


def _draw_scene_overlay(overlay_path: Path, text: str, product_name: str, w: int, h: int) -> None:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    clean = text.strip().strip("'\"")[:68]
    if clean and clean.lower() not in ("none", "n/a", "null", "-"):
        font = _load_font(36)
        bbox = draw.textbbox((0, 0), clean, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        bx0 = max(36, (w - tw) // 2 - 34)
        by0 = int(h * 0.79) - 18
        bx1 = min(w - 36, (w + tw) // 2 + 34)
        by1 = by0 + th + 42
        # Soft outer shadow + frosted dark pill
        draw.rounded_rectangle((bx0 - 3, by0 + 4, bx1 + 3, by1 + 6), radius=20, fill=(0, 0, 0, 95))
        draw.rounded_rectangle((bx0, by0, bx1, by1), radius=18, fill=(15, 22, 40, 222), outline=(218, 165, 105, 235), width=2)
        draw.text(((w - tw) // 2, by0 + 18), clean, fill=(255, 249, 238, 255), font=font)
    elif product_name:
        f_sub = _load_font(22)
        tag = product_name.strip().upper()[:32]
        tb = draw.textbbox((0, 0), tag, font=f_sub)
        tw = tb[2] - tb[0]
        draw.text(((w - tw) // 2, int(h * 0.82)), tag, fill=(235, 195, 138, 210), font=f_sub)
    img.save(overlay_path)


def _compose_studio_frame(src: Path, dst: Path, scene: dict[str, Any], idx: int, total_scenes: int, product_name: str = "") -> None:
    """Place the product photo onto a warm candlelit studio backdrop with drop shadow, inner mat & progress bar."""
    from PIL import ImageFilter

    w, h = 900, 1600
    canvas = Image.new("RGB", (w, h), (16, 22, 38))
    draw = ImageDraw.Draw(canvas)

    for y in range(h):
        t = y / float(h)
        r = int(16 + t * 22)
        g = int(22 + t * 4)
        b = int(38 + t * 4)
        draw.line([(0, y), (w, y)], fill=(r, g, b))

    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((40, 220, w - 40, 1180), fill=(200, 138, 85, 65))
    gd.ellipse((150, 350, w - 150, 1050), fill=(253, 230, 138, 45))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=45))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), glow)

    card_w, card_h = 680, 780
    card_x, card_y = (w - card_w) // 2, 290

    # Soft blurred drop shadow behind showcase card
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (card_x - 8, card_y + 18, card_x + card_w + 8, card_y + card_h + 26),
        radius=38,
        fill=(0, 0, 0, 160),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=22))
    canvas = Image.alpha_composite(canvas, shadow).convert("RGB")

    with Image.open(src) as im:
        prod = ImageOps.exif_transpose(im).convert("RGB")
        prod = ImageOps.fit(prod, (card_w, card_h), method=Image.Resampling.LANCZOS)

    # Soft radial corner-vignette & warm luxury tone inside the card
    edge_vig = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    evd = ImageDraw.Draw(edge_vig)
    evd.rounded_rectangle((0, 0, card_w, card_h), radius=34, outline=(28, 20, 32, 130), width=42)
    edge_vig = edge_vig.filter(ImageFilter.GaussianBlur(radius=22))
    prod = Image.alpha_composite(prod.convert("RGBA"), edge_vig).convert("RGB")
    # Subtle warm studio grade on bright pixels
    warm_tint = Image.new("RGB", (card_w, card_h), (255, 246, 232))
    prod = Image.blend(prod, warm_tint, 0.06)

    mask = Image.new("L", (card_w, card_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, card_w, card_h), radius=34, fill=255)
    canvas.paste(prod, (card_x, card_y), mask)

    cdraw = ImageDraw.Draw(canvas)
    cdraw.rounded_rectangle((card_x - 2, card_y - 2, card_x + card_w + 2, card_y + card_h + 2), radius=36, outline=(218, 165, 105), width=4)
    cdraw.rounded_rectangle((card_x - 10, card_y - 10, card_x + card_w + 10, card_y + card_h + 10), radius=42, outline=(218, 165, 105), width=1)

    # Minimal Reel-style segmented progress bar at top + brand eyebrow
    bar_pad = 54
    seg_gap = 10
    seg_w = (w - bar_pad * 2 - seg_gap * max(0, total_scenes - 1)) // max(1, total_scenes)
    for s_i in range(total_scenes):
        sx0 = bar_pad + s_i * (seg_w + seg_gap)
        col = (218, 165, 105) if s_i <= idx else (62, 70, 92)
        cdraw.rounded_rectangle((sx0, 52, sx0 + seg_w, 59), radius=4, fill=col)

    if product_name:
        f_brand = _load_font(22)
        brand_txt = product_name.strip().upper()[:30]
        bb = cdraw.textbbox((0, 0), brand_txt, font=f_brand)
        bw = bb[2] - bb[0]
        cdraw.text(((w - bw) // 2, 86), brand_txt, fill=(225, 185, 128), font=f_brand)

    canvas.save(dst, format="JPEG", quality=94)


def _local_motion_generate(package: dict[str, Any], clean_target: Path) -> dict[str, Any]:
    """Render a 9:16 vertical commercial reel with studio framing, fade transitions, text overlays, and chord audio."""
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
    # Create a diagonal golden shimmer strip for animated light sweep across the card
    shimmer_path = clean_target.parent / "shimmer.png"
    sh_img = Image.new("RGBA", (220, h), (0, 0, 0, 0))
    sh_draw = ImageDraw.Draw(sh_img)
    sh_draw.polygon([(80, 0), (220, 0), (140, h), (0, h)], fill=(255, 244, 214, 42))
    sh_img.save(shimmer_path)

    clips: list[Path] = []
    total_secs = 0
    try:
        for i, scene in enumerate(scenes):
            secs = max(1, min(30, int(float(scene.get("seconds", 3)))))
            total_secs += secs
            frames = secs * 24
            src = photos[i % len(photos)]
            prep = work / f"src-{i:02d}.jpg"
            prod_name = str((package.get("product") or {}).get("name") or "")
            _compose_studio_frame(src, prep, scene, i, len(scenes), product_name=prod_name)

            overlay = work / f"txt-{i:02d}.png"
            _draw_scene_overlay(overlay, str(scene.get("on_screen_text") or ""), prod_name, w, h)

            clip = work / f"scene-{i:02d}.mp4"
            zoom_expr = "min(zoom+0.0014,1.12)" if i % 2 == 0 else "if(eq(on,1),1.10,max(1.0,zoom-0.0011))"
            fade_out_st = max(0.0, secs - 0.16)
            vf = (
                f"[0:v]zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps=24,"
                f"eq=contrast=1.05:saturation=1.10[bg];"
                f"[bg][2:v]overlay=x='-220+(t/{secs})*1160':y=0:shortest=1,"
                f"fade=t=in:st=0:d=0.16,fade=t=out:st={fade_out_st:.2f}:d=0.16[lit];"
                f"[lit][1:v]overlay=0:0:format=auto,format=yuv420p[out]"
            )
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-loop", "1", "-i", str(prep), "-i", str(overlay), "-loop", "1", "-i", str(shimmer_path),
                    "-filter_complex", vf, "-map", "[out]",
                    "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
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

        # Warm ambient A-major chord pad (A3 + C#4 + E4)
        tmp_out = clean_target.with_suffix(".tmp.mp4")
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(silent_out),
                "-f", "lavfi", "-t", str(total_secs), "-i", "sine=frequency=220:sample_rate=44100",
                "-f", "lavfi", "-t", str(total_secs), "-i", "sine=frequency=277.18:sample_rate=44100",
                "-f", "lavfi", "-t", str(total_secs), "-i", "sine=frequency=329.63:sample_rate=44100",
                "-filter_complex",
                f"[1:a][2:a][3:a]amix=inputs=3:normalize=0,lowpass=f=650,volume=0.04,"
                f"afade=t=in:st=0:d=1.2,afade=t=out:st={max(0, total_secs - 1.2):.2f}:d=1.2[aud]",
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
        shimmer_path.unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)


def _apply_recorded_audio(package: dict, video: Path) -> str:
    """Use only a locally provisioned project manifest, never filenames from a storyboard."""
    from .audio_mix import mix_storyboard

    board = package["storyboard"]
    if not any(scene.get("audio") for scene in board.get("scenes", [])):
        return "legacy"
    root = setting("VOXORA_AUDIO_ROOT")
    if not root:
        return "no_local_recordings"
    folder = Path(root) / str(UUID(str(package["project_id"])))
    manifest = folder / "assets.json"
    if not manifest.is_file():
        return "no_local_recordings"
    assets = {}
    for label, filename in json.loads(manifest.read_text()):
        source = (folder / filename).resolve()
        if not source.is_relative_to(folder.resolve()) or not source.is_file():
            raise ValueError("Invalid local audio asset")
        assets[tuple(label) if isinstance(label, list) else label] = source
    with tempfile.TemporaryDirectory(dir=video.parent) as tmp:
        track = Path(tmp) / "mix.m4a"
        mixed = Path(tmp) / "mixed.mp4"
        mix_storyboard(board, assets, track)
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-i", str(track),
                        "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", "-movflags",
                        "+faststart", str(mixed)], check=True, timeout=300)
        mixed.replace(video)
    return "mixed"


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
    info["audio_status"] = _apply_recorded_audio(package, clean_target)
    _burn_watermark(
        clean_target,
        preview_target,
        user_id=str(package.get("user_id") or ""),
        email=str(package.get("user_email") or ""),
    )
    return info
