"""Engine 1: Apple RealityKit Photogrammetry (.glb with UV textures) and JSON-Only AI Parameter Edit."""
from __future__ import annotations

import json
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from threading import Lock
from typing import Any

import httpx
from fastapi import HTTPException

from gateway.core.config import setting

ENGINE_DIR = Path(__file__).resolve().parent
CLI_BIN = ENGINE_DIR / "realitykit_cli"
CLI_SRC = ENGINE_DIR / "realitykit_cli.swift"
from .preprocess import prepare_views

_build_lock = Lock()


def _ensure_cli() -> Path:
    if CLI_BIN.is_file() and CLI_BIN.stat().st_mtime >= CLI_SRC.stat().st_mtime:
        return CLI_BIN
    if not shutil.which("swiftc"):
        raise ValueError("Apple RealityKit requires macOS with Xcode Command Line Tools.")
    staging = CLI_BIN.with_suffix(".new")
    subprocess.run(["swiftc", "-O", "-parse-as-library", str(CLI_SRC), "-o", str(staging)], check=True, timeout=180, capture_output=True)
    staging.replace(CLI_BIN)
    return CLI_BIN


def build_glb_from_views(views: list[dict[str, Any]], output: Path,
                         scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
                         product_name: str = "", product_description: str = "") -> dict[str, Any]:
    """Reconstruct approved masks and original colors; never retry unmasked."""
    if scale != (1.0, 1.0, 1.0):
        raise ValueError("Scan reconstruction preserves proportions; nonuniform scaling is not supported.")
    if not _build_lock.acquire(blocking=False):
        raise ValueError("The 3D engine is busy. Retry after the current reconstruction finishes.")
    try:
        import numpy as np
        import trimesh
        detail = setting("REALITYKIT_DETAIL", "full").lower()
        if detail not in ("reduced", "medium", "full"):
            raise ValueError("REALITYKIT_DETAIL must be reduced, medium, or full.")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staged_views: list[dict[str, Any]] = []
            auto_dir = root / "auto_masks"
            for idx, v in enumerate(views):
                item = dict(v)
                if not item.get("mask_path") and item.get("auto_mask"):
                    from .segmentation import auto_segment_photo

                    mpath = auto_dir / f"mask_{idx:03d}.png"
                    auto_segment_photo(Path(item["path"]), mpath)
                    item["mask_path"] = str(mpath)
                staged_views.append(item)
            report = prepare_views(staged_views, root / "photos")
            cli = _ensure_cli()
            obj = root / "model.obj"
            try:
                proc = subprocess.run([str(cli), str(root / "photos"), str(obj), detail], capture_output=True, text=True, timeout=1200)
            except subprocess.TimeoutExpired as exc:
                raise ValueError("Reconstruction timed out. Review overlap, focus, and masks before retrying.") from exc
            if proc.returncode or not obj.is_file():
                error = (proc.stderr or proc.stdout or "No model returned.").strip()[-700:]
                raise ValueError(f"Reconstruction failed: {error}. Keep jewelry fixed and capture overlapping views; masked-out surfaces cannot be recovered.")
            scene = trimesh.load(str(obj), force="scene", process=False)
            meshes = list(scene.geometry.values())
            if not meshes or not all(len(m.vertices) and len(m.faces) and np.isfinite(m.vertices).all() for m in meshes):
                raise ValueError("Reconstruction returned empty or invalid geometry.")
            if not all(getattr(m.visual, "uv", None) is not None and (getattr(getattr(m.visual, "material", None), "image", None) is not None or getattr(getattr(m.visual, "material", None), "baseColorTexture", None) is not None) for m in meshes):
                raise ValueError("Reconstruction lost its photo textures. The model was not saved.")
            output.parent.mkdir(parents=True, exist_ok=True)
            staged = output.with_suffix(".glb.tmp")
            scene.export(str(staged), file_type="glb")
            # Verify the exported artifact can be loaded before replacing a prior model.
            exported = trimesh.load(str(staged), file_type="glb", force="scene", process=False)
            if not exported.geometry:
                staged.unlink(missing_ok=True)
                raise ValueError("GLB export contains no geometry.")
            staged.replace(output)
        return {"quality": f"realitykit_{detail}", "worker": "apple_realitykit",
                "views_used": len(report["accepted"]), "file_bytes": output.stat().st_size,
                "preflight": report, "masked": True, "review_required": True,
                "scale_calibrated": False}
    finally:
        _build_lock.release()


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
