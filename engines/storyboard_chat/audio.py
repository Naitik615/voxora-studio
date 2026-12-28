"""Shared storyboard audio contract. All cue times are local to the scene."""
import math


def number(value, default, low, high):
    try:
        n = float(value)
    except (TypeError, ValueError):
        n = default
    return round(max(low, min(high, n if math.isfinite(n) else default)), 3)


def normalize_audio(scenes):
    cast = {}
    for scene in scenes:
        source = scene.get("audio")
        if not isinstance(source, dict):
            continue
        duration = float(scene["seconds"])
        audio = {
            "music": str(source.get("music") or "silence")[:240],
            "music_db": number(source.get("music_db"), -22, -60, -14),
            "duck_db": number(source.get("duck_db"), -14, -30, -10),
            "dialogue": [], "effects": [],
        }
        for group in ("dialogue", "effects"):
            cues = source.get(group)
            if not isinstance(cues, list):
                continue
            for row in cues[:12]:
                if not isinstance(row, dict):
                    continue
                start = number(row.get("start"), 0, 0, duration)
                end = number(row.get("end"), duration, start, duration)
                if end <= start:
                    continue
                cue = dict(start=start, end=end)
                if group == "dialogue":
                    speaker = str(row.get("speaker") or "Narrator").strip()[:60]
                    line = str(row.get("text") or "").strip()[:400]
                    if not line:
                        continue
                    voice = str(row.get("voice") or "neutral").lower()
                    if voice not in ("male", "female", "neutral"):
                        voice = "neutral"
                    speaker, voice = cast.setdefault(speaker.casefold(), (speaker, voice))
                    cue.update(speaker=speaker, voice=voice, text=line,
                               delivery=str(row.get("delivery") or "")[:140],
                               language=str(row.get("language") or "en-IN")[:24])
                else:
                    effect = str(row.get("cue") or "").strip()[:100]
                    if not effect:
                        continue
                    cue.update(cue=effect, db=number(row.get("db"), -24, -60, -12))
                audio[group].append(cue)
            audio[group].sort(key=lambda cue: cue["start"])
        scene["audio"] = audio
    return scenes
