"""Conservative scene-level art direction. These are requests, not renderer capability claims."""


def render_plan(raw):
    if not isinstance(raw, dict):
        raw = {}

    def choose(key, values):
        v = raw.get(key)
        return v if v in values else values[0]

    surface = choose("surface", ("matte", "velvet", "mirror", "polished", "glass"))
    repeat = raw.get("repeated_objects") is True
    static = raw.get("static_set") is True
    motivated = raw.get("visible_light_source") is True
    return {
        "surface": surface,
        "geometry": choose("geometry", ("reference", "product_mesh", "procedural_set")),
        "materials": str(raw.get("materials") or "")[:280],
        "motion": str(raw.get("motion") or "")[:280],
        "texture_mapping": choose(
            "texture_mapping", ("reference", "uv", "procedural", "uv_and_procedural")
        ),
        "gpu_instancing": repeat,
        "bake_static_light": static,
        "planar_reflection": surface in ("mirror", "polished")
        and raw.get("reflection") is True,
        "emissive": motivated and raw.get("emissive") is True,
        "haze": 0.045 if motivated and raw.get("light_shafts") is True else 0.0,
        "particles": motivated and raw.get("dust") is True,
    }
