"""Run with uvicorn engines.model_3d.workshop:app --host 127.0.0.1 --port 8014 --no-proxy-headers"""

from .rosette import preview as app
from .automatic import router, Upload, run_build

# The preview and engine share the same reconstruction paths.
app.include_router(router)
app.state.automatic = True


@app.post("/model_3d/studio")
def studio_build(body: Upload):
    return run_build(body.model_copy(update={"isolated": True}), studio=True)
