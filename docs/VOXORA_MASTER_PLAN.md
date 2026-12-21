# Voxora — Final Master Plan & Architecture Blueprint

> **Status:** Locked specification (clean-slate build).  
> **Core Principle:** Strict fault isolation across **Frontend (`web/`)**, **Backend Core APIs (`gateway/`)**, and **4 Independent Engines (`engines/`)**, backed by a **Postgres job queue** and **storage abstraction** so a failure in one module never affects any other.

---

## 1. Target Folder & Service Architecture

```text
Voxora/
├── run.py                        # Local supervisor (Postgres, Gateway, Engines, Web)
├── docs/
│   └── VOXORA_MASTER_PLAN.md     # This locked master plan
├── gateway/                      # Tier 2: Fault-Isolated Core Backend (FastAPI)
│   ├── core/                     # Config (.env), Postgres pool, storage abstraction, job queue, engine health/circuit breakers
│   ├── auth/                     # User management, sessions, device fingerprint / security token
│   ├── products/                 # Product CRUD, Level 2 capture-session tokens, 3D confirmation
│   ├── projects/                 # Project CRUD, product import & verification
│   ├── studio/                   # Storyboard Studio APIs (memory, understanding %, dynamic bill)
│   └── orders/                   # Finalize quote-lock, Razorpay checkout/webhook, Resend emails, result delivery
├── engines/                      # Tier 3: 4 Independent Engines (isolated workers / HTTP services)
│   ├── model_3d/                 # Engine 1: Multi-view 3D model creation (.glb) + constrained AI edit
│   ├── storyboard_chat/          # Engine 2: Velona-backed creative director + 100% understanding slots
│   ├── pixel_preview/            # Engine 3: Deterministic B&W / Colored pixel-style looped preview
│   └── video_gen/                # Engine 4: GPU/Colab video adapter + low-level watermark + private final
├── colab/                        # GPU Worker & Model Fine-Tuning pipeline
│   ├── worker.py                 # Authenticated GPU endpoint receiving full generation package
│   └── training/                 # 3D-to-ControlNet + LoRA fine-tuning pipeline & dataset prep
└── web/                          # Tier 1: Frontend (Vite + React + TypeScript + Three.js)
    ├── auth/                     # Login / Register + device security token
    ├── dashboard/                # Profile, products, projects, order tracking
    ├── products/                 # Product manager + Level 2 live camera orbit (/capture/:token) + 3D editor
    ├── studio/                   # Project interface, canvas verification, 100% understanding studio, Full Section
    └── orders/                   # Finalize bill, confirmation, watermarked preview, Razorpay, clean download
```

---

## 2. Core System Modules (Locked Specifications)

### 1. Auth & Anti-Abuse Security Token
- **Technique:** `scrypt` password hashing + `sha256` session cookies + signed device cookie + canonical email check + IP/device rate-limiting.
- **Process:** User signs in → server verifies credentials & device token → blocks duplicate trial abuse → issues `httponly` session.
- **Requirements:** `fastapi`, `psycopg`, `hmac` (stdlib), Postgres `users`, `sessions`, and `device_tokens` tables.

### 2. Level 2 Guided Live Camera Capture
- **Technique:** Browser `getUserMedia` + `DeviceOrientation` (gyro) + canvas optical-flow motion tracking + Laplacian-variance blur/exposure filter.
- **Process:** Desktop generates QR token → phone opens `/capture/:token` → dynamic arrows guide a 360° orbit → auto-snaps sharp keyframes every ~30°–45° + top → uploads to product.
- **Requirements:** React/TypeScript, lightweight QR generator, **HTTPS** for mobile camera access (Cloudflare Tunnel / ngrok locally).

### 3. 3D Model Creation & AI Edit Engine (`engines/model_3d`)
- **Technique:** Multi-view foreground segmentation + voxel/silhouette carving (local fast path) or GPU image-to-3D (TripoSR/InstantMesh) outputting `.glb` + constrained AI parameter edits.
- **Process:** Multi-angle photos → background removal & multi-view carving → `.glb` rendered in Three.js → user requests small AI fixes → confirmed & saved.
- **Requirements:** `pillow`, `numpy`, `trimesh` (or `struct` GLB writer), Three.js (`GLTFLoader`, `OrbitControls`), optional Colab GPU for neural 3D.

### 4. Storyboard Studio Chat Engine (`engines/storyboard_chat` — 100% Understanding)
- **Technique:** Vision-grounded LLM (Velona) + structured slot-filling state machine (`video_type`, `duration`, `theme`, `audience`, `angles`, `scenes`, `CTA`).
- **Process:** Reads product profile → cross-questions user on missing slots → updates understanding % (0→100%) → generates scene-by-scene JSON storyboard at 100%.
- **Requirements:** `httpx`, `VELONA_API_KEY`, Postgres `story_messages` & `storyboards` tables.

### 5. Storyboard Pixel Preview Engine (`engines/pixel_preview` — B&W / Colored)
- **Technique:** Deterministic FFmpeg / Pillow pixel-art renderer cached by `(storyboard_hash, tier)` (grayscale dithered for standard, RGB palette for premium).
- **Process:** User clicks *Apply Changes* → engine checks cache → renders low-res looped pixel MP4 with scene timeline & text → streams to studio player.
- **Requirements:** `ffmpeg`, `pillow`, local/S3 storage cache.

### 6. Video Generation Engine (`engines/video_gen` — Watermarked + Clean)
- **Technique:** Pluggable GPU worker adapter (Colab/Cloud GPU AI video model) + FFmpeg low-level tiled/burned watermark pass (`preview.mp4`) keeping `final.mp4` private.
- **Process:** Storyboard + script + product photos/3D → GPU generates `final.mp4` → FFmpeg burns permanent watermark into `preview.mp4` → user reviews preview before paying.
- **Requirements:** `ffmpeg` / `ffprobe`, `GPU_URL` + `GPU_TOKEN` (Colab/cloud GPU with video gen model), durable media storage.

### 7. Dynamic Billing, Payment & Notifications
- **Technique:** Deterministic pricing formula locked to `storyboard_hash` + Razorpay Orders API (HMAC signature + capture check + webhook) + Resend email API.
- **Process:** Features/duration update live bill → *Finalize* locks quote → submit sends confirmation email → payment verified → unlocks clean `final.mp4` download.
- **Requirements:** `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, `RESEND_API_KEY`, `RESEND_FROM`, `VOXORA_PUBLIC_URL`.

### 8. Fault-Isolated Gateway & Job Queue
- **Technique:** Decoupled FastAPI routers + Postgres-backed async job queue (`queued → running → done/failed`) + per-engine `/health` checks & timeouts.
- **Process:** Gateway accepts request → enqueues job in Postgres → isolated engine worker processes it → failure stays contained to that job without affecting other modules.
- **Requirements:** `fastapi`, `uvicorn`, `psycopg`, `run.py` supervisor.

---

## 3. Model Fine-Tuning & 3D-Conditioned Video Generation Strategy

### Self-Contained GPU Generation Contract
Every job sent from `gateway` → `engines/video_gen` → Colab/Cloud GPU includes:
1. **`product`:** `name`, `description`, and grounded AI profile (`shape`, `colors`, `materials`, `label_text`, `fine_details`).
2. **`photos`:** Multi-angle reference images tagged by angle (`front`, `back`, `left`, `right`, `top`, `orbit_*`).
3. **`model_glb_base64`:** Confirmed 3D `.glb` product model.
4. **`storyboard`:** Scene-by-scene JSON (`title`, `seconds`, `product_angle`, `camera`, `visual`, `on_screen_text`).

### How 3D + JSON Fine-Tuning Works (Practical Pipeline)
Because video diffusion models operate on 2D/spatiotemporal latents rather than raw `.glb` mesh bytes, the pipeline bridges 3D → Video in two stages:

1. **Stage A — 3D Camera & Depth Conditioning (Deterministic):**
   - Load `model.glb` in a headless 3D renderer (Blender / PyTorch3D).
   - Animate the virtual camera along the exact `camera` + `seconds` path from each storyboard scene.
   - Export per-frame **Depth Map + Silhouette Mask + Rough Textured RGB**.
2. **Stage B — 3D-Conditioned Video Diffusion + Fine-Tuning:**
   - **Base Model:** Open-weights Image-to-Video model (e.g., Wan 2.1 / CogVideoX / HunyuanVideo).
   - **Conditioning:**
     - **Depth/Mask ControlNet** locks 3D geometry, scale, and camera trajectory.
     - **Photo Reference (I2V / IP-Adapter)** locks exact label text, branding, and surface textures.
     - **Storyboard JSON Prompt** drives lighting, studio environment, and background motion.
   - **Fine-Tuning (`colab/training/`):**
     - **Dataset:** Triplets of `(rendered 3D depth/mask sequence + multi-angle product photos + scene JSON) → target studio product ad clip`.
     - **Training Method:** LoRA / ControlNet adapter fine-tuning on the base video diffusion model (trainable on A100/L4 GPUs), plus optional fast per-product LoRA for high-accuracy brand labels.

---

## 4. Build Phases (Step-by-Step Execution)

- **Phase 1 — Core Foundation & Gateway:** `run.py`, `.env` config, storage abstraction (`.local/storage` + S3-ready), Postgres schema (`users`, `sessions`, `device_tokens`, `products`, `product_photos`, `capture_sessions`, `product_models`, `projects`, `story_messages`, `storyboards`, `jobs`, `orders`), and isolated `gateway/` routers (`auth`, `products`, `projects`, `studio`, `orders`).
- **Phase 2 — 4 Independent Engines:** Implement `engines/model_3d`, `engines/storyboard_chat`, `engines/pixel_preview`, and `engines/video_gen` with `/health` checks, Postgres job workers, and caching.
- **Phase 3 — Frontend (`web/`) & Level 2 Camera Capture:** Build modular React + TypeScript + Three.js UI (Auth, Dashboard, Product Manager, QR → `/capture/:token` Level 2 orbit HUD, 3D viewer/editor, Storyboard Studio with 100% understanding bar, Full Section with looped pixel preview & dynamic bill, Finalize/Razorpay/Result).
- **Phase 4 — Colab GPU & Fine-Tuning Pipeline:** Implement `colab/worker.py` (3D depth render + diffusion adapter) and `colab/training/` fine-tuning scripts + end-to-end tests.

---

## 5. Infrastructure & 3-Node Deployment Architecture

1. **Vercel (Public Web & Edge Routing):**
   - Hosts the **Frontend (`web/`)** over global HTTPS (including `/capture/:token` mobile camera UI) and lightweight routing to the core backend.
2. **HP Debian 13 Laptop (`i3`, `8 GB RAM`, `128 GB SSD`, `1 TB HDD /data`) — Core Data, Storage & Orchestration Node:**
   - **1 TB HDD (`/data`):** **MinIO** (S3-compatible object storage for product photos, `.glb` models, pixel previews, `preview.mp4`, and private `final.mp4`).
   - **128 GB SSD:** **PostgreSQL** (users, sessions, security tokens, products, projects, storyboards, job queue, orders & payments), **FastAPI Core Gateway** (auth, sessions, payments/Razorpay, routing), **lightweight engines** (`storyboard_chat`, `pixel_preview`), and **Cloudflare Tunnel (`cloudflared`)** for HTTPS.
3. **Mac + Cloud/Rented GPU (Colab / GridShare) — Heavy Generation Workers:**
   - **3D Model Generation:** **Mac** (`engines/server.py` CPU/RealityKit) + rented CUDA GPU (`NVIDIA RTX 4000 Ada 20GB` or `NVIDIA GeForce RTX 5090 31.8GB` via GridShare/Colab) running **TripoSR / Hunyuan3D-2**.
   - **Video Generation:** **Mac + Rented CUDA GPU** (`RTX 4000 Ada` / `RTX 5090`) running 3D-conditioned video generation + fine-tuned model + FFmpeg watermark/final render, returning results to the HP Debian MinIO/Gateway.

