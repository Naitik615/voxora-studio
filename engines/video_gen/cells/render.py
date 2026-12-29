clips = []
audit = []
for index, shot in enumerate(shots):
    key = shot[0]
    print(f"{index + 1}/{len(shots)} · {key} · {shot[2]}s", flush=True)
    rows = []
    direct = data["plan"][int(key[5:7]) - 1]["source"] == "model"
    for attempt in range(1 if direct else TAKES):
        row = render_model(index) if direct else take(shot, shot[5] + attempt * 1001)
        rows.append(row)
        print(
            "Take",
            attempt + 1,
            row["size"],
            "score",
            row["rank"],
            "cached" if row["cached"] else "new",
        )
        display(Video(row["path"], embed=True, width=200))
    pick = PICKS.get(key, 1 + max(range(len(rows)), key=lambda i: rows[i]["rank"]))
    if not 1 <= pick <= len(rows):
        raise ValueError("Invalid take for " + key)
    selected = Path(rows[pick - 1]["path"])
    clips.append(selected)
    if (
        not direct
        and index + 1 < len(shots)
        and shots[index + 1][1].startswith(key.split("_")[0] + "_end")
    ):
        shutil.copyfile(selected.with_suffix(".jpg"), shots[index + 1][1] + ".jpg")
    audit.append(dict(shot=key, selected=pick, takes=rows))
    Path("takes.json").write_text(json.dumps(audit, indent=2))
