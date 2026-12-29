from PIL import Image, ImageFont, ImageDraw

if len(clips) != len(shots) or not all(p.is_file() for p in clips):
    raise RuntimeError("Complete all shots before export.")
track = None
if Path("mix.wav").exists():
    track = "mix.wav"
elif assets and all(Path(p).is_file() for p in assets.values()):
    mix_storyboard(board, assets, "mix.m4a")
    track = "mix.m4a"
if not track:
    print(
        "SILENT PROOF ONLY. Supply mix.wav or all listed recordings, then rerun this cell."
    )


# Overlay approved copy as pixels, never as executable FFmpeg expressions.
def title_card(text, filename):
    image = Image.new("RGBA", (1080, 1920))
    draw = ImageDraw.Draw(image)
    fontpath = next(
        (
            str(p)
            for p in [
                root / "brand.ttf",
                Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            ]
            if p.exists()
        ),
        None,
    )
    for size in range(58, 21, -2):
        font = (
            ImageFont.truetype(fontpath, size)
            if fontpath
            else ImageFont.load_default(size=size)
        )
        lines = [""]
        for word in text.split():
            line = (lines[-1] + " " + word).strip()
            if draw.textlength(line, font=font) > 880 and lines[-1]:
                lines.append(word)
            else:
                lines[-1] = line
        if len(lines) <= 5 and max(draw.textlength(l, font=font) for l in lines) <= 880:
            break
    else:
        raise ValueError("Shorten the title: " + text[:70])
    top = 1510 - len(lines) * (size + 14)
    draw.rounded_rectangle(
        (70, top - 24, 1010, 1530), radius=30, fill=(10, 12, 18, 186)
    )
    for i, line in enumerate(lines):
        draw.text(
            (540, top + i * (size + 14)), line, font=font, anchor="mt", fill="white"
        )
    image.save(filename)


Path("clips.txt").write_text("".join("file 'takes/" + p.name + "'\n" for p in clips))
cmd = ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "1", "-i", "clips.txt"]
graph = ["[0:v]scale=1080:1920:flags=lanczos,setsar=1,fps=30[v0]"]
start = n = 0
for i, scene in enumerate(board["scenes"]):
    end = start + int(scene["seconds"])
    text = str(scene.get("on_screen_text") or "").strip(" '\"")
    if text.lower() not in ("", "none", "n/a", "null", "-"):
        file = f"title{i}.png"
        title_card(text, file)
        cmd += ["-i", file]
        graph.append(
            f"[v{n}][{n + 1}:v]overlay=enable='gte(t,{start})*lt(t,{end})'[v{n + 1}]"
        )
        n += 1
    start = end
if track:
    cmd += ["-i", track]
cmd += ["-filter_complex", ";".join(graph), "-map", f"[v{n}]"]
if track:
    cmd += ["-map", f"{n + 1}:a", "-c:a", "aac", "-af", "apad", "-shortest"]
output_name = "commercial.mp4" if track else "silent-preview.mp4"
cmd += [
    "-t",
    str(start),
    "-c:v",
    "libx264",
    "-pix_fmt",
    "yuv420p",
    "-crf",
    "16",
    "-movflags",
    "+faststart",
    output_name,
]
subprocess.run(cmd, check=True)
probe = json.loads(
    subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", output_name]
    )
)
video = next(s for s in probe["streams"] if s["codec_type"] == "video")
if int(video["nb_frames"]) != 30 * start or (
    track and not any(s["codec_type"] == "audio" for s in probe["streams"])
):
    raise RuntimeError(
        "Unexpected output timing or missing soundtrack. Inspect before sending."
    )
Path("report.json").write_text(
    json.dumps(dict(duration=start, audio=track, shots=audit, video=video), indent=2)
)
print(root / output_name)
display(Video(output_name, embed=True, width=320))
