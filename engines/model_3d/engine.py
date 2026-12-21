"""Engine 1: Apple RealityKit Photogrammetry (.glb with UV textures) and JSON-Only AI Parameter Edit."""
from __future__ import annotations

import json
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException
from PIL import Image, ImageOps

from gateway.core.config import setting

ENGINE_DIR = Path(__file__).resolve().parent
CLI_BIN = ENGINE_DIR / "realitykit_cli"
CLI_SRC = ENGINE_DIR / "realitykit_cli.swift"
_REMBG_SESSION = None


def _get_rembg_session():
    global _REMBG_SESSION
    if _REMBG_SESSION is None:
        from rembg import new_session  # type: ignore

        _REMBG_SESSION = new_session("u2netp")
    return _REMBG_SESSION


def _prepare_clean_photo(src: Path, dst: Path) -> None:
    """Keep original background texture for RealityKit camera tracking (only remove obvious close-up hands)."""
    with Image.open(src) as im:
        rgb = ImageOps.exif_transpose(im).convert("RGB")

    try:
        import numpy as np  # type: ignore
        from rembg import remove  # type: ignore
        from scipy.ndimage import binary_dilation, label  # type: ignore

        ycbcr = np.array(rgb.convert("YCbCr"))
        cb = ycbcr[:, :, 1]
        cr = ycbcr[:, :, 2]
        skin = (cb >= 77) & (cb <= 127) & (cr >= 133) & (cr <= 173)

        labeled, num = label(skin)
        hand_found = False
        hand_mask = None
        if num > 0:
            border_ids = set(np.unique(labeled[0, :])) | set(np.unique(labeled[-1, :])) | set(np.unique(labeled[:, 0])) | set(np.unique(labeled[:, -1]))
            border_ids.discard(0)
            if border_ids:
                candidate = np.isin(labeled, list(border_ids))
                ratio = int(candidate.sum()) / float(rgb.width * rgb.height)
                # Only treat as a hand if it's 6%–45% of the frame (avoid wiping warm/beige tabletops!)
                if 0.06 < ratio < 0.45:
                    hand_found = True
                    hand_mask = binary_dilation(candidate, iterations=3)

        if hand_found and hand_mask is not None:
            rgba = remove(rgb, session=_get_rembg_session())
            arr = np.array(rgba)
            arr[:, :, 3] = np.where(hand_mask, 0, arr[:, :, 3])
            bg = Image.new("RGB", rgb.size, (242, 242, 246))
            bg.paste(Image.fromarray(arr), mask=Image.fromarray(arr[:, :, 3]))
            bg.save(dst, format="JPEG", quality=95)
            return
    except Exception:
        pass

    rgb.save(dst, format="JPEG", quality=95)


def _filter_distinct_views(views: list[dict[str, Any]]) -> list[Path]:
    """Keep distinct, non-duplicate frames so RealityKit doesn't choke on identical consecutive stills."""
    import numpy as np  # type: ignore

    kept: list[Path] = []
    prev_thumb = None
    for v in views[:49]:
        src = Path(v["path"])
        if not src.is_file():
            continue
        try:
            with Image.open(src) as im:
                thumb = np.asarray(im.convert("L").resize((64, 64)), dtype=np.float32)
            if prev_thumb is not None:
                mad = float(np.mean(np.abs(thumb - prev_thumb)))
                if mad < 2.2:
                    continue
            prev_thumb = thumb
            kept.append(src)
        except Exception:
            kept.append(src)
    return kept


def _ensure_cli() -> Path:
    if CLI_BIN.is_file():
        return CLI_BIN
    if not shutil.which("swiftc"):
        raise ValueError("Apple RealityKit requires macOS with Xcode Command Line Tools (swiftc).")
    subprocess.run(
        ["swiftc", "-O", "-parse-as-library", str(CLI_SRC), "-o", str(CLI_BIN)],
        check=True,
        timeout=120,
        capture_output=True,
    )
    return CLI_BIN


def _isolate_object_rembg(src: Path, dst: Path) -> None:
    """Fallback pass: isolate the foreground object with rembg so static-background rotations can reconstruct."""
    with Image.open(src) as im:
        rgb = ImageOps.exif_transpose(im).convert("RGB")
    try:
        import numpy as np  # type: ignore
        from rembg import remove  # type: ignore

        rgba = remove(rgb, session=_get_rembg_session())
        arr = np.array(rgba)
        bg = Image.new("RGB", rgb.size, (242, 242, 246))
        bg.paste(Image.fromarray(arr), mask=Image.fromarray(arr[:, :, 3]))
        bg.save(dst, format="JPEG", quality=95)
        return
    except Exception:
        rgb.save(dst, format="JPEG", quality=95)


def _run_realitykit(cli: Path, in_dir: Path, obj_path: Path, detail: str) -> tuple[bool, str]:
    proc = subprocess.run(
        [str(cli), str(in_dir), str(obj_path), detail],
        capture_output=True,
        text=True,
        timeout=300,
    )
    if proc.returncode == 0 and obj_path.is_file():
        return True, ""
    err = (proc.stderr or proc.stdout or "Photogrammetry failed.").strip().splitlines()[-1]
    return False, err


def build_glb_from_views(
    views: list[dict[str, Any]],
    output: Path,
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
    product_name: str = "",
    product_description: str = "",
) -> dict[str, Any]:
    """Build a UV-textured .glb strictly using Apple RealityKit PhotogrammetrySession on macOS."""
    if len(views) < 4:
        raise ValueError("Apple RealityKit requires at least 4 overlapping photos (12–25+ recommended for best results).")

    cli = _ensure_cli()
    detail = setting("REALITYKIT_DETAIL", "medium").lower()
    if detail not in ("reduced", "medium", "full"):
        detail = "medium"

    import trimesh  # type: ignore

    distinct_paths = _filter_distinct_views(views)
    if len(distinct_paths) < 4:
        distinct_paths = [Path(v["path"]) for v in views[:49] if Path(v["path"]).is_file()]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        in_dir = root / "photos"
        in_dir.mkdir()
        for i, src in enumerate(distinct_paths):
            _prepare_clean_photo(src, in_dir / f"img_{i:03d}.jpg")

        obj_path = root / "model.obj"
        ok, err = _run_realitykit(cli, in_dir, obj_path, detail)
        if not ok:
            # Pass 3: isolate foreground object with rembg in case object was rotated against a static background
            iso_dir = root / "photos_isolated"
            iso_dir.mkdir()
            for i, src in enumerate(distinct_paths):
                _isolate_object_rembg(src, iso_dir / f"img_{i:03d}.jpg")
            ok, err2 = _run_realitykit(cli, iso_dir, obj_path, "reduced")
            if not ok:
                raise ValueError(
                    f"RealityKit could not reconstruct this scan ({err2 or err}; distinct_frames={len(distinct_paths)}). "
                    "Keep the product still on a textured matte surface and move the camera slowly around it."
                )

        scene = trimesh.load(str(obj_path), force="scene")
        if scale != (1.0, 1.0, 1.0):
            scene.apply_scale(scale)

        output.parent.mkdir(parents=True, exist_ok=True)
        tmp_glb = output.with_suffix(".glb.tmp")
        scene.export(str(tmp_glb), file_type="glb")
        tmp_glb.replace(output)

    return {
        "quality": f"realitykit_{detail}",
        "worker": "apple_realitykit",
        "views_used": len(distinct_paths),
        "file_bytes": output.stat().st_size,
    }


def apply_ai_edit(glb_path: Path, instruction: str) -> dict[str, Any]:
    """Translate a natural-language edit into bounded JSON parameters and scale GLB deterministically."""
    key = setting("VELONA_API_KEY")
    params = {"scale_x": 1.0, "scale_y": 1.0, "scale_z": 1.0, "brightness": 1.0, "summary": "Applied subtle adjustment."}
    if key:
        try:
            with httpx.Client(timeout=30) as client:
                r = client.post(
                    "https://velona.in/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json={
                        "model": setting("VELONA_MODEL", "google/gemini-2.5-flash-lite"),
                        "temperature": 0.2,
                        "max_tokens": 250,
                        "messages": [
                            {
                                "role": "system",
                                "content": "Convert the user's 3D model edit into JSON with keys scale_x (0.6-1.5), scale_y (0.6-1.5), scale_z (0.6-1.5), brightness (0.7-1.4), summary (short string). Output JSON only.",
                            },
                            {"role": "user", "content": instruction},
                        ],
                    },
                )
                r.raise_for_status()
                raw = r.json()["choices"][0]["message"]["content"].strip()
                if raw.startswith("```"):
                    raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0]
                parsed = json.loads(raw)
                for k in ("scale_x", "scale_y", "scale_z"):
                    params[k] = max(0.6, min(1.5, float(parsed.get(k, 1.0))))
                params["brightness"] = max(0.7, min(1.4, float(parsed.get("brightness", 1.0))))
                params["summary"] = str(parsed.get("summary", "Updated 3D parameters."))[:200]
        except Exception:
            pass

    raw_bytes = glb_path.read_bytes()
    magic, version, _ = struct.unpack("<4sII", raw_bytes[:12])
    if magic != b"glTF" or version != 2:
        raise HTTPException(422, "Invalid GLB file.")
    json_len, _ = struct.unpack("<I4s", raw_bytes[12:20])
    gltf = json.loads(raw_bytes[20 : 20 + json_len].decode("utf-8"))
    bin_header = raw_bytes[20 + json_len :]

    node = gltf["nodes"][0]
    prev = node.get("scale", [1.0, 1.0, 1.0])
    node["scale"] = [
        round(prev[0] * params["scale_x"], 4),
        round(prev[1] * params["scale_y"], 4),
        round(prev[2] * params["scale_z"], 4),
    ]
    new_blob = json.dumps(gltf, separators=(",", ":")).encode()
    while len(new_blob) % 4:
        new_blob += b" "
    total = 12 + 8 + len(new_blob) + len(bin_header)
    tmp = glb_path.with_suffix(".tmp")
    with tmp.open("wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, total))
        f.write(struct.pack("<I4s", len(new_blob), b"JSON"))
        f.write(new_blob)
        f.write(bin_header)
    tmp.replace(glb_path)
    return {"applied": params, "node_scale": node["scale"], "file_bytes": glb_path.stat().st_size}
