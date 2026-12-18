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
