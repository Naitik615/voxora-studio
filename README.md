# Voxora Studio (v3)

Fault-isolated 3-tier AI product advertisement studio:
- **`web/`** — React + TypeScript + Three.js frontend (with Level 2 guided 360° camera capture `/capture/:token`), deployed on Vercel.
- **`gateway/`** — FastAPI core backend (`auth`, `products`, `projects`, `studio`, `orders`) + Postgres job queue + storage abstraction, hosted on the Debian server.
- **`engines/`** — 4 independent engines (`model_3d`, `storyboard_chat`, `pixel_preview`, `video_gen`).
- **`colab/`** — GPU worker adapter (`worker.py`) for 3D-conditioned video generation.

## Local Development
```sh
.venv/bin/python run.py
```
- Web UI: `http://127.0.0.1:5173/`
- Gateway Health: `http://127.0.0.1:8000/api/health`
- API Docs: `http://127.0.0.1:8000/docs`

See `docs/VOXORA_MASTER_PLAN.md` for the full architecture and deployment plan.
