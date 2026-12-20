"""Resource and writable user-state locations for source and frozen builds."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

APP_NAME = "sd2snes-link"


def resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parent


def state_dir() -> Path:
    env = os.environ.get("SD2SNES_LINK_STATE_DIR")
    if env:
        path = Path(env).expanduser()
    elif sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        path = Path(base) / APP_NAME
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path() -> Path:
    path = state_dir() / "config.json"
    if not path.exists():
        for name in ("config.json", "config.example.json"):
            resource = resource_dir() / name
            if resource.exists():
                shutil.copyfile(resource, path)
                try:
                    os.chmod(path, 0o600)
                except OSError:
                    pass
                break
    return path


def load_config() -> dict:
    return json.loads(config_path().read_text(encoding="utf-8"))


def backup_dir() -> Path:
    path = state_dir() / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def rcheevos_library() -> Path:
    override = os.environ.get("SD2SNES_LINK_RCHEEVOS_LIB")
    if override:
        candidate = Path(override)
        if candidate.exists():
            return candidate
    build = resource_dir() / "build"
    names = ("librcheevos.so", "librcheevos.dylib", "librcheevos.dll")
    for name in names:
        candidate = build / name
        if candidate.exists():
            return candidate
    return build / "librcheevos.so"
