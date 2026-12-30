"""Voxora Fault-Isolated Core Gateway (FastAPI)."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from gateway.auth.router import router as auth_router
from gateway.core import jobs
from gateway.core.config import DATA_DIR, media_root, setting, test_mode
from gateway.core.capabilities import local_capabilities
from gateway.core.db import db, init_schema
from gateway.orders.admin import router as production_router
from gateway.orders.router import router as orders_router
from gateway.products.router import router as products_router
from gateway.projects.router import router as projects_router
from gateway.studio.router import router as studio_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    DATA_DIR.mkdir(exist_ok=True)
    init_schema()
    yield


app = FastAPI(title="Voxora Core Gateway", version="3.0.0", lifespan=lifespan)

allowed_origins = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
]
if public := setting("VOXORA_PUBLIC_URL").rstrip("/"):
    allowed_origins.append(public)
if extra := setting("CORS_ORIGINS"):
    allowed_origins.extend(o.strip().rstrip("/") for o in extra.split(",") if o.strip())

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def origin_guard(request: Request, call_next):
    if (
        request.method in ("POST", "PUT", "PATCH", "DELETE")
        and request.url.path.startswith("/api/")
        and request.url.path != "/api/payments/razorpay-webhook"
        and not request.url.path.startswith("/api/capture/")
    ):
        origin = request.headers.get("origin")
        if origin and origin.rstrip("/") not in allowed_origins:
            return Response("Invalid request origin.", status_code=403)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


@app.get("/api/health")
def health():
    db_ok = False
    try:
        with db() as c:
            c.execute("SELECT 1")
            db_ok = True
    except Exception:
        db_ok = False

    mac_url = setting("MAC_ENGINE_URL")
    mac_ok = False
    capabilities = {}
    if mac_url:
        try:
            import httpx

            r = httpx.get(f"{mac_url.rstrip('/')}/health", timeout=2)
            remote = r.json() if r.status_code == 200 else {}
            mac_ok = remote.get("ok") is True
            if mac_ok:
                capabilities = remote
        except Exception:
            mac_ok = False

    if not mac_url and test_mode():
        capabilities = local_capabilities()

    return {
        "ok": db_ok,
        "test_mode": test_mode(),
        "media_dir": str(media_root()),
        "mac_engine_node": {"configured": bool(mac_url), "online": mac_ok},
        "queue": jobs.queue_overview(),
        "engines": {
            "model_3d": {"ready": capabilities.get("realitykit_ready") is True, "backend": "apple_realitykit"},
            "storyboard_chat": {"ready": bool(setting("VELONA_API_KEY"))},
            "pixel_preview": {"ready": capabilities.get("ffmpeg_ready") is True},
            "video_gen": {"ready": capabilities.get("ffmpeg_ready") is True, "gpu_worker": bool(setting("GPU_URL")), "ai_generation_verified": False},
        },
    }


app.include_router(auth_router)
app.include_router(products_router)
app.include_router(projects_router)
app.include_router(studio_router)
app.include_router(orders_router)

app.include_router(production_router)
