# Supply recorded assets by number or a single finished mix.wav.
assets = {}
for scene in board["scenes"]:
    audio = scene.get("audio") or {}
    if str(audio.get("music", "")).strip().lower() not in (
        "",
        "none",
        "silence",
        "off",
    ):
        assets["score"] = "score.wav"
    for cue in audio.get("effects", []):
        assets.setdefault(cue["cue"], f"effect-{len(assets) + 1:02}.wav")
    for line in audio.get("dialogue", []):
        assets.setdefault(
            (line["speaker"], line["voice"], line["text"]),
            f"line-{len(assets) + 1:02}.wav",
        )
print("Audio folder", root)
for label, file in assets.items():
    print(file, label)
