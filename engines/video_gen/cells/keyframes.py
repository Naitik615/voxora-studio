import gc, hashlib, struct
from PIL import Image, ImageOps
from IPython.display import display


def make_frames():
    painter = None
    cast = {}
    mesh = None
    for i, plan in enumerate(data["plan"], 1):
        name = f"scene{i:02}.jpg"
        source = plan["source"]
        actor = plan["cast"]
        product = Image.open(f"ref{plan['photo']}.jpg").convert("RGB")
        if data["model"] and source == "scene":
            if mesh is None:
                mesh = FRAME_TOOLS["model"]()
                print(
                    "Submitted model reference for generated interactions. Inspect for changes."
                )
                display(ImageOps.contain(mesh, (225, 400)))
            product = mesh
        stamp = Path(name + ".sha256")
        if (
            source == "model"
            or not Path(name).exists()
            or not stamp.exists()
            or stamp.read_text() != data["lock"] + file_digest(name)
        ):
            if source == "photo":
                image = ImageOps.pad(
                    product, (720, 1280), color=product.resize((1, 1)).getpixel((0, 0))
                )
            elif source == "model":
                image = FRAME_TOOLS["model"](board["scenes"][i - 1])
            else:
                image, painter = FRAME_TOOLS["scene"](
                    painter, plan, actor, cast, product, name, source
                )
            if np.asarray(image).std() < 3:
                raise ValueError("Blank reference, inspect " + name)
            image.convert("RGB").save(name, quality=97)
            stamp.write_text(data["lock"] + file_digest(name))
        image = Image.open(name).convert("RGB")
        if actor:
            cast.setdefault(actor, image)
        print(name, source, plan["keyframe"])
        display(ImageOps.contain(image, (225, 400)))
    if painter is not None:
        painter.maybe_free_model_hooks()


def verify_references():
    for i in range(1, len(data["plan"]) + 1):
        name = f"scene{i:02}.jpg"
        if Path(name + ".sha256").read_text() != data["lock"] + file_digest(name):
            raise ValueError("Changed scene reference. Rerun keyframes: " + name)


globals().pop("pipe", None)
gc.collect()
torch.cuda.empty_cache()
make_frames()
gc.collect()
torch.cuda.empty_cache()
