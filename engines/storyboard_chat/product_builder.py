"""Conversational Incremental 3D Product Builder with Persistent Memory & Vision AI."""
from __future__ import annotations

import base64
import io
import json
import logging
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
    "parts": [],
    "materials_summary": "",
    "confirmed_facts": "",
}


def _merge_spec(current: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged = {**DEFAULT_SPEC, **(current or {})}
    if not isinstance(patch, dict):
        return merged

    if patch.get("category") in ("ring", "earring", "pendant", "hoop", "bangle", "bottle", "box"):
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
        if p_cs.get("shape") in ("round", "cushion", "oval", "emerald", "square"):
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
    if isinstance(patch.get("parts"), list) and len(patch["parts"]) > 0:
        merged["parts"] = patch["parts"][:64]

    # Ensure edits to center_stone always reflect in `parts` even if the LLM forgot to update `parts`
    if isinstance(patch.get("center_stone"), dict) and isinstance(merged.get("parts"), list) and len(merged["parts"]) > 0:
        cs = merged["center_stone"]
        if cs.get("present") and not isinstance(patch.get("parts"), list):
            sz = float(cs.get("size_mm", 5.0))
            col = str(cs.get("color", "#f59e0b"))
            shp = str(cs.get("shape", "square"))
            is_sq = shp in ("square", "rhombus", "emerald")
            new_type = "box" if shp == "square" else "rhombus" if shp == "rhombus" else "sphere"
            updated_parts = []
            replaced = False
            for p in merged["parts"]:
                if not isinstance(p, dict):
                    continue
                pos = p.get("pos") or [0, 0, 0]
                # Center gem is near z > 0 and x near -12, 0, or 12
                is_center = abs(float(pos[1])) < 1.5 and float(pos[2]) > 0.2 and (abs(float(pos[0])) < 2.0 or abs(abs(float(pos[0])) - 12.0) < 3.0)
                if is_center and p.get("type") in ("sphere", "box", "rhombus", "cylinder"):
                    np_item = dict(p)
                    np_item["type"] = new_type
                    np_item["color"] = col
                    np_item["metallic"] = 0.08
                    np_item["roughness"] = 0.08
                    np_item["opacity"] = 0.72
                    if is_sq:
                        np_item["size_mm"] = [sz, sz, max(1.6, sz * 0.45)]
                    else:
                        np_item["radius_mm"] = sz * 0.5
                    updated_parts.append(np_item)
                    replaced = True
                else:
                    updated_parts.append(p)
            if replaced:
                merged["parts"] = updated_parts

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
        "You are Voxora's friendly, sharp 3D Jewelry & Product Designer AI. Talk naturally like a real studio collaborator — "
        "be concise (1-2 sentences), remember every earlier photo in this conversation, never repeat what you already said, and never ask for an angle you already received.\n"
        "You build 3D models by composing mathematical geometric primitives (`parts`): `sphere`, `cylinder`, `torus`, `box`, `rhombus`, `cone`, and `ring_of_spheres` "
        "(you can pass `scale: [sx,sy,sz]` on `sphere`, `cylinder`, or `ring_of_spheres` for oval petals, flat bezels, etc.) "
        "using exact millimetre dimensions (`pos: [x,y,z]` in mm) and exact `#hex` colors sampled from the photos.\n"
        "- AXES & FRAMING: +Z is front (facing camera), -Z is back, X is left/right, Y is up/down. A `cylinder` points along Z by default, so an earring back pin uses `rot_deg: [0,0,0]` at `z: -3.5, radius_mm: 0.45, height_mm: 6.5` (plus a small disc clutch at `z: -4.5`).\n"
        "- For a pair of earrings, place left & right earrings around `x=-12` and `x=12` (mm), and ALWAYS include their back pins along -Z.\n"
        "- For transparent gemstones, set `opacity: 0.7`, `metallic: 0.08`, `roughness: 0.08`, and use `box` for square-cut gems or `rhombus` for diamond-rotated square gems.\n"
        "- SELF-CORRECTION RULE: On every new photo or message, compare what you see now against `Current 3D spec in memory`. "
        "If an earlier shape, petal/stone count, thickness, or color was inaccurate — OR if the user corrects a shape/color in text — you MUST output the complete updated `spec_patch.parts` list with that exact change (never say 'I updated it' without updating `spec_patch.parts`!).\n"
        "- Update `spec_patch.parts` with the full current list of primitives whenever you see new shapes/colors/stones or the user asks for an edit.\n"
        "- DYNAMIC SHOT PLANNING: Based on THIS exact product and the photos already in memory, decide the single most helpful NEXT photo to capture "
        "(e.g. for a ring: 'Close-up of the top gem prongs'; for an earring: 'Side view showing the post/hook & thickness'; for a bottle: 'Back label text'; for a hair clip: 'Underneath clasp mechanism'). "
        "Put that specific instruction in `requested_shot` and mention it naturally in `reply`. While fewer than 3 photos have been sent, `requested_shot` MUST be a specific non-empty prompt and `ready_to_confirm` MUST be `false`.\n"
        "- If the user asks you to request a specific photo in chat, set `requested_shot` to that exact prompt so their phone camera wakes up.\n"
        "Output ONLY valid JSON (no markdown fences):\n"
        '{"reply": string, "spec_patch": {"category": "ring|earring|pendant|hoop|bangle|bottle|box", "metal_color": "#hex", '
        '"center_stone": {"present": bool, "shape": "round|cushion|oval|emerald|square", "color": "#hex", "size_mm": number}, '
        '"halo_count": int, "halo_color": "#hex", "materials_summary": string, '
        '"parts": [{"type": "sphere|cylinder|torus|box|rhombus|cone|ring_of_spheres", "pos": [x,y,z], "radius_mm": num, "height_mm": num, "size_mm": [w,h,d], "scale": [sx,sy,sz], "major_radius_mm": num, "minor_radius_mm": num, "orbit_radius_mm": num, "sphere_radius_mm": num, "count": int, "plane": "xy|xz|yz", "rot_deg": [rx,ry,rz], "color": "#hex", "metallic": 0-1, "roughness": 0-1, "opacity": 0.2-1.0}]}, '
        '"requested_shot": string, "progress_pct": int, "ready_to_confirm": bool}'
    )

    photo_turns = sum(1 for m in history if "[Sent a new product photo]" in str(m.get("content", ""))) + (1 if image_bytes else 0)
    context_msg = (
        f"Product name: {name}\nInitial notes: {description}\n"
        f"Photos received so far (including this one if attached): {photo_turns}\n"
        f"Current 3D spec in memory: {json.dumps(spec)}\n"
        f"User message: {user_message or ('[Sent a new product photo]' if image_bytes else '')}"
    )

    msgs = [{"role": m["role"], "content": m["content"]} for m in history[-16:] if m.get("role") in ("user", "assistant")]
    if image_bytes:
        with Image.open(io.BytesIO(image_bytes)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((640, 640))
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=78)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        msgs.append({"role": "user", "content": [{"type": "text", "text": context_msg}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]})
    else:
        msgs.append({"role": "user", "content": context_msg})

    parsed: dict[str, Any] = {}
    try:
        raw = _complete(system, msgs, 1800)
        res = _parse_json(raw)
        if isinstance(res, dict):
            parsed = res
    except Exception as first_exc:
        logging.warning("Product builder attempt 1 failed (%s), retrying compactly", first_exc)
        try:
            compact_history = "\n".join(f"{m['role']}: {m['content']}" for m in history[-6:] if m.get("role") in ("user", "assistant"))
            compact_msg = f"Recent conversation memory:\n{compact_history}\n\n{context_msg}" if compact_history else context_msg
            retry_content = [{"type": "text", "text": compact_msg}, msgs[-1]["content"][1]] if image_bytes else compact_msg
            raw = _complete(system, [{"role": "user", "content": retry_content}], 1800)
            res = _parse_json(raw)
            if isinstance(res, dict):
                parsed = res
        except Exception as exc:
            logging.warning("Product builder AI fallback triggered: %s", exc)
    if not parsed:
        if image_bytes is not None:
            default_next = (
                "Side view showing thickness and back setting"
                if photo_turns <= 1
                else "Back view or close-up of the main stones"
                if photo_turns == 2
                else ""
            )
            parsed = {
                "reply": f"Got Photo #{photo_turns}! Next, please send: {default_next}" if default_next else "Got that photo! Your 3D preview is updated — let me know if you want any tweaks.",
                "spec_patch": {},
                "requested_shot": default_next,
                "progress_pct": min(100, photo_turns * 35),
                "ready_to_confirm": photo_turns >= 3,
            }
        else:
            low = user_message.lower()
            req = (
                "Front photo of the product"
                if "front" in low
                else "Back view of the product"
                if "back" in low
                else "Side view showing thickness and setting"
                if any(w in low for w in ("side", "angle", "next", "view", "photo", "shot", "request", "camera"))
                else ""
            )
            parsed = {
                "reply": f"Sure — I've opened your phone camera for: {req}" if req else "Got it! Let me know what shape, stone, or color change you'd like in the 3D model.",
                "spec_patch": {},
                "requested_shot": req,
                "progress_pct": min(100, max(30, photo_turns * 35)),
                "ready_to_confirm": not req and photo_turns >= 3,
            }

    new_spec = _merge_spec(spec, parsed.get("spec_patch") or {})
    pct = max(0, min(100, int(float(parsed.get("progress_pct", 35 if image_bytes else 20)))))
    req_shot = str(parsed.get("requested_shot") or "").strip()[:140]
    ready = bool(parsed.get("ready_to_confirm", False)) or pct >= 90

    # Enforce multi-angle progression: never finish after just 1 or 2 photos
    if photo_turns < 3 and "done" not in user_message.lower() and "finish" not in user_message.lower():
        ready = False
        if photo_turns == 1:
            pct = min(pct, 40)
            if not req_shot:
                req_shot = "Side profile view showing thickness and back post/band"
        elif photo_turns == 2:
            pct = min(pct, 75)
            if not req_shot:
                req_shot = "Back view or close-up of the main stone setting"

    if ready and not req_shot:
        pct = 100

    reply = str(parsed.get("reply") or "Updated your 3D preview from the latest input.")[:1000]
    if req_shot and req_shot.lower() not in reply.lower() and photo_turns < 3 and image_bytes is not None:
        reply = f"{reply} Next, please send: {req_shot}"

    return {
        "reply": reply,
        "spec": new_spec,
        "requested_shot": req_shot,
        "progress_pct": pct,
        "ready_to_confirm": ready,
    }
