# Voxora production desk

## Enable the operator account

1. Sign in to Voxora with your operator account. Open /api/me on the signed-in gateway origin and copy the id. You can also look up the verified account in voxora_v2.users.
2. On the gateway set VOXORA_ADMIN_IDS to that account UUID. Use commas for multiple operators. Leaving it empty denies all access. Do not set this on Vercel.
3. Configure VELONA_API_KEY and optionally VELONA_PRODUCTION_MODEL. The planner uses VELONA_CREATIVE_MODEL or google/gemini-2.5-flash by default. It receives the approved storyboard, product description, profile and photo angles. No API keys go into the notebooks.
4. Use a single gateway process with PostgreSQL, persistent VOXORA_MEDIA_DIR storage and FFmpeg on PATH. Include colab/royal_quality/motion.py with the gateway source. Configure SMTP or Resend and VOXORA_PUBLIC_URL. Set VOXORA_TEST_MODE=false and configure Razorpay before taking real payments. Keep the media directory private and outside static hosting.
5. Deploy the gateway and web build together. Reload the signed-in operator account and choose **Production**. Existing automatic orders stay on their original path. Newly submitted requests enter the desk. The queue refreshes every ten seconds.

## Process a request

1. Review the customer, price, approved storyboard, product photos, angle labels and optional 3D model. A submitted order preserves copies. Older uploads may have only a stored PNG. New original files may contain private metadata.
2. Click **Approve & prepare notebooks**. This sends the approved direction to Velona. Voxora validates photo indices and scene counts and inserts the plan as data in fixed code cells. If preparation fails, inspect gateway logs, correct the cause and retry approval.
3. Download either notebook. Use Colab with a T4 or a rented Linux Jupyter GPU machine with CUDA PyTorch, Python, FFmpeg and ffprobe. Keep these files private. Run the cells in order. Select SAVE_TO_DRIVE before running Colab to retain takes between sessions. The Jupyter notebook saves to the starting directory. Rerun the render cell to reuse completed takes.
4. Review the cut. A single photo guides each shot. Scenes above four seconds are divided into shorter shots. The GLB is available separately for manual compositing. Motion is interpolated to 30 fps and upscaled to vertical 1080 × 1920. These files do not synthesize voices, music or effects. Add an approved mix.wav in the printed project folder and rerun the last cell, or finish the sound, titles and any corrections in your editor.
5. Upload an MP4 of up to 512 MB. The gateway creates a private watermarked preview. Check both versions, replace if needed, then click **Send preview** and confirm the recipient. Only this action releases the preview. If email fails, the dashboard shows a warning and the customer can still see the preview in Studio.
6. The customer accepts and completes payment to download the clean master. Test this with a separate account in an isolated test environment before launch.

The gateway retains submitted files and replaced drafts on disk. Plan storage, access and retention for your business. Rented GPU environments and Colab receive copies of the embedded product photos when you upload the notebook. Use only approved environments for customer data.
