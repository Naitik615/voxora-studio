import gc, hashlib, struct
from PIL import Image, ImageOps
from IPython.display import display


def make_frames():
    painter = None
    cast = {}
    for i, plan in enumerate(data["plan"], 1):
        name = f"scene{i:02}.jpg"
        source = plan["source"]
        actor = plan["cast"]
        if data["model"]:
            product = Image.new("RGB", (720, 1280), "#777777")
            if source == "photo":
                raise ValueError(
                    "Photo routing is disabled when the submitted GLB is present."
                )
            if source == "scene":
                product = FRAME_TOOLS["model"](board["scenes"][i - 1])
                print(
                    "GLB reference for this interaction. Generated frames still need visual review."
                )
                display(ImageOps.contain(product, (225, 400)))
        else:
            product = Image.open(f"ref{plan['photo']}.jpg").convert("RGB")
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
