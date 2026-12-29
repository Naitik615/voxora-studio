# One isolated Blender process per product hero. Never execute customer-provided scripts.
BLENDER = """
import bpy, mathutils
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
cam.data.clip_end=radius*30
sc.world=bpy.data.worlds.new('Studio')
sc.world.color=(.17,.16,.15)
for pos,power in [((-3,-3,4),420),((2,2,3),620),((3,-2,1),160)]:
    bpy.ops.object.light_add(type='AREA',location=center+radius*Vector(pos))
    light=bpy.context.object
    light.data.energy=power*radius**2
    light.data.size=radius*3
    light.rotation_euler=(center-light.location).to_track_quat('-Z','Y').to_euler()
sc.render.engine='CYCLES'
sc.cycles.samples=24
sc.render.resolution_x=720
sc.render.resolution_y=1280
sc.render.resolution_percentage=100
sc.render.filepath=str(__import__('pathlib').Path('hero.png').resolve())
bpy.ops.render.render(write_still=True)
"""


def hero():
    if data["model"] != "external":
        Path("model.glb").write_bytes(base64.b64decode(data["model"]))
    if not Path("model.glb").exists():
        raise FileNotFoundError(
            "Download the GLB from the desk and place model.glb in " + str(root)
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
    subprocess.run(cmd, check=True, timeout=600)
    return Image.open("hero.png").convert("RGB")
