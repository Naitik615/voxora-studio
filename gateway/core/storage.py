"""Storage abstraction: local disk (.local/storage or VOXORA_MEDIA_DIR) with S3/MinIO-ready keys."""
from __future__ import annotations

from pathlib import Path

from .config import media_root


def key_path(key: str) -> Path:
    safe = key.lstrip("/").replace("..", "")
    target = media_root() / safe
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def put_bytes(key: str, data: bytes) -> Path:
    target = key_path(key)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(target)
    return target


def get_path(key: str) -> Path:
    return key_path(key)


def exists(key: str) -> bool:
    return key_path(key).is_file()
