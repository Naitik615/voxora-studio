# Voxora production desk

## Enable the operator account

1. Sign in to Voxora with your operator account. Open /api/me on the signed-in gateway origin and copy the id. You can also look up the verified account in voxora_v2.users.
2. On the gateway set VOXORA_ADMIN_IDS to that account UUID. Use commas for multiple operators. Leaving it empty denies all access. Do not set this on Vercel.
3. Configure VELONA_API_KEY and optionally VELONA_PRODUCTION_MODEL. The planner uses VELONA_CREATIVE_MODEL or google/gemini-2.5-flash by default. It must accept visual inputs. It receives the approved storyboard, product description, profile, angles and numbered thumbnails of the submitted photographs. No API keys go into the notebooks.
4. Use a single gateway process with PostgreSQL, persistent VOXORA_MEDIA_DIR storage and FFmpeg on PATH. Include colab/royal_quality/motion.py, engines/video_gen/audio_mix.py and engines/video_gen/cells/ with the gateway source. Configure SMTP or Resend and VOXORA_PUBLIC_URL. Set VOXORA_TEST_MODE=false and configure Razorpay before taking real payments. Keep the media directory private and outside static hosting.
5. Deploy the gateway and web build together. Reload the signed-in operator account and choose **Production**. Existing automatic orders stay on their original path. Newly submitted requests enter the desk. The queue refreshes every ten seconds.

## Quality and pricing

The customer chooses a tier, locks a quote and explicitly checks the generation confirmation. The server validates the quote ID, records who confirmed it and when, and keeps the price for checkout after preview acceptance. Requote old unsubmitted orders that lack a quote ID. Changing quality requires a new quote and fresh confirmation.

| Tier | Model | Default price | Notebook requirements |
| --- | --- | --- | --- |
| Standard | Wan 2.1 Fun 1.3B | Base | 16 GB VRAM |
| High | Wan 2.2 TI2V 5B | 140% | 24 GB VRAM and 24 GB host RAM, BF16 |
| Cinema | Wan 2.2 I2V A14B | 250% | 24 GB VRAM and 64 GB host RAM, BF16 compute and FP8 weight storage |

Set VOXORA_HIGH_PERCENT and VOXORA_CINEMA_PERCENT on the gateway to adjust future quotes. These are price settings, not measured rental costs. Before taking real payments, benchmark actual peak VRAM, host memory, runtime and cost with both experts on your rental image. These profiles are deployment targets, not verified memory guarantees.

## Process a request

1. Review the customer, price, approved storyboard, product photos, angle labels and optional 3D model. A submitted order preserves copies. Older uploads may have only a stored PNG. New original files may contain private metadata.
2. Select the GPU you expect to rent or use in Colab. Check the VRAM of one card and enter the host's system RAM in GB if known. Read the recommendation, then click **Approve & prepare notebooks**. This sends the approved direction to Velona. Voxora validates photo indices and scene counts and inserts the plan as data in fixed code cells. If preparation fails, inspect gateway logs, correct the cause and retry approval.
3. Download either notebook. Both downloads target your chosen hardware. Use a matching Colab runtime or rented Linux Jupyter GPU machine with CUDA PyTorch, Python, FFmpeg and ffprobe. Keep these files private. Run the cells in order. Select SAVE_TO_DRIVE before running Colab to retain takes between sessions. The Jupyter notebook saves to the starting directory. Rerun the render cell to reuse completed takes.
4. Compare the rendered references with the approved scenes before running motion. For GLBs above 16 MiB put the exact downloaded model.glb in the printed run directory first. Install Blender if the notebook cannot install bpy. New quotes bind the model by SHA-256. The notebook checks the model, board, plan, shot order, frame counts and selected clips. Regenerate changed references by rerunning keyframes. Rebuild older notebooks to use these checks.

   Isolated product shots with a GLB use Blender for the entire shot. The studio setup supports static views, orbits and push-in or pull-back camera moves. Inspect the camera, background and lighting manually. Interaction shots use a rendered reference with generative video and can change product details. Photo-only orders lack a mesh lock. Check the shot routing on the desk for older boards without product roles.

   - The confirmed tier controls the model. Rebuilding for a different card preserves the tier. Legacy orders without a tier retain automatic selection. If a clip runs out of memory, the notebook may reduce resolution while keeping the selected model. Generated motion is interpolated to 30 fps and the cut is upscaled to 1080 × 1920. Set TAKES to 2 for alternate takes. Inspect results and edit PICKS to keep a different take. Changed references invalidate dependent shots.
   - Supply mix.wav or the listed recordings for music, dialogue and effects. A score must span the timeline. Voice and music recordings are not generated. Without audio the file is named silent-preview.mp4. Supply brand.ttf for custom title glyphs. Review all rendered text.
   - To update a previously approved order before uploading, select the new GPU and click Rebuild both notebooks. This makes another planning call and a fresh run folder. Previous downloads remain unchanged.
5. Upload an MP4 of up to 512 MB. The gateway creates a private watermarked preview. Upload at 30 fps for the exact approved duration. Check both versions, replace if needed, confirm the product and each approved scene for that draft, then click **Send preview** and confirm the recipient. Only this action releases the preview. If email fails, the dashboard shows a warning and the customer can still see the preview in Studio.
6. The customer accepts and completes payment to download the clean master. Test this with a separate account in an isolated test environment before launch.

The gateway retains submitted files and replaced drafts on disk. Plan storage, access and retention for your business. Rented GPU environments and Colab receive copies of the embedded product photos when you upload the notebook. Use only approved environments for customer data.

## Automatic checks before download

Approval and rebuild use a second Velona request to review the actual code cells for both targets together with the approved brief, storyboard, contact sheets and clip plan. Embedded binary assets are verified locally and omitted from the code listing. Use VELONA_REVIEW_MODEL to select a separate vision-capable reviewer with enough context. Otherwise the planning model reviews in a fresh call. Budget for planning, review and any repair calls.

The gateway compiles both notebooks, checks their embedded project data, image integrity, scene timing and continuation references, then requires an explicit positive review. A correction changes structured shot data only. The gateway rebuilds both files from trusted templates and repeats validation, up to four passes. Invalid or unresolved results are withheld. A failed rebuild retains the last successful edition. Template defects, unavailable providers or missing assets may require operator intervention. The dashboard shows the review outcome.

This checks the files before delivery. Actual GPU compatibility, model downloads, image quality and audio availability still need verification on the chosen runtime. Run setup first and inspect the keyframes before starting the expensive motion cells.
