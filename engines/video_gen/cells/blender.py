# One isolated Blender process per product hero. Never execute customer-provided scripts.
BLENDER = """
import bpy, json, os, math
from pathlib import Path
cfg=json.loads(os.environ['VOX_RENDER'])
from mathutils import Vector
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(__import__('pathlib').Path('model.glb').resolve()))
sc=bpy.context.scene
pts=[o.matrix_world @ Vector(p) for o in sc.objects if o.type=='MESH' for p in o.bound_box]
lo=Vector(tuple(map(min,zip(*pts))))
hi=Vector(tuple(map(max,zip(*pts))))
center=(lo+hi)/2
radius=max((p-center).length for p in pts)
assert radius>0
bpy.ops.object.camera_add(location=center+radius*Vector((1,-4,1.1)))
cam=sc.camera=bpy.context.object
cam.rotation_euler=(center-cam.location).to_track_quat('-Z','Y').to_euler()
cam.data.type='ORTHO'
cam.data.ortho_scale=radius*4.1
cam.data.clip_start=radius*.001
cam.data.clip_end=radius*500
sc.world=bpy.data.worlds.new('Studio')
sc.world.color=(.17,.16,.15)
for pos,power in [((-3,-3,4),420),((2,2,3),620),((3,-2,1),160)]:
    bpy.ops.object.light_add(type='AREA',location=center+radius*Vector(pos))
    light=bpy.context.object
    light.data.energy=power*radius**2
    light.data.size=radius*3
    light.rotation_euler=(center-light.location).to_track_quat('-Z','Y').to_euler()
sc.render.engine='CYCLES'
sc.render.fps=30
sc.cycles.samples=64
sc.cycles.use_denoising=True
sc.render.resolution_x=720
sc.render.resolution_y=1280
sc.render.resolution_percentage=100
sc.render.image_settings.file_format='PNG'
for i in range(cfg['frames']):
    t=(cfg['start']+i)/max(1,cfg['total']-1)
    angle=math.radians(cfg['yaw']+cfg['orbit']*t)
    cam.location=center+radius*Vector((4*math.sin(angle),-4*math.cos(angle),cfg['height']))
    cam.rotation_euler=(center-cam.location).to_track_quat('-Z','Y').to_euler()
    cam.data.ortho_scale=radius*(4.1+cfg['zoom']*t+max(0,-cfg['zoom']))
    sc.render.filepath=str(Path(cfg['folder'])/f'{i:05}.png')
    bpy.ops.render.render(write_still=True)
"""


def hero(scene=None, start=0, count=1, output=None):
    import tempfile, re

    verify_lock()
    scene = scene or {}
    camera = str(scene.get("camera") or "").lower()
    view = (
        str(scene.get("product_angle") or "").lower()
        + " "
        + camera.replace("pull back", "").replace("pull-back", "")
    )
    yaw = (
        180
        if re.search(r"\b(back|rear)\b", view)
        else -90
        if "left side" in view
        else 90
        if "side" in view
        else 0
    )
    height = (
        400 if "overhead" in view or "top down" in view or "top-down" in view else 1.1
    )
    orbit = (
        (360 if "360" in camera or "turntable" in camera else 45)
        if re.search(r"\b(orbit|orbits|orbiting|turntable|360|arc)\b", camera)
        else 0
    )
    if "counterclockwise" in camera:
        orbit = -orbit
    zoom = (
        -0.7
        if re.search(r"(push|dolly|zoom)[ -]in", camera)
        else 0.7
        if re.search(r"(pull[ -]back|dolly[ -]out|zoom[ -]out)", camera)
        else 0
    )
    if "static" in camera or "locked" in camera:
        orbit = zoom = 0
    frames = count if orbit or zoom else 1
    if output and not orbit and not zoom:
        print(
            "Fixed camera. Verify the requested framing and lighting against the board:",
            camera,
        )
    with open("model.glb", "rb") as stream:
        header = stream.read(20)
        if header[:4] != b"glTF" or header[16:20] != b"JSON":
            raise ValueError("Expected a self-contained GLB")
        meta = json.loads(stream.read(struct.unpack_from("<I", header, 12)[0]))
        for resource in meta.get("buffers", []) + meta.get("images", []):
            if "uri" in resource and not resource["uri"].startswith("data:"):
                raise ValueError("External GLB resources are disabled")
    if shutil.which("blender"):
        cmd = [
            "blender",
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "--python-expr",
            BLENDER,
        ]
    else:
        import importlib.util

        if not importlib.util.find_spec("bpy"):
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "bpy>=4.2,<6"], check=True
            )
        cmd = [sys.executable, "-c", BLENDER]
    with tempfile.TemporaryDirectory() as folder:
        cfg = dict(
            folder=folder,
            start=start,
            total=int(scene.get("seconds", 1)) * 30,
            frames=frames,
            orbit=orbit,
            zoom=zoom,
            yaw=yaw,
            height=height,
        )
        subprocess.run(
            cmd,
            check=True,
            env={**os.environ, "VOX_RENDER": json.dumps(cfg)},
            timeout=600 * frames,
        )
        first = Path(folder) / "00000.png"
        if not output:
            return Image.open(first).convert("RGB")
        inputs = (
            ["-loop", "1", "-framerate", "30", "-i", str(first)]
            if frames == 1
            else ["-framerate", "30", "-i", folder + "/%05d.png"]
        )
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                *inputs,
                "-frames:v",
                str(count),
                "-c:v",
                "libx264",
                "-crf",
                "14",
                "-pix_fmt",
                "yuv420p",
                str(output),
            ],
            check=True,
        )


def render_model(index):
    key, _, seconds, *_ = shots[index]
    path = cache / f"{key}-glb-v2-{data['lock'][:20]}.mp4"
    report = path.with_suffix(".sha256")
    verify_lock()
    cached = (
        path.is_file() and report.is_file() and file_digest(path) == report.read_text()
    )
    if not cached:
        scene = board["scenes"][int(key[5:7]) - 1]
        offset = sum(s[2] for s in shots[:index] if s[0][:7] == key[:7])
        hero(scene, offset * 30, seconds * 30, path)
        report.write_text(file_digest(path))
    return dict(
        path=str(path),
        size=[720, 1280],
        rank=1.0,
        model="Blender GLB",
        digest=file_digest(path),
        cached=cached,
    )
