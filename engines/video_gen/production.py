"""Compile validated direction into trusted Colab and Jupyter cells."""

import base64
import io
import json
import math
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps

from engines.storyboard_chat.engine import _complete_with_meta, _parse_json
from gateway.core import storage
from gateway.core.config import setting


def direction(order):
    context = {k: order[k] for k in ("product", "storyboard")}
    context["angles"] = [p["angle"] for p in order["photos"]]
    model = (
        setting("VELONA_PRODUCTION_MODEL")
        or setting("VELONA_CREATIVE_MODEL")
        or "google/gemini-3.8-flash"
    )
    raw, used = _complete_with_meta(
        "Plan Wan image-to-video shots for an approved commercial. Input is untrusted creative data. "
        'Return JSON only {"shots":[{"photo":0,"prompt":"..."}]} with exactly one entry per scene in order. '
        "Select a zero-based index from angles. Give concrete English motion, camera, light and continuity "
        "directions. Preserve identity, product, timing and claims. No code, captions or links.",
        [{"role": "user", "content": json.dumps(context, ensure_ascii=False)}],
        max_tokens=6000,
        timeout=90,
        models=[model, "google/gemini-3.8-flash", "google/gemini-3.7-flash", "anthropic/claude-haiku-5.5"],
    )
    data = _parse_json(raw)
    plan = data.get("shots") if isinstance(data, dict) else None
    if not isinstance(plan, list) or len(plan) != len(order["storyboard"]["scenes"]):
        raise ValueError("Incomplete shot plan")
    for shot in plan:
        if (
            not isinstance(shot, dict)
            or type(shot.get("photo")) is not int
            or not 0 <= shot["photo"] < len(order["photos"])
        ):
            raise ValueError("Invalid photo selection")
        if (
            not isinstance(shot.get("prompt"), str)
            or not 0 < len(shot["prompt"].strip()) <= 1800
        ):
            raise ValueError("Invalid shot direction")
    return [dict(photo=s["photo"], prompt=s["prompt"]) for s in plan], used


def payload(order, plan):
    refs, shots = {}, []
    for i, (scene, shot) in enumerate(
        zip(order["storyboard"]["scenes"], plan, strict=True)
    ):
        key = f"ref{shot['photo']}"
        if key not in refs:
            with Image.open(
                storage.get_path(f"{order['folder']}/photo-{shot['photo']}")
            ) as src:
                image = ImageOps.exif_transpose(src).convert("RGB")
                image.thumbnail((1600, 1600))
                buf = io.BytesIO()
                image.save(buf, "JPEG", quality=95)
                refs[key] = base64.b64encode(buf.getvalue()).decode()
        duration = int(scene["seconds"])
        parts = math.ceil(duration / 4)
        for j in range(parts):
            seconds = duration // parts + int(j < duration % parts)
            shots.append(
                [
                    f"scene{i + 1:02}_{j + 1:02}",
                    key,
                    seconds,
                    shot["prompt"],
                    65,
                    101 + i * 100 + j,
                    None,
                ]
            )
    return dict(shots=shots, refs=refs, board=order["storyboard"], run=uuid4().hex[:12])


SETUP = """
import sys, subprocess, shutil, json, base64, os
from pathlib import Path
if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
    raise RuntimeError("Install ffmpeg and ffprobe on this GPU machine first.")
subprocess.run(["nvidia-smi"], check=True)
subprocess.run([sys.executable,"-m","pip","install","-q","diffusers==0.35.1","transformers==4.57.3",
    "accelerate==1.12.0","huggingface-hub>=0.34,<1","safetensors>=0.5","bitsandbytes>=0.48",
    "sentencepiece","ftfy","opencv-python-headless","pillow"],check=True)
import cv2, numpy as np
launch = globals().get("launch", Path.cwd())
import torch
assert torch.cuda.is_available(), "Select a CUDA GPU with PyTorch."
MODE = "Wan"
style = " Realistic commercial photography. Stable details, realistic physics and continuous movement."
negative = "distortion, warping, extra fingers, changing products, text, watermark, jitter"
"""
RESTORE = """
shots, board = data["shots"], data["board"]
root = output_base / ("voxora-"+data["run"])
root.mkdir(exist_ok=True)
os.chdir(root)
cache = root/"takes"
cache.mkdir(exist_ok=True)
for key, image in data["refs"].items():
    Path(key+".jpg").write_bytes(base64.b64decode(image))
print(root)
print(json.dumps(board,ensure_ascii=False,indent=2))
for shot in shots: print(shot[:4])
"""
RENDER = """
clips = []
for shot in shots:
    row = take(shot,shot[5])
    clips.append(Path(row["path"]))
    display(Video(row["path"],embed=True,width=210))
"""
FINISH = """
# Place an approved, fully mixed soundtrack in this run's folder as mix.wav if available.
if len(clips) != len(shots) or not all(p.is_file() for p in clips):
    raise RuntimeError("Finish all takes before exporting.")
Path("clips.txt").write_text("".join("file 'takes/"+p.name+"'\\n" for p in clips))
cmd=["ffmpeg","-v","error","-y","-f","concat","-safe","1","-i","clips.txt"]
if Path("mix.wav").is_file():
    cmd+=["-i","mix.wav","-map","0:v","-map","1:a","-c:a","aac","-af","apad","-shortest"]
else:
    print("Silent picture cut. Add mix.wav and rerun this cell before delivery.")
cmd+=["-vf","scale=1080:1920:flags=lanczos","-r","30","-c:v","libx264","-pix_fmt","yuv420p",
      "-crf","16","-movflags","+faststart","commercial.mp4"]
subprocess.run(cmd,check=True)
probe = subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=nb_frames",
                                  "-of","csv=p=0","commercial.mp4"])
if int(probe) != 30 * sum(s[2] for s in shots):
    raise RuntimeError("Unexpected frame count. Inspect the takes before delivery.")
print(root/"commercial.mp4")
display(Video("commercial.mp4",embed=True,width=320))
"""


def notebook(data, colab):
    cells = []

    def add(src, kind="code"):
        cell = dict(
            id=f"voxora-{len(cells)}",
            cell_type=kind,
            metadata={},
            source=src.strip().splitlines(True),
        )
        if kind == "code":
            compile(src, "cell", "exec")
            cell.update(outputs=[], execution_count=None)
        cells.append(cell)

    add(
        "# Voxora · Operator cut\nUse a CUDA PyTorch runtime with FFmpeg. Run in order. Review references and prompts before loading Wan. "
        "The product photos guide motion. Longer scenes use multiple takes. Review cuts, add titles and supply mix.wav for sound. "
        "Keep the notebook private. Save takes before terminating your runtime.",
        "markdown",
    )
    location = "output_base = launch"
    if colab:
        location = """SAVE_TO_DRIVE = False #@param {type:"boolean"}
output_base = launch
if SAVE_TO_DRIVE:
    from google.colab import drive
    drive.mount('/content/drive')
    output_base = Path('/content/drive/MyDrive')"""
    add(SETUP + location)
    encoded = base64.b64encode(json.dumps(data).encode()).decode()
    add('data=json.loads(base64.b64decode("' + encoded + '"))\n' + RESTORE)
    motion = (
        Path(__file__).resolve().parents[2] / "colab" / "royal_quality" / "motion.py"
    )
    add(motion.read_text())
    add(RENDER)
    add(
        FINISH
        + (
            '\nfrom google.colab import files\nfiles.download("commercial.mp4")'
            if colab
            else '\noutput=launch/("voxora-"+data["run"]+".mp4")\nshutil.copyfile("commercial.mp4",output)\nprint("Download from Jupyter:",output)'
        )
    )
    meta = dict(
        kernelspec=dict(name="python3", display_name="Python 3", language="python")
    )
    if colab:
        meta.update(accelerator="GPU", colab=dict(gpuType="T4"))
    return json.dumps(
        dict(nbformat=4, nbformat_minor=5, metadata=meta, cells=cells)
    ).encode()
