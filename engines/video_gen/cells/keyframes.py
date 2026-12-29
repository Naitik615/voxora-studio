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
        product = Image.open(f"ref{plan['photo']}.jpg").convert("RGB")
        if not Path(name).exists():
            if source == "photo":
                image = ImageOps.pad(
                    product, (720, 1280), color=product.resize((1, 1)).getpixel((0, 0))
                )
            elif source == "model":
                image = FRAME_TOOLS["model"]()
            else:
                image, painter = FRAME_TOOLS["scene"](
                    painter, plan, actor, cast, product, name, source
                )
            if np.asarray(image).std() < 3:
                raise ValueError("Blank reference, inspect " + name)
            image.convert("RGB").save(name, quality=97)
        image = Image.open(name).convert("RGB")
        if actor:
            cast.setdefault(actor, image)
        print(name, source, plan["keyframe"])
        display(ImageOps.contain(image, (225, 400)))
    if painter is not None:
        painter.maybe_free_model_hooks()


globals().pop("pipe", None)
gc.collect()
torch.cuda.empty_cache()
make_frames()
gc.collect()
torch.cuda.empty_cache()
