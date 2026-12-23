"""Incremental Parametric 3D Product Builder (Ring, Pendant, Hoop, Bangle, Bottle, Box)."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import trimesh
from trimesh.visual.material import PBRMaterial

CATEGORY_CHOICES = ("ring", "earring", "pendant", "hoop", "bangle", "bottle", "box")
STONE_SHAPES = ("round", "cushion", "oval", "emerald", "square")


def _hex_to_rgba(hex_color: str, alpha: int = 255) -> list[int]:
    s = str(hex_color or "#d4af37").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        s = "d4af37"
    try:
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        r, g, b = 212, 175, 55
    return [r, g, b, alpha]


def _metal_material(hex_color: str, metallic: float = 0.88, roughness: float = 0.22, opacity: float = 1.0) -> PBRMaterial:
    alpha = max(35, min(255, int(round(opacity * 255))))
    rgba = _hex_to_rgba(hex_color, alpha)
    return PBRMaterial(
        baseColorFactor=[c / 255.0 for c in rgba],
        metallicFactor=metallic,
        roughnessFactor=roughness,
        alphaMode="BLEND" if opacity < 0.98 else "OPAQUE",
    )


def _stone_material(hex_color: str) -> PBRMaterial:
    rgba = _hex_to_rgba(hex_color, 255)
    return PBRMaterial(
        baseColorFactor=[c / 255.0 for c in rgba],
        metallicFactor=0.05,
        roughnessFactor=0.08,
    )


def _make_gem(shape: str, radius: float, height: float, mat: PBRMaterial) -> trimesh.Trimesh:
    if shape == "cushion":
        gem = trimesh.creation.icosphere(subdivisions=1, radius=radius)
        gem.apply_scale([1.0, 0.72, 1.0])
    elif shape == "oval":
        gem = trimesh.creation.icosphere(subdivisions=2, radius=radius)
        gem.apply_scale([0.82, 0.65, 1.15])
    elif shape == "emerald":
        gem = trimesh.creation.box(extents=[radius * 1.6, height, radius * 2.1])
    else:
        gem = trimesh.creation.icosphere(subdivisions=2, radius=radius)
        gem.apply_scale([1.0, 0.72, 1.0])
    gem.visual.material = mat
    return gem


def _build_ring(spec: dict[str, Any], metal_mat: PBRMaterial) -> list[trimesh.Trimesh]:
    meshes: list[trimesh.Trimesh] = []
    ring_r = float(spec.get("ring_radius_mm", 9.5)) / 1000.0
    tube_r = float(spec.get("band_thickness_mm", 1.35)) / 1000.0
    band = trimesh.creation.torus(major_radius=ring_r, minor_radius=tube_r, major_sections=64, minor_sections=24)
    band.visual.material = metal_mat
    meshes.append(band)

    c_stone = spec.get("center_stone") or {}
    if c_stone.get("present"):
        sr = max(0.0012, min(0.008, float(c_stone.get("size_mm", 5.0)) / 2000.0))
        s_mat = _stone_material(c_stone.get("color", "#e11d48"))
        head_y = ring_r + tube_r + sr * 0.55

        # Prong basket / bezel seat
        collet = trimesh.creation.cylinder(radius=sr * 1.08, height=sr * 0.9, sections=24)
        collet.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0]))
        collet.apply_translation([0.0, head_y - sr * 0.25, 0.0])
        collet.visual.material = metal_mat
        meshes.append(collet)

        gem = _make_gem(str(c_stone.get("shape", "round")), sr, sr * 0.75, s_mat)
        gem.apply_translation([0.0, head_y + sr * 0.15, 0.0])
        meshes.append(gem)

        halo_count = int(spec.get("halo_count", 0) or 0)
        if halo_count > 0:
            halo_mat = _stone_material(spec.get("halo_color", "#f8fafc"))
            halo_r = sr * 1.35
            dot_r = max(0.00055, sr * 0.24)
            for i in range(min(24, halo_count)):
                ang = (2 * math.pi * i) / min(24, halo_count)
                h_gem = trimesh.creation.icosphere(subdivisions=1, radius=dot_r)
                h_gem.apply_translation([math.cos(ang) * halo_r, head_y + sr * 0.05, math.sin(ang) * halo_r])
                h_gem.visual.material = halo_mat
                meshes.append(h_gem)

    side_count = int(spec.get("side_stone_count", 0) or 0)
    if side_count > 0:
        side_mat = _stone_material(spec.get("side_stone_color", "#f8fafc"))
        dot_r = max(0.0005, tube_r * 0.55)
        per_side = min(8, max(1, side_count // 2))
        for side in (-1, 1):
            for i in range(per_side):
                ang = side * (0.28 + i * 0.16)
                x = math.sin(ang) * (ring_r + tube_r * 0.85)
                y = math.cos(ang) * (ring_r + tube_r * 0.85)
                sg = trimesh.creation.icosphere(subdivisions=1, radius=dot_r)
                sg.apply_translation([x, y, 0.0])
                sg.visual.material = side_mat
                meshes.append(sg)
    return meshes


def _build_pendant(spec: dict[str, Any], metal_mat: PBRMaterial) -> list[trimesh.Trimesh]:
    meshes: list[trimesh.Trimesh] = []
    rx = float(spec.get("width_mm", 14.0)) / 2000.0
    ry = float(spec.get("height_mm", 18.0)) / 2000.0
    thick = float(spec.get("thickness_mm", 2.2)) / 1000.0
    plate = trimesh.creation.cylinder(radius=1.0, height=thick, sections=48)
    plate.apply_scale([rx, ry, 1.0])
    plate.visual.material = metal_mat
    meshes.append(plate)

    # Top bail loop
    bail = trimesh.creation.torus(major_radius=rx * 0.22, minor_radius=thick * 0.28, major_sections=24, minor_sections=12)
    bail.apply_translation([0.0, ry + rx * 0.18, 0.0])
    bail.visual.material = metal_mat
    meshes.append(bail)

    c_stone = spec.get("center_stone") or {}
    if c_stone.get("present"):
        sr = max(0.0015, min(rx * 0.65, float(c_stone.get("size_mm", 6.0)) / 2000.0))
        gem = _make_gem(str(c_stone.get("shape", "oval")), sr, thick * 0.8, _stone_material(c_stone.get("color", "#e11d48")))
        gem.apply_translation([0.0, 0.0, thick * 0.55])
        meshes.append(gem)

    halo_count = int(spec.get("halo_count", 0) or 0)
    if halo_count > 0:
        halo_mat = _stone_material(spec.get("halo_color", "#f8fafc"))
        for i in range(min(24, halo_count)):
            ang = (2 * math.pi * i) / min(24, halo_count)
            sg = trimesh.creation.icosphere(subdivisions=1, radius=max(0.0006, rx * 0.09))
            sg.apply_translation([math.cos(ang) * rx * 0.72, math.sin(ang) * ry * 0.72, thick * 0.52])
            sg.visual.material = halo_mat
            meshes.append(sg)
    return meshes


def _build_hoop(spec: dict[str, Any], metal_mat: PBRMaterial) -> list[trimesh.Trimesh]:
    r = float(spec.get("width_mm", 22.0)) / 2000.0
    tube = float(spec.get("band_thickness_mm", 1.8)) / 1000.0
    hoop = trimesh.creation.torus(major_radius=r, minor_radius=tube, major_sections=64, minor_sections=24)
    hoop.visual.material = metal_mat
    meshes = [hoop]
    side_count = int(spec.get("side_stone_count", 0) or 0)
    if side_count > 0:
        s_mat = _stone_material(spec.get("side_stone_color", "#f8fafc"))
        for i in range(min(18, side_count)):
            ang = -math.pi * 0.45 + (math.pi * 0.9 * i) / max(1, min(18, side_count) - 1)
            sg = trimesh.creation.icosphere(subdivisions=1, radius=tube * 0.6)
            sg.apply_translation([math.cos(ang) * (r + tube * 0.8), math.sin(ang) * (r + tube * 0.8), 0.0])
            sg.visual.material = s_mat
            meshes.append(sg)
    return meshes


def _build_bottle_or_box(spec: dict[str, Any], category: str, mat: PBRMaterial) -> list[trimesh.Trimesh]:
    w = float(spec.get("width_mm", 45.0)) / 1000.0
    h = float(spec.get("height_mm", 110.0)) / 1000.0
    d = float(spec.get("thickness_mm", 45.0)) / 1000.0
    if category == "bottle":
        body = trimesh.creation.cylinder(radius=w / 2.0, height=h * 0.78, sections=40)
        body.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0]))
        body.visual.material = mat
        cap = trimesh.creation.cylinder(radius=w * 0.28, height=h * 0.22, sections=32)
        cap.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0]))
        cap.apply_translation([0.0, h * 0.5, 0.0])
        cap.visual.material = _metal_material(spec.get("accent_color", "#1e293b"), metallic=0.2, roughness=0.35)
        return [body, cap]
    box = trimesh.creation.box(extents=[w, h, d])
    box.visual.material = mat
    return [box]


def _apply_rot(mesh: trimesh.Trimesh, rot_deg: Any) -> None:
    if not isinstance(rot_deg, (list, tuple)) or len(rot_deg) != 3:
        return
    for axis_idx, axis in enumerate(([1, 0, 0], [0, 1, 0], [0, 0, 1])):
        ang = math.radians(float(rot_deg[axis_idx] or 0.0))
        if abs(ang) > 1e-4:
            mesh.apply_transform(trimesh.transformations.rotation_matrix(ang, axis))


def _build_from_parts(parts: list[dict[str, Any]]) -> list[trimesh.Trimesh]:
    """Build a 3D model from AI-composed geometric primitives (sphere, cylinder, torus, box, rhombus, cone, ring_of_spheres)."""
    meshes: list[trimesh.Trimesh] = []
    for p in parts[:64]:
        if not isinstance(p, dict):
            continue
        kind = str(p.get("type", "sphere")).lower().strip()
        color = str(p.get("color", "#d4af37"))
        metallic = max(0.0, min(1.0, float(p.get("metallic", 0.5))))
        roughness = max(0.05, min(1.0, float(p.get("roughness", 0.25))))
        opacity = max(0.2, min(1.0, float(p.get("opacity", 1.0))))
        mat = _metal_material(color, metallic=metallic, roughness=roughness, opacity=opacity)
        pos = p.get("pos") if isinstance(p.get("pos"), (list, tuple)) and len(p.get("pos")) == 3 else [0, 0, 0]
        px, py, pz = [max(-0.15, min(0.15, float(v or 0.0) / 1000.0)) for v in pos]

        if kind == "sphere":
            r = max(0.0004, min(0.08, float(p.get("radius_mm", 3.0)) / 1000.0))
            m = trimesh.creation.icosphere(subdivisions=3, radius=r)
            sc = p.get("scale")
            if isinstance(sc, (list, tuple)) and len(sc) == 3:
                m.apply_scale([max(0.2, min(4.0, float(v or 1.0))) for v in sc])
            _apply_rot(m, p.get("rot_deg"))
            m.apply_translation([px, py, pz])
            m.visual.material = mat
            meshes.append(m)
        elif kind == "cylinder":
            r = max(0.0003, min(0.08, float(p.get("radius_mm", 4.0)) / 1000.0))
            h = max(0.0004, min(0.18, float(p.get("height_mm", 2.0)) / 1000.0))
            m = trimesh.creation.cylinder(radius=r, height=h, sections=32)
            sc = p.get("scale")
            if isinstance(sc, (list, tuple)) and len(sc) == 3:
                m.apply_scale([max(0.2, min(4.0, float(v or 1.0))) for v in sc])
            _apply_rot(m, p.get("rot_deg"))
            m.apply_translation([px, py, pz])
            m.visual.material = mat
            meshes.append(m)
        elif kind == "torus":
            maj = max(0.001, min(0.08, float(p.get("major_radius_mm", 9.0)) / 1000.0))
            minr = max(0.0003, min(0.02, float(p.get("minor_radius_mm", 1.2)) / 1000.0))
            m = trimesh.creation.torus(major_radius=maj, minor_radius=minr, major_sections=48, minor_sections=18)
            _apply_rot(m, p.get("rot_deg"))
            m.apply_translation([px, py, pz])
            m.visual.material = mat
            meshes.append(m)
        elif kind in ("box", "rhombus"):
            sz = p.get("size_mm") if isinstance(p.get("size_mm"), (list, tuple)) and len(p.get("size_mm")) == 3 else [6.0, 6.0, 2.5]
            ext = [max(0.0005, min(0.18, float(v or 4.0) / 1000.0)) for v in sz]
            m = trimesh.creation.box(extents=ext)
            if kind == "rhombus":
                m.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 4, [0, 0, 1]))
            _apply_rot(m, p.get("rot_deg"))
            m.apply_translation([px, py, pz])
            m.visual.material = mat
            meshes.append(m)
        elif kind == "cone":
            r = max(0.0004, min(0.06, float(p.get("radius_mm", 5.0)) / 1000.0))
            h = max(0.0005, min(0.12, float(p.get("height_mm", 8.0)) / 1000.0))
            m = trimesh.creation.cone(radius=r, height=h, sections=32)
            _apply_rot(m, p.get("rot_deg"))
            m.apply_translation([px, py, pz])
            m.visual.material = mat
            meshes.append(m)
        elif kind == "ring_of_spheres":
            cnt = max(3, min(32, int(p.get("count", 8))))
            orb = max(0.001, min(0.06, float(p.get("orbit_radius_mm", 5.5)) / 1000.0))
            sr = max(0.0004, min(0.015, float(p.get("sphere_radius_mm", 1.3)) / 1000.0))
            plane = str(p.get("plane", "xy")).lower()
            sc = p.get("scale")
            sc_vals = [max(0.2, min(4.0, float(v or 1.0))) for v in sc] if isinstance(sc, (list, tuple)) and len(sc) == 3 else None
            for i in range(cnt):
                ang = (2 * math.pi * i) / cnt
                dx = math.cos(ang) * orb
                dy = math.sin(ang) * orb
                offset = [px + dx, py + dy, pz] if plane == "xy" else [px + dx, py, pz + dy] if plane == "xz" else [px, py + dx, pz + dy]
                m = trimesh.creation.icosphere(subdivisions=2, radius=sr)
                if sc_vals:
                    m.apply_scale(sc_vals)
                    if plane == "xy":
                        m.apply_transform(trimesh.transformations.rotation_matrix(ang, [0, 0, 1]))
                m.apply_translation(offset)
                m.visual.material = mat
                meshes.append(m)
    return meshes


def build_parametric_glb(spec: dict[str, Any], output: Path) -> dict[str, Any]:
    """Generate a deterministic, crisp .glb directly from the conversational AI spec or primitive parts."""
    cat = str(spec.get("category", "ring")).lower().strip()
    if cat not in CATEGORY_CHOICES:
        cat = "ring"

    parts = spec.get("parts")
    if isinstance(parts, list) and len(parts) > 0:
        meshes = _build_from_parts(parts)
        if meshes:
            scene = trimesh.Scene()
            for idx, m in enumerate(meshes):
                scene.add_geometry(m, node_name=f"part_{idx}")
            output.parent.mkdir(parents=True, exist_ok=True)
            tmp = output.with_suffix(".glb.tmp")
            scene.export(str(tmp), file_type="glb")
            tmp.replace(output)
            return {
                "worker": "parametric_primitives",
                "category": cat,
                "parts": len(meshes),
                "file_bytes": output.stat().st_size,
            }

    metal_hex = str(spec.get("metal_color", "#d4af37"))
    is_metal = cat in ("ring", "pendant", "hoop", "bangle")
    mat = _metal_material(metal_hex, metallic=0.88 if is_metal else 0.15, roughness=0.22 if is_metal else 0.45)

    if cat == "ring":
        meshes = _build_ring(spec, mat)
    elif cat == "pendant":
        meshes = _build_pendant(spec, mat)
    elif cat in ("hoop", "bangle"):
        meshes = _build_hoop(spec, mat)
    elif cat == "earring":
        # Build a pair of matching earrings (front stud/drop plate + center stone + halo + ear post)
        meshes = []
        rx = float(spec.get("width_mm", 14.0)) / 2000.0
        ry = float(spec.get("height_mm", 16.0)) / 2000.0
        thick = float(spec.get("thickness_mm", 2.0)) / 1000.0
        c_stone = spec.get("center_stone") or {}
        halo_count = int(spec.get("halo_count", 0) or 0)
        halo_mat = _stone_material(spec.get("halo_color", "#f8fafc"))

        for side_x in (-rx * 1.45, rx * 1.45):
            plate = trimesh.creation.cylinder(radius=1.0, height=thick, sections=48)
            plate.apply_scale([rx, ry, 1.0])
            plate.apply_translation([side_x, 0.0, 0.0])
            plate.visual.material = mat
            meshes.append(plate)

            # Ear post / hook flush behind the earring
            post_len = thick * 4.2
            post = trimesh.creation.cylinder(radius=thick * 0.22, height=post_len, sections=16)
            post.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0]))
            post.apply_translation([side_x, ry * 0.2, -thick * 0.5 - post_len * 0.5 + 0.0002])
            post.visual.material = mat
            meshes.append(post)

            if c_stone.get("present"):
                sr = max(0.0014, min(rx * 0.65, float(c_stone.get("size_mm", 5.5)) / 2000.0))
                gem_shape = str(c_stone.get("shape", "square"))
                if gem_shape == "square":
                    gem = trimesh.creation.box(extents=[sr * 1.7, sr * 1.7, thick * 0.85])
                    gem.visual.material = _stone_material(c_stone.get("color", "#e11d48"))
                else:
                    gem = _make_gem(gem_shape, sr, thick * 0.85, _stone_material(c_stone.get("color", "#e11d48")))
                gem.apply_translation([side_x, 0.0, thick * 0.6])
                meshes.append(gem)

            if halo_count > 0:
                for i in range(min(24, halo_count)):
                    ang = (2 * math.pi * i) / min(24, halo_count)
                    sg = trimesh.creation.icosphere(subdivisions=1, radius=max(0.0007, rx * 0.11))
                    sg.apply_translation([side_x + math.cos(ang) * rx * 0.74, math.sin(ang) * ry * 0.74, thick * 0.55])
                    sg.visual.material = halo_mat
                    meshes.append(sg)
    else:
        meshes = _build_bottle_or_box(spec, cat, mat)

    scene = trimesh.Scene()
    for idx, m in enumerate(meshes):
        scene.add_geometry(m, node_name=f"part_{idx}")

    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".glb.tmp")
    scene.export(str(tmp), file_type="glb")
    tmp.replace(output)
    return {
        "worker": "parametric_incremental",
        "category": cat,
        "parts": len(meshes),
        "file_bytes": output.stat().st_size,
    }
