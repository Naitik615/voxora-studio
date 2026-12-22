"""Deterministic template modeling. This is an approximation, not a photo reconstruction."""
import math
from pathlib import Path

import numpy as np
import trimesh
from trimesh.visual.material import PBRMaterial
from trimesh.visual.texture import TextureVisuals

from gateway.core.procedural_spec import ProceduralSpec


def material(color: str, metallic: float, roughness: float):
    rgba = [int(color[i:i + 2], 16) for i in (1, 3, 5)] + [255]
    return PBRMaterial(baseColorFactor=rgba, metallicFactor=metallic, roughnessFactor=roughness)


def generate_procedural(spec: ProceduralSpec, target: Path) -> dict:
    width, height, depth = [getattr(spec, name).value for name in ('width_mm', 'height_mm', 'depth_mm')]
    # Explicitly model an ellipse; hoop band is specified along the minor axis.
    if spec.template == 'hoop':
        inner_ratio = 1 - 2 * spec.band_mm.value / min(width, height)
        base = trimesh.creation.annulus(r_min=inner_ratio, r_max=1, height=depth, sections=128)
    else:
        base = trimesh.creation.cylinder(radius=1, height=depth, sections=128)
    base.apply_scale([width / 2, height / 2, 1])
    base.visual = TextureVisuals(material=material(spec.metal_color, 1, .25))
    scene = trimesh.Scene()
    scene.add_geometry(base, node_name='template_base')
    for index in range(spec.stone_count):
        angle = 2 * math.pi * index / spec.stone_count
        radius = spec.stone_diameter_mm.value / 2
        # A deliberately simplified faceted stone, with no inferred cut or setting.
        vertices = []
        for ring_radius, z in ((radius, 0), (radius * .55, radius * .45)):
            for step in range(12):
                t = step * 2 * math.pi / 12
                vertices.append([ring_radius * math.cos(t), ring_radius * math.sin(t), z])
        vertices.append([0, 0, -radius * .55])
        stone = trimesh.convex.convex_hull(np.asarray(vertices))
        stone.apply_translation([width * .35 * math.cos(angle), height * .35 * math.sin(angle), depth / 2 + radius * .55])
        stone.visual = TextureVisuals(material=material(spec.stone_color, 0, .12))
        scene.add_geometry(stone, node_name=f'stone_{index + 1:02d}')
    scene.apply_scale(.001)  # glTF coordinates are metres; input is millimetres.
    info = {
        'method': 'procedural', 'quality': 'assisted_template', 'specification': spec.model_dump(),
        'review_required': True, 'photo_reconstructed': False,
        'limitations': ['Regularized outline and layout; compare all visible views.',
                        'No inferred clasp, filigree, engraving, prongs, or hidden structure.',
                        'Materials and stone cuts are simplified; colors are user-selected.',
                        'Dimensions marked estimated are not measurements.'],
        'estimated_dimensions': [name for name in ('width_mm', 'height_mm', 'depth_mm') if getattr(spec, name).source == 'estimated'],
    }
    if spec.template == 'hoop' and spec.band_mm.source == 'estimated':
        info['estimated_dimensions'].append('band_mm')
    if spec.stone_count and spec.stone_diameter_mm.source == 'estimated':
        info['estimated_dimensions'].append('stone_diameter_mm')
    scene.metadata.update(info)
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix('.tmp.glb')
    staged.write_bytes(scene.export(file_type='glb'))
    checked = trimesh.load(staged, force='scene', process=False)
    if len(checked.geometry) != 1 + spec.stone_count or not all(np.isfinite(mesh.vertices).all() and len(mesh.faces) for mesh in checked.geometry.values()):
        raise ValueError('Procedural model export failed validation.')
    staged.replace(target)
    return {**info, 'file_bytes': target.stat().st_size}
