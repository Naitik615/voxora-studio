"""Engine 2: Velona-backed Product Analysis & 100% Understanding Storyboard Studio."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException

from gateway.core.config import setting

REQUIRED_SLOTS = ("video_type", "duration", "theme", "audience", "goal", "key_angles", "cta")


def _complete(system: str, messages: list[dict], max_tokens: int = 1000) -> str:
    key = setting("VELONA_API_KEY")
    if not key:
        raise HTTPException(503, "VELONA_API_KEY is not configured.")
    req = {
        "model": setting("VELONA_MODEL", "google/gemini-2.5-flash-lite"),
        "messages": [{"role": "system", "content": system}] + messages,
        "temperature": 0.45,
        "max_tokens": max_tokens,
    }
    try:
        with httpx.Client(timeout=85) as client:
            r = client.post(
                "https://velona.in/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json=req,
            )
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
            if isinstance(content, list):
                content = "".join(part.get("text", "") for part in content)
            if not content:
                raise ValueError("Empty AI response")
            return content.strip()
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
        raise HTTPException(502, "Velona could not complete this request. Please retry.") from exc


def _parse_json(text: str) -> Any:
    raw = text.strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0]
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(502, "AI returned an incomplete JSON result. Please retry.") from exc


def analyze_product_photos(name: str, description: str, photos: list[Path]) -> dict[str, str]:
    if not photos:
        raise HTTPException(422, "Upload or capture product photos first.")
    parts: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                f"Product name: {name}\nOwner notes: {description}\n"
                "Describe only visible or provided facts. Return JSON with keys: "
                "shape, colors, materials, label_text, fine_details, uncertain_details. "
                "Each value must be a concise string. Never invent text or features."
            ),
        }
    ]
    for p in photos[:4]:
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        parts.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
    raw = _complete(
        "You are a careful product analyst for advertisement production. Output only valid JSON.",
        [{"role": "user", "content": parts}],
        900,
    )
    res = _parse_json(raw)
    if not isinstance(res, dict):
        raise HTTPException(502, "AI returned an invalid product profile.")
    return {k: str(res.get(k, ""))[:1000] for k in ("shape", "colors", "materials", "label_text", "fine_details", "uncertain_details")}


def plan_capture_from_first_photo(name: str, description: str, image_bytes: bytes) -> dict[str, Any]:
    """Analyze the first product photo and return a tailored dynamic shot plan for CaptureHud."""
    b64 = base64.b64encode(image_bytes).decode("ascii")
    prompt = (
        f"Product: {name}\nNotes: {description}\n"
        "Inspect this first photo and design the exact minimal set of camera shots needed to build an accurate 3D model "
        "without missing critical details (e.g., macro facet/band shots for rings, flat-lay/clasp shots for chains/payals, "
        "360 orbit + top + label close-up for bottles/boxes).\n"
        "Return ONLY valid JSON:\n"
        '{"category": string, "lighting_tip": string, "recommended_mode": "macro_detail"|"orbit_360"|"flat_lay", '
        '"shots": [{"label": string, "instruction": string, "azimuth_deg": number, "elevation_deg": number, "distance": "macro"|"normal"}]}'
        "\nInclude 5 to 12 shots."
    )
    fallback = {
        "category": "general_product",
        "lighting_tip": "Keep even, diffused lighting on a plain surface.",
        "recommended_mode": "orbit_360",
        "shots": [
            {"label": "right", "instruction": "→ Move right 90°", "azimuth_deg": 90, "elevation_deg": 15, "distance": "normal"},
            {"label": "back", "instruction": "↻ Move to the back", "azimuth_deg": 180, "elevation_deg": 15, "distance": "normal"},
            {"label": "left", "instruction": "→ Move to the left side", "azimuth_deg": 270, "elevation_deg": 15, "distance": "normal"},
            {"label": "angle_45", "instruction": "↗ Raise slightly (45° front)", "azimuth_deg": 45, "elevation_deg": 45, "distance": "normal"},
            {"label": "top", "instruction": "↑ Point down for Top view", "azimuth_deg": 0, "elevation_deg": 80, "distance": "normal"},
        ],
    }
    if not setting("VELONA_API_KEY"):
        return fallback
    try:
        raw = _complete(
            "You are a 3D photogrammetry capture director. Output ONLY valid JSON.",
            [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}],
            900,
        )
        res = _parse_json(raw)
        if not isinstance(res, dict) or not isinstance(res.get("shots"), list) or not res["shots"]:
            return fallback
        shots = []
        for i, s in enumerate(res["shots"][:14]):
            if not isinstance(s, dict):
                continue
            shots.append(
                {
                    "label": str(s.get("label", f"shot_{i+1}"))[:32].lower().replace(" ", "_"),
                    "instruction": str(s.get("instruction", "Move to next angle"))[:100],
                    "azimuth_deg": float(s.get("azimuth_deg", (i + 1) * 45)) % 360,
                    "elevation_deg": max(-20.0, min(89.0, float(s.get("elevation_deg", 15)))),
                    "distance": "macro" if s.get("distance") == "macro" else "normal",
                }
            )
        if not shots:
            return fallback
        return {
            "category": str(res.get("category", "product"))[:60],
            "lighting_tip": str(res.get("lighting_tip", fallback["lighting_tip"]))[:200],
            "recommended_mode": str(res.get("recommended_mode", "orbit_360")),
            "shots": shots,
        }
    except Exception:
        return fallback


def audit_capture_next_step(
    name: str,
    description: str,
    captured_angles: list[str],
    latest_image_bytes: bytes,
) -> dict[str, Any]:
    """Inspect the latest captured photo + angles so far and guide the user to the next missing view."""
    if len(captured_angles) >= 6:
        return {
            "ready": True,
            "detected_angle": captured_angles[-1],
            "next_instruction": "✓ Great coverage! Tap Finish to build your 3D model.",
            "remaining": 0,
        }

    if not setting("VELONA_API_KEY"):
        next_map = {
            1: ("→ Rotate product 90° (or move right) for the side profile", 3),
            2: ("↻ Rotate product 180° (or move behind) for the back view", 2),
            3: ("← Show the opposite side profile", 1),
            4: ("↑ Hold camera above looking down for Top view", 0),
        }
        hint, rem = next_map.get(len(captured_angles), ("✓ Tap Finish to build!", 0))
        return {"ready": rem == 0, "detected_angle": captured_angles[-1], "next_instruction": hint, "remaining": rem}

    b64 = base64.b64encode(latest_image_bytes).decode("ascii")
    prompt = (
        f"Product: {name} ({description})\n"
        f"Angles captured so far: {captured_angles}\n"
        "Look at this latest photo. Identify what angle it shows and tell the user in 1 short instruction "
        "(with an arrow like →, ↻, ↑) how to rotate the object on the table/hand OR move the camera for the most important missing angle. "
        "If 4+ distinct views (front/sides/back/top) are covered, set ready=true.\n"
        'Return ONLY valid JSON: {"detected_angle": string, "ready": boolean, "remaining": number, "next_instruction": string}'
    )
    try:
        raw = _complete(
            "You are a 3D capture assistant guiding a user holding or placing a product. Output ONLY valid JSON.",
            [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}],
            300,
        )
        res = _parse_json(raw)
        if isinstance(res, dict) and res.get("next_instruction"):
            return {
                "ready": bool(res.get("ready", False)) and len(captured_angles) >= 4,
                "detected_angle": str(res.get("detected_angle", captured_angles[-1]))[:30],
                "remaining": max(0, min(8, int(res.get("remaining", max(0, 5 - len(captured_angles)))))),
                "next_instruction": str(res["next_instruction"])[:120],
            }
    except Exception:
        pass
    return {
        "ready": len(captured_angles) >= 5,
        "detected_angle": captured_angles[-1],
        "next_instruction": "→ Rotate product slightly or move to the next uncovered side",
        "remaining": max(0, 5 - len(captured_angles)),
    }


def compute_understanding(brief: dict, existing_slots: dict) -> tuple[dict, int]:
    slots = dict(existing_slots or {})
    if brief.get("video_type"):
        slots["video_type"] = brief["video_type"]
    if brief.get("duration_seconds"):
        slots["duration"] = f"{brief['duration_seconds']}s"
    if brief.get("theme"):
        slots["theme"] = brief["theme"]
    if brief.get("audience"):
        slots["audience"] = brief["audience"]
    if brief.get("goal"):
        slots["goal"] = brief["goal"]
    filled = sum(1 for k in REQUIRED_SLOTS if str(slots.get(k, "")).strip())
    pct = min(100, round(filled / len(REQUIRED_SLOTS) * 100))
    return slots, pct


def creative_turn(profile: dict, brief: dict, history: list[dict], message: str) -> dict[str, Any]:
    slots, _ = compute_understanding(brief, brief.get("slots") or {})
    context = json.dumps({"product_profile": profile, "brief": brief, "known_slots": slots}, ensure_ascii=False)
    msgs = [{"role": "user", "content": f"Context: {context}"}] + history[-16:] + [{"role": "user", "content": message}]
    system = (
        "You are Voxora Creative Director. Track these 7 required direction slots: "
        "video_type, duration, theme, audience, goal, key_angles, cta. "
        "Reply ONLY as valid JSON: "
        '{"reply": string, "slots": {"video_type": str, "duration": str, "theme": str, "audience": str, "goal": str, "key_angles": str, "cta": str}}. '
        "Preserve already-known slots unless updated by the user. If any slot is empty, ask 1 focused, practical question to clarify it. "
        "When all 7 slots are filled, confirm you have 100% clarity and invite the user to generate the storyboard."
    )
    raw = _complete(system, msgs, 650)
    parsed = _parse_json(raw)
    new_slots = dict(slots)
    if isinstance(parsed, dict) and isinstance(parsed.get("slots"), dict):
        for k in REQUIRED_SLOTS:
            val = str(parsed["slots"].get(k, "")).strip()
            if val:
                new_slots[k] = val[:300]
    filled = sum(1 for k in REQUIRED_SLOTS if str(new_slots.get(k, "")).strip())
    pct = min(100, round(filled / len(REQUIRED_SLOTS) * 100))
    return {
        "reply": str(parsed.get("reply", ""))[:1500] if isinstance(parsed, dict) else raw[:1500],
        "slots": new_slots,
        "understanding_pct": pct,
    }


def build_storyboard(profile: dict, brief: dict, history: list[dict]) -> dict[str, Any]:
    context = json.dumps({"product_profile": profile, "brief": brief, "conversation": history[-24:]}, ensure_ascii=False)
    raw = _complete(
        'Create a specific product advertisement storyboard from the brief and conversation. '
        'Preserve product facts. Return ONLY valid JSON: '
        '{"summary":string,"scenes":[{"title":string,"seconds":number,"visual":string,"camera":string,"on_screen_text":string,"product_angle":string}]}. '
        "Scene durations must approximately match the requested duration.",
        [{"role": "user", "content": context}],
        1500,
    )
    res = _parse_json(raw)
    if not isinstance(res, dict) or not isinstance(res.get("scenes"), list) or not res["scenes"]:
        raise HTTPException(502, "AI returned an invalid storyboard.")
    scenes = []
    for s in res["scenes"][:12]:
        if not isinstance(s, dict):
            continue
        scenes.append(
            {k: str(s.get(k, ""))[:1000] for k in ("title", "visual", "camera", "on_screen_text", "product_angle")}
            | {"seconds": max(1, min(60, int(float(s.get("seconds", 3)))))}
        )
    if not scenes:
        raise HTTPException(502, "AI returned an empty storyboard.")
    return {"summary": str(res.get("summary", ""))[:1200], "scenes": scenes}
