"""Conversational Incremental 3D Product Builder with Persistent Memory & Vision AI."""
from __future__ import annotations

import base64
import io
import json
from typing import Any

from PIL import Image, ImageOps

from engines.storyboard_chat.engine import _complete, _parse_json
from gateway.core.config import setting

DEFAULT_SPEC: dict[str, Any] = {
    "category": "ring",
    "metal_color": "#d4af37",
    "accent_color": "#1e293b",
    "ring_radius_mm": 9.5,
    "band_thickness_mm": 1.35,
    "width_mm": 16.0,
    "height_mm": 20.0,
    "thickness_mm": 2.4,
    "center_stone": {"present": False, "shape": "round", "color": "#f8fafc", "size_mm": 5.0},
    "halo_count": 0,
    "halo_color": "#f8fafc",
    "side_stone_count": 0,
    "side_stone_color": "#f8fafc",
    "materials_summary": "",
    "confirmed_facts": "",
}


def _merge_spec(current: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged = {**DEFAULT_SPEC, **(current or {})}
    if not isinstance(patch, dict):
        return merged

    if patch.get("category") in ("ring", "pendant", "hoop", "bangle", "bottle", "box"):
        merged["category"] = patch["category"]
    for color_key in ("metal_color", "accent_color", "halo_color", "side_stone_color"):
        if isinstance(patch.get(color_key), str) and patch[color_key].startswith("#"):
            merged[color_key] = patch[color_key][:7]
    for num_key, lo, hi in (
        ("ring_radius_mm", 6.0, 15.0),
        ("band_thickness_mm", 0.8, 6.0),
        ("width_mm", 6.0, 120.0),
        ("height_mm", 6.0, 220.0),
        ("thickness_mm", 1.0, 120.0),
    ):
        if patch.get(num_key) is not None:
            try:
                merged[num_key] = max(lo, min(hi, float(patch[num_key])))
            except (TypeError, ValueError):
                pass
    for int_key, hi in (("halo_count", 24), ("side_stone_count", 20)):
        if patch.get(int_key) is not None:
            try:
                merged[int_key] = max(0, min(hi, int(patch[int_key])))
            except (TypeError, ValueError):
                pass
    if isinstance(patch.get("center_stone"), dict):
        cs = {**DEFAULT_SPEC["center_stone"], **(merged.get("center_stone") or {})}
        p_cs = patch["center_stone"]
        if "present" in p_cs:
            cs["present"] = bool(p_cs["present"])
        if p_cs.get("shape") in ("round", "cushion", "oval", "emerald"):
            cs["shape"] = p_cs["shape"]
        if isinstance(p_cs.get("color"), str) and p_cs["color"].startswith("#"):
            cs["color"] = p_cs["color"][:7]
        if p_cs.get("size_mm") is not None:
            try:
                cs["size_mm"] = max(1.5, min(16.0, float(p_cs["size_mm"])))
            except (TypeError, ValueError):
                pass
        merged["center_stone"] = cs
    for txt_key in ("materials_summary", "confirmed_facts"):
        if isinstance(patch.get(txt_key), str) and patch[txt_key].strip():
            merged[txt_key] = patch[txt_key].strip()[:400]
    return merged


def process_builder_turn(
    name: str,
    description: str,
    history: list[dict[str, str]],
    current_spec: dict[str, Any],
    image_bytes: bytes | None = None,
    user_message: str = "",
) -> dict[str, Any]:
    """Advance the conversational 3D product builder with full memory + optional new photo."""
    spec = {**DEFAULT_SPEC, **(current_spec or {})}

    if not setting("VELONA_API_KEY"):
        has_photo = image_bytes is not None
        next_pct = min(100, (35 if has_photo else 20) + len(history) * 15)
        next_shot = "Close-up of the top setting or main detail" if next_pct < 75 else ""
        return {
            "reply": "Photo received! I updated the 3D preview. " + (f"Next, please send: {next_shot}" if next_shot else "You can inspect the 3D model and Confirm & Save."),
            "spec": spec,
            "requested_shot": next_shot,
            "progress_pct": next_pct,
            "ready_to_confirm": next_pct >= 75,
        }

    system = (
        "You are Voxora's real-time 3D Product Builder AI. You remember the entire conversation and incrementally "
        "build a 3D product specification as the user sends photos or replies.\n"
        "On Photo #1: identify the product category (ring, pendant, hoop, bangle, bottle, box), base metal/body color, "
        "and any obvious main stone/cap, then ask for 1 specific next close-up photo (e.g. 'Close-up of the top gem setting' or 'Side view of the band').\n"
        "On follow-up photos: inspect the new detail (center stone shape/color, halo diamonds, side stones, band thickness) and merge ONLY what you clearly observe into `spec_patch`.\n"
        "Never guess gold purity or unshown details. Keep `requested_shot` as a short 1-line camera prompt when you need another photo, or empty string \"\" when you have enough details to confirm.\n"
        "Return ONLY valid JSON with keys:\n"
        '{"reply": string, "spec_patch": {"category": "ring|pendant|hoop|bangle|bottle|box", "metal_color": "#hex", '
        '"center_stone": {"present": bool, "shape": "round|cushion|oval|emerald", "color": "#hex", "size_mm": number}, '
        '"halo_count": int, "halo_color": "#hex", "side_stone_count": int, "side_stone_color": "#hex", '
        '"materials_summary": string}, "requested_shot": string, "progress_pct": int (0-100), "ready_to_confirm": bool}'
    )

    context_msg = (
        f"Product name: {name}\nInitial notes: {description}\n"
        f"Current 3D spec in memory: {json.dumps(spec)}\n"
        f"User text: {user_message or ('[Uploaded a new product photo]' if image_bytes else '')}"
    )

    content_parts: list[dict[str, Any]] = [{"type": "text", "text": context_msg}]
    if image_bytes:
        with Image.open(io.BytesIO(image_bytes)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((768, 768))
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=82)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        content_parts.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})

    msgs = [{"role": m["role"], "content": m["content"]} for m in history[-14:] if m.get("role") in ("user", "assistant")]
    msgs.append({"role": "user", "content": content_parts})

    raw = _complete(system, msgs, 700)
    parsed = _parse_json(raw)
    if not isinstance(parsed, dict):
        parsed = {}

    new_spec = _merge_spec(spec, parsed.get("spec_patch") or {})
    pct = max(0, min(100, int(float(parsed.get("progress_pct", 40 if image_bytes else 20)))))
    req_shot = str(parsed.get("requested_shot") or "").strip()[:140]
    ready = bool(parsed.get("ready_to_confirm", False)) or pct >= 90
    if ready and not req_shot:
        pct = 100

    return {
        "reply": str(parsed.get("reply") or "Updated your 3D preview from the latest input.")[:1000],
        "spec": new_spec,
        "requested_shot": req_shot,
        "progress_pct": pct,
        "ready_to_confirm": ready,
    }
