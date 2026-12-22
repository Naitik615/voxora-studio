"""Lightweight prerequisite checks; never import engine or ML libraries."""
import os
import platform
import shutil

from .config import ROOT


def local_capabilities() -> dict[str, bool]:
    cli = ROOT / "engines/model_3d/realitykit_cli"
    return {
        "realitykit_ready": platform.system() == "Darwin" and cli.is_file() and os.access(cli, os.X_OK),
        "ffmpeg_ready": bool(shutil.which("ffmpeg")),
    }
