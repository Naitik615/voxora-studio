# Voxora Studio (v3)

Fault-isolated 3-tier AI product advertisement studio:
- **`web/`** — React + TypeScript + Three.js frontend (with Level 2 guided 360° camera capture `/capture/:token`), deployed on Vercel.
- **`gateway/`** — FastAPI core backend (`auth`, `products`, `projects`, `studio`, `orders`) + Postgres job queue + storage abstraction, hosted on the Debian server.
- **`engines/`** — 4 independent engines (`model_3d`, `storyboard_chat`, `pixel_preview`, `video_gen`).
- **`colab/`** — Wan notebook runtime and legacy worker. See [Production desk setup](docs/PRODUCTION_DESK.md).

## Runtime behavior
- Production gateways require `MAC_ENGINE_URL` for 3D and pixel previews. Customer video orders wait for operator approval and a manually uploaded master. In-process engine fallback is limited to `VOXORA_TEST_MODE=true`.
- Deploy the gateway and Mac engine health changes together. Engine readiness reports available prerequisites, not a completed rendering test. RealityKit readiness requires its compiled executable; the first build can compile it when Swift is available.
- Jobs execute in gateway threads with PostgreSQL status records. Startup marks interrupted jobs/orders failed for manual retry; automatic resume is not implemented. Run a single gateway process: startup recovery is not coordinated across multiple gateway workers.
- The bundled video worker produces photo motion, even on a GPU host. Its health and output metadata explicitly identify this placeholder. GPU configuration alone does not verify AI generation capability.

Runtime regression checks: `.venv/bin/python -m unittest discover -s tests -v`.

## Local Development
```sh
.venv/bin/python run.py
```
- Web UI: `http://127.0.0.1:5173/`
- Gateway Health: `http://127.0.0.1:8000/api/health`
- API Docs: `http://127.0.0.1:8000/docs`

See `docs/VOXORA_MASTER_PLAN.md` for the full architecture and deployment plan.
