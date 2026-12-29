import hashlib


def file_digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def verify_lock():
    manifest = dict(
        board=board, shots=shots, plan=data["plan"], model_digest=data["model_digest"]
    )
    if (
        hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        != data["lock"]
    ):
        raise ValueError(
            "The approved storyboard or shot list changed. Restore the original notebook data."
        )
    if data["model_digest"]:
        if (
            not Path("model.glb").is_file()
            or file_digest("model.glb") != data["model_digest"]
        ):
            raise ValueError(
                "Missing or changed model.glb. Use the exact file downloaded for this order."
            )


def verify_cut():
    if len(audit) != len(shots) or len(clips) != len(shots):
        raise ValueError("Missing shots")
    for shot, row, clip in zip(shots, audit, clips):
        chosen = row["takes"][row["selected"] - 1]
        if (
            shot[0] != row["shot"]
            or Path(chosen["path"]) != clip
            or file_digest(clip) != chosen["digest"]
        ):
            raise ValueError("Reordered or changed clip: " + shot[0])
        if (
            data["plan"][int(shot[0][5:7]) - 1]["source"] == "model"
            and chosen.get("model") != "Blender GLB"
        ):
            raise ValueError("Product shot must use the submitted mesh")
        probe = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=nb_frames,avg_frame_rate",
                    "-of",
                    "json",
                    str(clip),
                ]
            )
        )["streams"][0]
        if int(probe["nb_frames"]) != 30 * shot[2] or probe["avg_frame_rate"] != "30/1":
            raise ValueError("Clip timing mismatch: " + shot[0])


if (
    data["model_digest"]
    and not Path("model.glb").exists()
    and data["model"] != "external"
):
    Path("model.glb").write_bytes(base64.b64decode(data["model"], validate=True))
verify_lock()
