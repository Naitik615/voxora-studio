"""Centralized environment configuration for Voxora gateway and engines."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / ".local"


@lru_cache(maxsize=1)
def _dotenv() -> dict[str, str]:
    env_file = ROOT / ".env"
    parsed: dict[str, str] = {}
    if not env_file.exists():
        return parsed
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        parsed[k.strip()] = v.strip().strip('"').strip("'")
    return parsed


def setting(name: str, default: str = "") -> str:
    val = os.getenv(name)
    if val is not None and val != "":
        return val
    return _dotenv().get(name, default)


def bool_setting(name: str, default: bool = False) -> bool:
    raw = setting(name, "true" if default else "false").lower()
    return raw in ("1", "true", "yes", "on")


def int_setting(name: str, default: int) -> int:
    raw = setting(name, "")
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def test_mode() -> bool:
    return bool_setting("VOXORA_TEST_MODE", True)


def media_root() -> Path:
    configured = setting("VOXORA_MEDIA_DIR", "")
    if configured:
        path = Path(configured)
        if path.parent.is_dir():
            path.mkdir(parents=True, exist_ok=True)
            return path
    fallback = DATA_DIR / "storage"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback
