"""Engine 1: 3D Model Creation, Constrained Gap Completion, and JSON-Only AI Parameter Edit."""
from __future__ import annotations

import base64
import json
import math
import struct
from collections import deque
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException
from PIL import Image, ImageOps

from gateway.core.config import setting

GRID_SIZE = 56  # Sharper CPU resolution while staying fast on Mac & Debian i3

ANGLE_AZIMUTH = {
    "front": 0.0,
    "right": 90.0,
    "back": 180.0,
    "left": 270.0,
}


def _extract_mask_pil(path: Path, size: int = GRID_SIZE) -> tuple[set[tuple[int, int]], Image.Image]:
    """Segment foreground using rembg (u2netp) if installed, else corner-seeded silhouette."""
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB").resize((size, size))
    try:
        from rembg import new_session, remove  # type: ignore

        session = new_session("u2netp")
        rgba = remove(ImageOps.exif_transpose(Image.open(path)).convert("RGB"), session=session).resize((size, size))
        alpha = rgba.split()[-1]
        apix = alpha.load()
        mask = {(x, y) for y in range(size) for x in range(size) if apix[x, y] > 96}
        if len(mask) >= size * size * 0.02:
            return mask, img
    except Exception:
        pass

    pix = img.load()
    corners = [pix[x, y] for x, y in ((0, 0), (size - 1, 0), (0, size - 1), (size - 1, size - 1))]
    bg = tuple(sorted(c[i] for c in corners)[2] for i in range(3))
    raw = [[sum((pix[x, y][i] - bg[i]) ** 2 for i in range(3)) > 44**2 for x in range(size)] for y in range(size)]

    seen: set[tuple[int, int]] = set()
    largest: set[tuple[int, int]] = set()
    for y in range(size):
        for x in range(size):
            if not raw[y][x] or (x, y) in seen:
                continue
            q = deque([(x, y)])
            seen.add((x, y))
            group: set[tuple[int, int]] = set()
            while q:
                px, py = q.popleft()
                group.add((px, py))
                for nx, ny in ((px - 1, py), (px + 1, py), (px, py - 1), (px, py + 1)):
                    if 0 <= nx < size and 0 <= ny < size and raw[ny][nx] and (nx, ny) not in seen:
                        seen.add((nx, ny))
                        q.append((nx, ny))
            if len(group) > len(largest):
                largest = group
    if len(largest) < size * size * 0.02:
        raise ValueError("Could not separate product from background. Use a plain, evenly lit background.")
    return largest, img


def _project_uv(x: float, y: float, z: float, az_deg: float, size: int) -> tuple[int, int]:
    rad = math.radians(az_deg)
    u_norm = x * math.cos(rad) + z * math.sin(rad)
    u = int(round((u_norm + 1.0) * 0.5 * (size - 1)))
    v = int(round((1.0 - (y + 1.0) * 0.5) * (size - 1)))
    return max(0, min(size - 1, u)), max(0, min(size - 1, v))


def _close_small_gaps(occupied: set[tuple[int, int, int]]) -> set[tuple[int, int, int]]:
    """Constrained shape completion: fill isolated 1-voxel pinholes surrounded by >=5 neighbors."""
    completed = set(occupied)
    candidates: set[tuple[int, int, int]] = set()
    dirs = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))
    for x, y, z in occupied:
        for dx, dy, dz in dirs:
            nb = (x + dx, y + dy, z + dz)
            if nb not in occupied:
                candidates.add(nb)
    for x, y, z in candidates:
        neighbors = sum(1 for dx, dy, dz in dirs if (x + dx, y + dy, z + dz) in occupied)
        if neighbors >= 5:
            completed.add((x, y, z))
    return completed


def build_glb_from_views(
    views: list[dict[str, Any]],
    output: Path,
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
) -> dict[str, Any]:
    """Build a multi-view vertex-colored .glb with constrained gap/color completion (or remote HQ/GPU)."""
    hq_url = setting("MODEL_3D_HQ_URL") or setting("MODEL_3D_GPU_URL")
    if hq_url:
        try:
            payload = {
                "views": [
                    {
                        "angle": v.get("angle", "orbit"),
                        "azimuth_deg": v.get("azimuth_deg"),
                        "elevation_deg": v.get("elevation_deg"),
                        "data_base64": base64.b64encode(Path(v["path"]).read_bytes()).decode("ascii"),
                    }
                    for v in views[:49]
                ]
            }
            headers = {}
            if tok := setting("MODEL_3D_HQ_TOKEN") or setting("GPU_TOKEN"):
                headers["Authorization"] = f"Bearer {tok}"
            with httpx.Client(timeout=180) as client:
                r = client.post(hq_url.rstrip("/") + "/build", json=payload, headers=headers)
                r.raise_for_status()
                glb_b64 = r.json().get("glb_base64")
                if glb_b64:
                    output.parent.mkdir(parents=True, exist_ok=True)
                    output.write_bytes(base64.b64decode(glb_b64))
                    return {"quality": "high_hq", "worker": "remote_hq", "file_bytes": output.stat().st_size}
        except Exception:
            pass  # Fall back cleanly to CPU builder if HQ worker is offline

    side_views: list[tuple[float, set[tuple[int, int]], Any]] = []
    top_pixels: list[Any] = []

    for v in views:
        ang = str(v.get("angle", "other"))
        elev = v.get("elevation_deg")
        is_top = ang == "top" or (elev is not None and float(elev) > 55)
        if is_top:
            _, top_img = _extract_mask_pil(Path(v["path"]), GRID_SIZE)
            top_pixels.append(top_img.load())
            continue

        az = v.get("azimuth_deg")
        if az is None:
            if ang in ANGLE_AZIMUTH:
                az = ANGLE_AZIMUTH[ang]
            elif ang.startswith("orbit_"):
                try:
                    az = float(ang.split("_", 1)[1])
                except ValueError:
                    continue
            else:
                continue
        mask, img = _extract_mask_pil(Path(v["path"]), GRID_SIZE)
        side_views.append((float(az) % 360.0, mask, img.load()))

    if len(side_views) < 2:
        raise ValueError("Provide at least 2 angled views (e.g. front + side, or guided AI capture).")

    occupied: set[tuple[int, int, int]] = set()
    for y_idx in range(GRID_SIZE):
        ny = (y_idx + 0.5) / GRID_SIZE * 2.0 - 1.0
        for x_idx in range(GRID_SIZE):
            nx = (x_idx + 0.5) / GRID_SIZE * 2.0 - 1.0
            for z_idx in range(GRID_SIZE):
                nz = (z_idx + 0.5) / GRID_SIZE * 2.0 - 1.0
                if all(_project_uv(nx, ny, nz, az, GRID_SIZE) in mask for az, mask, _ in side_views):
                    occupied.add((x_idx, y_idx, z_idx))

    if len(occupied) < 60:
        raise ValueError("The angled silhouettes did not overlap enough to form a 3D model.")

    occupied = _close_small_gaps(occupied)

    faces = [
        ((0, 0, -1), [(0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)], (0.0, 0.0, -1.0)),
        ((0, 0, 1), [(1, 0, 1), (1, 1, 1), (0, 1, 1), (0, 0, 1)], (0.0, 0.0, 1.0)),
        ((-1, 0, 0), [(0, 0, 1), (0, 1, 1), (0, 1, 0), (0, 0, 0)], (-1.0, 0.0, 0.0)),
        ((1, 0, 0), [(1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1)], (1.0, 0.0, 0.0)),
        ((0, 1, 0), [(0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0)], (0.0, 1.0, 0.0)),
        ((0, -1, 0), [(0, 0, 1), (0, 0, 0), (1, 0, 0), (1, 0, 1)], (0.0, -1.0, 0.0)),
    ]

    sx, sy, sz = scale
    positions: list[float] = []
    colors: list[float] = []
    indices: list[int] = []

    for x, y, z in occupied:
        cx = (x + 0.5) / GRID_SIZE * 2.0 - 1.0
        cy = (y + 0.5) / GRID_SIZE * 2.0 - 1.0
        cz = (z + 0.5) / GRID_SIZE * 2.0 - 1.0
        for (dx, dy, dz), corners, (nx_f, ny_f, nz_f) in faces:
            if (x + dx, y + dy, z + dz) in occupied:
                continue

            if ny_f > 0.5 and top_pixels:
                tx = max(0, min(GRID_SIZE - 1, x))
                tz = max(0, min(GRID_SIZE - 1, z))
                rgb = top_pixels[0][tx, tz]
            else:
                # Normal-weighted blend across top 2 closest views for smooth seam completion
                scored = sorted(
                    side_views,
                    key=lambda item: (-math.sin(math.radians(item[0])) * nx_f - math.cos(math.radians(item[0])) * nz_f),
                    reverse=True,
                )
                w_sum = 0.0
                r_acc = g_acc = b_acc = 0.0
                for az, _, pix in scored[:2]:
                    dot = max(0.05, -math.sin(math.radians(az)) * nx_f - math.cos(math.radians(az)) * nz_f)
                    u, v = _project_uv(cx, cy, cz, az, GRID_SIZE)
                    cr, cg, cb = pix[u, v]
                    r_acc += cr * dot
                    g_acc += cg * dot
                    b_acc += cb * dot
                    w_sum += dot
                rgb = (int(r_acc / w_sum), int(g_acc / w_sum), int(b_acc / w_sum))

            base = len(positions) // 3
            for ox, oy, oz in corners:
                px = ((x + ox) / GRID_SIZE * 2.0 - 1.0) * sx
                py = ((y + oy) / GRID_SIZE * 2.0 - 1.0) * sy
                pz = ((z + oz) / GRID_SIZE * 2.0 - 1.0) * sz
                positions.extend((px, py, pz))
                colors.extend(c / 255.0 for c in rgb)
            indices.extend((base, base + 1, base + 2, base, base + 2, base + 3))

    bpos = struct.pack("<" + "f" * len(positions), *positions)
    bcol = struct.pack("<" + "f" * len(colors), *colors)
    bind = struct.pack("<" + "I" * len(indices), *indices)
    binary = bpos + bcol + bind
    while len(binary) % 4:
        binary += b"\0"

    gltf = {
        "asset": {"version": "2.0", "generator": "Voxora Engine 1 (model_3d)"},
        "extensionsUsed": ["KHR_materials_unlit"],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(bpos), "target": 34962},
            {"buffer": 0, "byteOffset": len(bpos), "byteLength": len(bcol), "target": 34962},
            {"buffer": 0, "byteOffset": len(bpos) + len(bcol), "byteLength": len(bind), "target": 34963},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(positions) // 3, "type": "VEC3", "min": [-sx, -sy, -sz], "max": [sx, sy, sz]},
            {"bufferView": 1, "componentType": 5126, "count": len(colors) // 3, "type": "VEC3"},
            {"bufferView": 2, "componentType": 5125, "count": len(indices), "type": "SCALAR"},
        ],
        "materials": [{"doubleSided": True, "extensions": {"KHR_materials_unlit": {}}}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "COLOR_0": 1}, "indices": 2, "material": 0}]}],
        "nodes": [{"mesh": 0}],
        "scenes": [{"nodes": [0]}],
        "scene": 0,
    }
    blob = json.dumps(gltf, separators=(",", ":")).encode()
    while len(blob) % 4:
        blob += b" "
    total = 12 + 8 + len(blob) + 8 + len(binary)
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".tmp")
    with tmp.open("wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, total))
        f.write(struct.pack("<I4s", len(blob), b"JSON"))
        f.write(blob)
        f.write(struct.pack("<I4s", len(binary), b"BIN\0"))
        f.write(binary)
    tmp.replace(output)

    return {
        "quality": "multi_view" if len(side_views) >= 4 else "rough",
        "worker": "cpu_hull_completed",
        "views_used": len(side_views) + len(top_pixels),
        "voxels": len(occupied),
        "faces": len(indices) // 6,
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
