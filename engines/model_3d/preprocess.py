"""Non-destructive scan preparation. Masks share the oriented image coordinates."""
from hashlib import sha256
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

MIN_VIEWS = 12
MAX_VIEWS = 80


def read_photo(path: Path) -> Image.Image:
    with Image.open(path) as image:
        if image.width * image.height > 50_000_000:
            raise ValueError("Photo exceeds 50 megapixels.")
        return ImageOps.exif_transpose(image).convert("RGB")


def read_mask(path: Path, size: tuple[int, int]) -> Image.Image:
    with Image.open(path) as image:
        if image.size != size:
            raise ValueError("Mask dimensions must match the oriented photograph.")
        mask = np.asarray(image.convert("L")) >= 128
    if not mask.any() or mask.all():
        raise ValueError("Mask must include jewelry and exclude background.")
    return Image.fromarray(mask.astype(np.uint8) * 255)


def prepare_views(views: list[dict[str, Any]], folder: Path) -> dict:
    if not MIN_VIEWS <= len(views) <= MAX_VIEWS:
        raise ValueError(f"Use {MIN_VIEWS}–{MAX_VIEWS} overlapping photos. Keep the jewelry stationary.")
    folder.mkdir(parents=True, exist_ok=True)
    seen = set()
    accepted, rejected, warnings = [], [], []
    for index, view in enumerate(views):
        try:
            rgb = read_photo(Path(view["path"]))
            if min(rgb.size) < 480:
                raise ValueError("Photo is too small; use at least 480 pixels on each side.")
            # Exact decoded-pixel deduplication never discards a subtle new viewpoint.
            identity = (rgb.size, sha256(rgb.tobytes()).digest())
            if identity in seen:
                raise ValueError("Duplicate photograph.")
            seen.add(identity)
            if not view.get("mask_path"):
                raise ValueError("Review and approve the jewelry mask for this photo first.")
            mask = read_mask(Path(view["mask_path"]), rgb.size)
            gray = np.asarray(rgb.convert("L"), dtype=np.float32)
            inside = np.asarray(mask) > 0
            lap = 4 * gray[1:-1, 1:-1] - gray[:-2, 1:-1] - gray[2:, 1:-1] - gray[1:-1, :-2] - gray[1:-1, 2:]
            roi = inside[1:-1, 1:-1]
            sharpness = float(lap[roi].var()) if roi.any() else 0.0
            if sharpness < 8:
                warnings.append(f"Photo {index + 1}: low detail/focus; inspect before accepting the model.")
            if float((gray[inside] >= 250).mean()) > 0.25:
                warnings.append(f"Photo {index + 1}: large bright region; check glare and exposure.")
            stem = f"img_{len(accepted):03d}"
            # Lossless staging; do not paint out hands, crop, recolor, or smooth.
            rgb.save(folder / f"{stem}.png")
            mask.save(folder / f"{stem}_mask.png")
            accepted.append({"source_index": index, "sharpness": round(sharpness, 2)})
        except (OSError, ValueError) as exc:
            rejected.append({"source_index": index, "reason": str(exc)})
    if len(accepted) < MIN_VIEWS:
        reasons = "; ".join(f"photo {r['source_index'] + 1}: {r['reason']}" for r in rejected[:4])
        raise ValueError(f"Only {len(accepted)} usable, masked photos; need at least {MIN_VIEWS}. {reasons}")
    return {"accepted": accepted, "rejected": rejected, "warnings": warnings}
