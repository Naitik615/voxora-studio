import gc, tempfile, hashlib, time
from PIL import Image, ImageOps
from IPython.display import Video,display
def clear():
    gc.collect()
    torch.cuda.empty_cache()

def setup():
    global pipe,embeddings
    if MODE=='Preview':return
    import torch as pt
    assert pt.cuda.is_available(),"Select a T4 GPU runtime."
    clear()
    if MODE=='SVD':
        from diffusers import StableVideoDiffusionPipeline
        pipe=StableVideoDiffusionPipeline.from_pretrained("stabilityai/stable-video-diffusion-img2vid-xt",torch_dtype=pt.float16,variant="fp16",use_safetensors=True).to("cuda")
        pipe.unet.enable_forward_chunking()
        return
    from transformers import AutoTokenizer,UMT5EncoderModel,BitsAndBytesConfig
    from diffusers import WanImageToVideoPipeline
    repo=globals().get("VIDEO_REPO","engineerA314/Wan2.1-Fun-V1.1-1.3B-InP-Diffusers")
    cinema=repo=="Wan-AI/Wan2.2-I2V-A14B-Diffusers"
    high=cinema or repo=="Wan-AI/Wan2.2-TI2V-5B-Diffusers"
    tokenizer=AutoTokenizer.from_pretrained(repo,subfolder="tokenizer")
    options={} if high else {"quantization_config":BitsAndBytesConfig(load_in_8bit=True)}
    encoder=UMT5EncoderModel.from_pretrained(repo,subfolder="text_encoder",
        torch_dtype=pt.bfloat16 if high else pt.float16,
        device_map={"":0},use_safetensors=True,**options).eval()
    embeddings={}
    active=[shot for shot in shots if "verify_lock" not in globals() or data["plan"][int(shot[0][5:7])-1]["source"]!="model"]
    for line in dict.fromkeys([negative]+[shot[3]+style for shot in active]):
        tokens=tokenizer(line,return_tensors='pt').to('cuda')
        if tokens.input_ids.shape[1]>512:
            raise ValueError("Shorten this motion prompt to 512 tokens including style: "+line)
        with pt.no_grad():
            enc=encoder(**tokens).last_hidden_state.float()
            if not pt.isfinite(enc).all():raise ValueError("Non-finite prompt embeddings. Check the selected model and runtime.")
            embeddings[line]=pt.nn.functional.pad(enc,(0,0,0,max(128,enc.shape[1])-enc.shape[1])).cpu()
    del encoder,tokenizer,tokens,enc
    clear()
    if cinema:
        from diffusers import WanTransformer3DModel
        def load_expert(folder):
            expert=WanTransformer3DModel.from_pretrained(repo,subfolder=folder,
                torch_dtype=pt.bfloat16,low_cpu_mem_usage=True,use_safetensors=True)
            expert.enable_layerwise_casting(storage_dtype=pt.float8_e4m3fn,compute_dtype=pt.bfloat16)
            return expert
        # Load and compress one expert at a time. Keep the repo's scheduler and switching boundary.
        candidate=WanImageToVideoPipeline.from_pretrained(repo,tokenizer=None,text_encoder=None,
            transformer=load_expert("transformer"),transformer_2=load_expert("transformer_2"),
            torch_dtype=pt.bfloat16,low_cpu_mem_usage=True,use_safetensors=True)
        if candidate.transformer_2 is None or candidate.config.boundary_ratio is None:
            raise RuntimeError("Missing Wan A14B expert or switch point")
        candidate.vae.to(dtype=pt.float32)
    elif high:
        from diffusers import AutoencoderKLWan, WanTransformer3DModel, UniPCMultistepScheduler
        # The 5B checkpoint defaults to text-to-video. Explicitly enable first-frame conditioning.
        transformer=WanTransformer3DModel.from_pretrained(repo,subfolder="transformer",torch_dtype=pt.bfloat16,
            low_cpu_mem_usage=True,use_safetensors=True)
        vae=AutoencoderKLWan.from_pretrained(repo,subfolder="vae",torch_dtype=pt.float32,use_safetensors=True)
        scheduler=UniPCMultistepScheduler.from_pretrained(repo,subfolder="scheduler")
        candidate=WanImageToVideoPipeline(tokenizer=None,text_encoder=None,transformer=transformer,
            scheduler=scheduler,vae=vae,expand_timesteps=True)
    else:
        candidate=WanImageToVideoPipeline.from_pretrained(repo,text_encoder=None,tokenizer=None,
            torch_dtype=pt.float32,use_safetensors=True,low_cpu_mem_usage=True)
        candidate.vae.to(dtype=pt.float32)
    candidate.vae.enable_tiling()
    if high and OFFLOAD:
        candidate.enable_model_cpu_offload()
    else:
        candidate.to("cuda")
    pipe=candidate
    print("Wan ready. Prompt encoder released.")
if MODE!='Preview':
    import torch
    globals().pop("pipe",None)
    if "SIZES" not in globals():setup()

recovered = {}

class InvalidTake(ValueError):
    pass

def validate_frames(frames,key):
    def rgb(frame):
        if isinstance(frame,Image.Image):
            return frame.convert("RGB")
        a=np.asarray(frame)
        if a.ndim!=3 or a.shape[-1]!=3:
            raise InvalidTake(f"{key}: unexpected RGB frame shape {a.shape}")
        if np.issubdtype(a.dtype,np.floating):
            if not np.isfinite(a).all():
                raise InvalidTake(f"{key}: non-finite pixels")
            # Wan returns normalised RGB floats. Restore byte scale before validation.
            if a.min()>=0 and a.max()<=1:
                a=a*255
            a=np.rint(a)
        return Image.fromarray(np.clip(a,0,255).astype(np.uint8)).convert("RGB")
    frames=[rgb(f) for f in frames]
    # Spatial variation per channel also catches solid coloured frames.
    bad=[i for i,f in enumerate(frames) if
         np.asarray(f,dtype=np.float32).std(axis=(0,1)).max()<3]
    if len(frames)<3 or len(bad)>1:
        raise InvalidTake(f"{key}: {len(bad)}/{len(frames)} low-detail frames, indices {bad}. Take rejected.")
    if bad:
        i=bad[0]
        frames[i]=(frames[1].copy() if i==0 else frames[-2].copy() if i==len(frames)-1
                   else Image.blend(frames[i-1],frames[i+1],.5))
        if np.asarray(frames[i],dtype=np.float32).std(axis=(0,1)).max()<3:
            raise InvalidTake(f"{key}: could not repair frame {i}")
        print(key,"repaired one low-detail frame at index",i)
    return frames

def infer(shot,seed,w,h,chunk):
    key,ref,duration,action,motion,_,end=shot
    saved=recovered.pop((key,seed,w,h),None)
    if saved is not None:
        print("Reusing recovered frames for",key)
        return saved
    def check_step(pipeline,step,timestep,kwargs):
        if not torch.isfinite(kwargs["latents"]).all().item():
            raise InvalidTake(f"{key}: non-finite latents at step {step+1}")
        return kwargs
    def load(k):return ImageOps.fit(Image.open(k+'.jpg').convert('RGB'),(w,h),method=Image.Resampling.LANCZOS)
    rng=torch.Generator(device='cuda').manual_seed(seed)
    with torch.no_grad():
        if MODE=="Wan":
            n=4*round(duration*globals().get("NATIVE_FPS",12)/4)+1
            args=dict(image=load(ref),width=w,height=h,num_frames=n,generator=rng,
                prompt_embeds=embeddings[action+style].cuda(),negative_prompt_embeds=embeddings[negative].cuda(),
                output_type="pil",num_inference_steps=globals().get("STEPS",40),guidance_scale=5.0,callback_on_step_end=check_step)
            if globals().get("VIDEO_REPO")=="Wan-AI/Wan2.2-I2V-A14B-Diffusers":
                args.update(guidance_scale=3.5,guidance_scale_2=3.5)
            if end:args["last_image"]=load(end)
            frames=pipe(**args).frames[0]
        else:
            frames=pipe(load(ref),width=w,height=h,num_frames=25,fps=7,generator=rng,
                motion_bucket_id=motion,noise_aug_strength=.012,num_inference_steps=28,decode_chunk_size=chunk).frames[0]
            frames=frames[:min(25,round(duration*7)+1)]
    return validate_frames(frames,key)

def score(frames,ref):
    # Relative ranking only. Track motion, jitter, brightness and similarity to the approved reference.
    gray=lambda im:cv2.cvtColor(np.array(im.resize((144,256))),cv2.COLOR_RGB2GRAY)
    target=gray(Image.open(ref+'.jpg').convert('RGB'))
    seq=[gray(im) for im in frames]
    sims=[float(cv2.matchTemplate(im,target,cv2.TM_CCOEFF_NORMED)[0,0]) for im in seq]
    delta=np.abs(np.diff(np.array(seq,dtype=np.float32),axis=0)).mean(axis=(1,2))
    return round(float(np.percentile(sims,20)+.15*min(1,np.mean(delta)/3)-.012*np.std(delta)-.01*max(0,np.max(delta)-15)),4)

def encode(frames,count,path):
    with tempfile.TemporaryDirectory() as tmp:
        for i,frame in enumerate(list(frames)+[frames[-1]]*4):frame.save(Path(tmp)/f'{i:03}.png')
        temp=Path(tmp)/'take.mp4'
        subprocess.run(['ffmpeg','-v','error','-y','-framerate',f'{(len(frames)-1)*30}/{count}','-i',tmp+'/%03d.png',
         '-vf','format=yuv420p,minterpolate=fps=30:mi_mode=mci:mc_mode=aobmc:vsbmc=1:scd=none'+(',scale=720:1280:flags=lanczos,setsar=1' if 'verify_lock' in globals() else ''),
         '-frames:v',str(count),'-c:v','libx264','-crf','14','-preset','fast',str(temp)],check=True)
        actual=subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=nb_frames','-of','csv=p=0',str(temp)])
        assert int(actual)==count
        shutil.copyfile(temp,path)

def take(shot,seed,*,resume_only=None):
    key,ref,duration,*_=shot
    sizes=globals().get("SIZES",[(448,800,3),(368,656,2),(288,512,1)]) if MODE=='Wan' else [(576,1024,3),(432,768,2),(288,512,1)]
    config=(MODE,shot,seed,style,negative,globals().get("STEPS",40),sizes,globals().get("VIDEO_REPO"),globals().get("NATIVE_FPS",12),3)
    tag=hashlib.sha256(str(config).encode()+Path(ref+".jpg").read_bytes()).hexdigest()[:20]
    path=cache/f'{key}-{tag}.mp4'
    report=path.with_suffix('.json')
    last=path.with_suffix('.jpg')
    if path.exists() and report.exists() and last.exists():
        try:
            row=json.loads(report.read_text())
            if (row["digest"]==hashlib.sha256(path.read_bytes()).hexdigest()
                and row["last_digest"]==hashlib.sha256(last.read_bytes()).hexdigest()):
                return dict(row,path=str(path),cached=True)
        except (KeyError,ValueError,TypeError):
            pass
    if resume_only is None and globals().get("pipe") is None:
        setup()
    start=time.monotonic()
    if resume_only is not None:
        w,h,frames=resume_only
        sizes=[]
    for w,h,chunk in sizes:
        clear()
        try:
            print(key,seed,w,h,flush=True)
            frames=infer(shot,seed,w,h,chunk)
            break
        except InvalidTake as exc:
            if (w,h,chunk)!=sizes[0]:
                raise InvalidTake(f"{exc} Stop here. Inspect the input and retry with the ordered model.") from exc
            print(exc,"Retrying once at the next smaller size.")
        except torch.cuda.OutOfMemoryError:
            if chunk==1:raise
            print("Retrying with smaller frames")
        if MODE=='SVD':pipe.vae.to(dtype=torch.float16)
    rating=score(frames,ref)
    encode(frames,round(duration*30),path)
    row=dict(path=str(path),seed=seed,rank=rating,size=[w,h],elapsed=round(time.monotonic()-start,1))
    frames[-1].save(last,quality=98)
    row.update(digest=hashlib.sha256(path.read_bytes()).hexdigest(),
               last_digest=hashlib.sha256(last.read_bytes()).hexdigest(),
               cached=False,model=globals().get("VIDEO_REPO",MODE),native_fps=globals().get("NATIVE_FPS",12),steps=globals().get("STEPS",40))
    tmp_report=report.with_suffix(".tmp")
    tmp_report.write_text(json.dumps(row))
    tmp_report.replace(report)
    return row
