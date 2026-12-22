"""Prompted SAM 2.1 segmentation, loaded only on the engine node."""
from functools import lru_cache
from pathlib import Path
from threading import Lock

import numpy as np
from PIL import Image

from gateway.core.config import ROOT, setting
from .preprocess import read_photo

_lock = Lock()  # The predictor stores per-image mutable embeddings.


@lru_cache(maxsize=1)
def _predictor():
    checkpoint = Path(setting("SAM2_CHECKPOINT") or ROOT / ".models/sam2.1_hiera_small.pt")
    if not checkpoint.is_file():
        raise RuntimeError("Jewelry masking needs SAM2_CHECKPOINT on the engine node. See docs/JEWELRY_3D.md.")
    try:
        import torch
        from sam2.build_sam import build_sam2
        from sam2.sam2_image_predictor import SAM2ImagePredictor
    except ImportError as exc:
        raise RuntimeError("Install the engine-only SAM 2 requirements before generating masks.") from exc
    device = setting("SAM2_DEVICE", "cpu")
    model = build_sam2(setting("SAM2_CONFIG", "configs/sam2.1/sam2.1_hiera_s.yaml"), str(checkpoint), device=device, apply_postprocessing=False)
    return SAM2ImagePredictor(model, max_hole_area=0, max_sprinkle_area=0)


def segment_photo(path: Path, points: list[dict], target: Path) -> dict:
    if not points or len(points) > 64 or not any(p.get("label") == 1 for p in points):
        raise ValueError("Add at least one keep point on the jewelry (maximum 64 points).")
    for point in points:
        if point.get("label") not in (0, 1) or not all(np.isfinite(point.get(k, -1)) and 0 <= point[k] <= 1 for k in ("x", "y")):
            raise ValueError("Mask points must use normalized image coordinates and labels 0 or 1.")
    rgb = read_photo(path)
    coords = np.array([[p["x"] * (rgb.width - 1), p["y"] * (rgb.height - 1)] for p in points], dtype=np.float32)
    labels = np.array([p["label"] for p in points], dtype=np.int32)
    with _lock:
        predictor = _predictor()
        import torch
        with torch.inference_mode():
            predictor.set_image(np.array(rgb, copy=True))
            masks, scores, _ = predictor.predict(point_coords=coords, point_labels=labels, multimask_output=False)
    mask = masks[0].astype(bool)
    if mask.shape != (rgb.height, rgb.width) or not mask.any() or mask.all():
        raise ValueError("No usable jewelry mask. Add keep/exclude points and try again.")
    target.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(mask.astype(np.uint8) * 255).save(target, format="PNG")
    return {"model": "sam2.1", "score": float(scores[0]), "review_required": True}


def auto_segment_photo(path: Path, target: Path) -> dict:
    """Automatically segment a centered product using SAM 2.1 (center keep + border exclude points)."""
    rgb = read_photo(path)
    keep = [(0.5, 0.5), (0.45, 0.5), (0.55, 0.5), (0.5, 0.45), (0.5, 0.55)]
    exclude = [
        (0.04, 0.04), (0.5, 0.04), (0.96, 0.04),
        (0.04, 0.5), (0.96, 0.5),
        (0.04, 0.96), (0.5, 0.96), (0.96, 0.96),
    ]
    pts = keep + exclude
    coords = np.array([[x * (rgb.width - 1), y * (rgb.height - 1)] for x, y in pts], dtype=np.float32)
    labels = np.array([1] * len(keep) + [0] * len(exclude), dtype=np.int32)

    with _lock:
        predictor = _predictor()
        import torch
        with torch.inference_mode():
            predictor.set_image(np.array(rgb, copy=True))
            masks, scores, _ = predictor.predict(point_coords=coords, point_labels=labels, multimask_output=True)

    best_mask = None
    best_score = -1.0
    total_px = float(rgb.width * rgb.height)
    for m, sc in zip(masks, scores):
        b = m.astype(bool)
        ratio = float(b.sum()) / total_px
        if 0.008 <= ratio <= 0.85 and float(sc) > best_score:
            best_mask = b
            best_score = float(sc)

    if best_mask is None:
        # Fallback to highest-scoring non-empty/non-full mask
        for m, sc in sorted(zip(masks, scores), key=lambda pair: float(pair[1]), reverse=True):
            b = m.astype(bool)
            if b.any() and not b.all():
                best_mask = b
                best_score = float(sc)
                break

    if best_mask is None:
        raise ValueError(f"Could not automatically isolate product in {path.name}.")

    target.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(best_mask.astype(np.uint8) * 255).save(target, format="PNG")
    return {"model": "sam2.1", "score": best_score, "auto": True}
