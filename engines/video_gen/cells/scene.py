def make_scene(painter, plan, actor, cast, product, name, source):
    if painter is None:
        from diffusers import StableDiffusionXLPipeline
        from transformers import CLIPVisionModelWithProjection

        vision = CLIPVisionModelWithProjection.from_pretrained(
            "h94/IP-Adapter",
            subfolder="models/image_encoder",
            torch_dtype=torch.float16,
            use_safetensors=True,
        )
        painter = StableDiffusionXLPipeline.from_pretrained(
            "stabilityai/stable-diffusion-xl-base-1.0",
            variant="fp16",
            torch_dtype=torch.float16,
            use_safetensors=True,
            image_encoder=vision,
        )
        painter.load_ip_adapter(
            "h94/IP-Adapter",
            subfolder="sdxl_models",
            weight_name="ip-adapter-plus_sdxl_vit-h.safetensors",
            image_encoder_folder=None,
        )
        painter.enable_model_cpu_offload()
        painter.enable_vae_tiling()
    anchor = cast.get(actor)
    guide = anchor if anchor is not None else product
    scale = 0.42 if anchor is not None else (0.0 if source == "person" else 0.33)
    if source == "scene" and anchor is not None:
        guide = [anchor, product]
        scale = 0.48
    painter.set_ip_adapter_scale(scale)
    seed = int(hashlib.sha256((actor or name).encode()).hexdigest()[:8], 16)
    image = painter(
        prompt=plan["keyframe"] + ", natural commercial photograph, realistic anatomy",
        negative_prompt="text, watermark, duplicate limbs, malformed hands, distorted face",
        ip_adapter_image=guide if isinstance(guide, Image.Image) else [guide],
        width=576,
        height=1024,
        num_inference_steps=32,
        guidance_scale=5.5,
        generator=torch.Generator(device="cpu").manual_seed(seed),
    ).images[0]
    return image, painter
