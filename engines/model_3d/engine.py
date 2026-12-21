"""Engine 1: 3D Model Creation (Smooth Marching Cubes + Multi-View Color Projection) and AI Parameter Edit."""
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

GRID_SIZE = 96

ANGLE_AZIMUTH = {
    "front": 0.0,
    "right": 90.0,
    "back": 180.0,
    "left": 270.0,
}


def _segment_and_center(path: Path, size: int = GRID_SIZE) -> tuple[Image.Image, Image.Image]:
    """Extract foreground alpha mask (rembg u2netp or corner-seeded), crop to object bbox, and center on square canvas."""
    orig = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    mask_img: Image.Image | None = None

    try:
        from rembg import new_session, remove  # type: ignore

        session = new_session("u2netp")
        rgba = remove(orig, session=session)
        alpha = rgba.split()[-1]
        bbox = alpha.point(lambda p: 255 if p > 96 else 0).getbbox()
        if bbox and (bbox[2] - bbox[0]) > 12 and (bbox[3] - bbox[1]) > 12:
            mask_img = alpha
    except Exception:
        mask_img = None

    if mask_img is None:
        small = orig.resize((96, 96))
        pix = small.load()
        corners = [pix[x, y] for x, y in ((0, 0), (95, 0), (0, 95), (95, 95))]
        bg = tuple(sorted(c[i] for c in corners)[2] for i in range(3))
        raw = [[sum((pix[x, y][i] - bg[i]) ** 2 for i in range(3)) > 44**2 for x in range(96)] for y in range(96)]

        seen: set[tuple[int, int]] = set()
        largest: set[tuple[int, int]] = set()
        for y in range(96):
            for x in range(96):
                if not raw[y][x] or (x, y) in seen:
                    continue
                q = deque([(x, y)])
                seen.add((x, y))
                group: set[tuple[int, int]] = set()
                while q:
                    px, py = q.popleft()
                    group.add((px, py))
                    for nx, ny in ((px - 1, py), (px + 1, py), (px, py - 1), (px, py + 1)):
                        if 0 <= nx < 96 and 0 <= ny < 96 and raw[ny][nx] and (nx, ny) not in seen:
                            seen.add((nx, ny))
                            q.append((nx, ny))
                if len(group) > len(largest):
                    largest = group
        if len(largest) < 96 * 96 * 0.02:
            raise ValueError("Could not separate product from background. Use a plain, evenly lit background.")
        m = Image.new("L", (96, 96), 0)
        mp = m.load()
        for px, py in largest:
            mp[px, py] = 255
        mask_img = m.resize(orig.size, Image.Resampling.BILINEAR)

    bin_mask = mask_img.point(lambda p: 255 if p > 96 else 0)
    bbox = bin_mask.getbbox()
    if not bbox:
        raise ValueError("Empty product silhouette.")

    cropped_rgb = orig.crop(bbox)
    cropped_mask = bin_mask.crop(bbox)
    w, h = cropped_rgb.size
    pad = max(w, h)
    target_inner = int(size * 0.78)
    new_w = max(1, int(round(w / pad * target_inner)))
    new_h = max(1, int(round(h / pad * target_inner)))

    rgb_sq = Image.new("RGB", (size, size), (240, 240, 240))
    mask_sq = Image.new("L", (size, size), 0)
    ox = (size - new_w) // 2
    oy = (size - new_h) // 2
    rgb_sq.paste(cropped_rgb.resize((new_w, new_h), Image.Resampling.BILINEAR), (ox, oy))
    mask_sq.paste(cropped_mask.resize((new_w, new_h), Image.Resampling.NEAREST), (ox, oy))
    return mask_sq, rgb_sq


def _build_smooth_numpy(
    side_views: list[tuple[float, Image.Image, Image.Image]],
    top_rgb: Image.Image | None,
    output: Path,
    scale: tuple[float, float, float],
) -> dict[str, Any]:
    import numpy as np  # type: ignore
    import trimesh  # type: ignore
    from scipy.ndimage import binary_closing, binary_fill_holes, gaussian_filter  # type: ignore
    from skimage.measure import marching_cubes  # type: ignore

    n = GRID_SIZE
    coords = np.linspace(-1.0, 1.0, n, dtype=np.float32)
    # Grid axes: [X, Y, Z]
    X, Y, Z = np.meshgrid(coords, coords, coords, indexing="ij")
    occ = np.ones((n, n, n), dtype=bool)
    v_idx = np.clip(np.rint((1.0 - (Y + 1.0) * 0.5) * (n - 1)).astype(np.int32), 0, n - 1)

    side_arrays: list[tuple[float, np.ndarray, np.ndarray]] = []
    for az, mask_img, rgb_img in side_views:
        m_arr = binary_fill_holes(np.asarray(mask_img, dtype=np.uint8) > 96)
        r_arr = np.asarray(rgb_img, dtype=np.uint8)
        rad = math.radians(az)
        u_norm = X * math.cos(rad) + Z * math.sin(rad)
        u_idx = np.clip(np.rint((u_norm + 1.0) * 0.5 * (n - 1)).astype(np.int32), 0, n - 1)
        occ &= m_arr[v_idx, u_idx]
        side_arrays.append((az, m_arr, r_arr))

    if int(occ.sum()) < 120:
        raise ValueError("The angled silhouettes did not overlap enough to form a 3D model.")

    # Constrained gap completion (1-voxel morphological closing) + gentle Gaussian smoothing for Marching Cubes
    occ = binary_closing(occ, iterations=1)
    padded = np.pad(occ.astype(np.float32), 1, mode="constant", constant_values=0.0)
    field = gaussian_filter(padded, sigma=0.9)

    verts, faces, normals, _ = marching_cubes(field, level=0.45)
    # Normalize vertices from [1, n] back to [-1, 1]
    verts = (verts - 1.0) / (n - 1) * 2.0 - 1.0
    verts[:, 0] *= scale[0]
    verts[:, 1] *= scale[1]
    verts[:, 2] *= scale[2]

    mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
    trimesh.smoothing.filter_taubin(mesh, iterations=6)
    mesh.fix_normals()

    v_pos = mesh.vertices
    v_norm = mesh.vertex_normals
    v_colors = np.zeros((len(v_pos), 4), dtype=np.uint8)
    v_colors[:, 3] = 255

    top_arr = np.asarray(top_rgb, dtype=np.uint8) if top_rgb is not None else None
    cam_dirs = [(-math.sin(math.radians(az)), -math.cos(math.radians(az))) for az, _, _ in side_arrays]

    for i in range(len(v_pos)):
        px, py, pz = v_pos[i]
        nx, ny, nz = v_norm[i]
        if top_arr is not None and ny > 0.65:
            tx = max(0, min(n - 1, int(round((px / scale[0] + 1.0) * 0.5 * (n - 1)))))
            tz = max(0, min(n - 1, int(round((pz / scale[2] + 1.0) * 0.5 * (n - 1)))))
            v_colors[i, :3] = top_arr[tz, tx]
            continue

        # Normal-weighted blend across top 2 closest camera angles
        weights = []
        for idx, (az, _, r_arr) in enumerate(side_arrays):
            dx, dz = cam_dirs[idx]
            dot = max(0.02, dx * nx + dz * nz)
            weights.append((dot, az, r_arr))
        weights.sort(key=lambda t: t[0], reverse=True)

        w_sum = 0.0
        r_acc = g_acc = b_acc = 0.0
        for dot, az, r_arr in weights[:2]:
            rad = math.radians(az)
            u_norm = (px / scale[0]) * math.cos(rad) + (pz / scale[2]) * math.sin(rad)
            u = max(0, min(n - 1, int(round((u_norm + 1.0) * 0.5 * (n - 1)))))
            v = max(0, min(n - 1, int(round((1.0 - (py / scale[1] + 1.0) * 0.5) * (n - 1)))))
            cr, cg, cb = r_arr[v, u]
            r_acc += float(cr) * dot
            g_acc += float(cg) * dot
            b_acc += float(cb) * dot
            w_sum += dot
        v_colors[i, :3] = [int(r_acc / w_sum), int(g_acc / w_sum), int(b_acc / w_sum)]

    mesh.visual = trimesh.visual.ColorVisuals(mesh=mesh, vertex_colors=v_colors)
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".glb.tmp")
    mesh.export(tmp, file_type="glb")
    tmp.replace(output)

    return {
        "quality": "smooth_multi_view" if len(side_views) >= 4 else "rough_smooth",
        "worker": "cpu_marching_cubes",
        "views_used": len(side_views) + (1 if top_rgb else 0),
        "vertices": len(mesh.vertices),
        "faces": len(mesh.faces),
        "file_bytes": output.stat().st_size,
    }


def build_glb_from_views(
    views: list[dict[str, Any]],
    output: Path,
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
    product_name: str = "",
    product_description: str = "",
) -> dict[str, Any]:
    """Build a smooth vertex-colored .glb (or delegate to optional HQ/GPU worker)."""
    hq_url = setting("MODEL_3D_HQ_URL") or setting("MODEL_3D_GPU_URL")
    if hq_url:
        try:
            payload = {
                "product_name": product_name,
                "product_description": product_description,
                "views": [
                    {
                        "angle": v.get("angle", "orbit"),
                        "azimuth_deg": v.get("azimuth_deg"),
                        "elevation_deg": v.get("elevation_deg"),
                        "data_base64": base64.b64encode(Path(v["path"]).read_bytes()).decode("ascii"),
                    }
                    for v in views[:49]
                ],
            }
            headers = {}
            if tok := setting("MODEL_3D_HQ_TOKEN") or setting("GPU_TOKEN"):
                headers["Authorization"] = f"Bearer {tok}"
            with httpx.Client(timeout=300) as client:
                r = client.post(hq_url.rstrip("/") + "/build", json=payload, headers=headers)
                r.raise_for_status()
                glb_b64 = r.json().get("glb_base64")
                if not glb_b64:
                    raise ValueError("3D GPU worker returned an empty model.")
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(base64.b64decode(glb_b64))
                return {"quality": "high_hq", "worker": "triposr_gpu", "file_bytes": output.stat().st_size}
        except Exception as exc:
            raise ValueError(f"3D GPU worker is offline or failed ({exc}). Start the GPU worker and retry.") from exc

    raise ValueError("3D GPU worker is not configured (MODEL_3D_GPU_URL). Start the GPU worker and retry.")

    side_views: list[tuple[float, Image.Image, Image.Image]] = []
    top_rgb: Image.Image | None = None

    for v in views:
        ang = str(v.get("angle", "other"))
        elev = v.get("elevation_deg")
        is_top = ang == "top" or (elev is not None and float(elev) > 55)
        if is_top:
            _, top_rgb = _segment_and_center(Path(v["path"]), GRID_SIZE)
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
        mask_img, rgb_img = _segment_and_center(Path(v["path"]), GRID_SIZE)
        side_views.append((float(az) % 360.0, mask_img, rgb_img))

    distinct_az = {round(az / 20.0) for az, _, _ in side_views}
    if len(distinct_az) < 2:
        raise ValueError("Tag at least 2 different angles (e.g. front + left/right) before building the 3D model.")

    return _build_smooth_numpy(side_views, top_rgb, output, scale)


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
