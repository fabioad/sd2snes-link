"""Localiza e inicia o QUsb2Snes quando o aplicativo é aberto."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from paths import resource_dir

HOST = "127.0.0.1"
PORT = 23074
FLATPAK_ID = "fr.nyo.QUsb2Snes"


def port_open(host: str = HOST, port: int = PORT, timeout: float = 0.35) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _bundled_qusb2snes() -> list[str | Path]:
    res = resource_dir()
    exe_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else res
    roots = [res, exe_dir, exe_dir.parent, res.parent]
    found: list[str | Path] = []
    if sys.platform == "win32":
        for root in roots:
            exe = root / "QUsb2Snes" / "QUsb2Snes.exe"
            if exe.is_file():
                found.append(exe)
                break
    elif sys.platform == "darwin":
        for root in roots:
            app = root / "QUsb2Snes.app"
            if app.is_dir():
                found.append(app)
                break
            app = root / "qusb2snes" / "QUsb2Snes.app"
            if app.is_dir():
                found.append(app)
                break
        if not found and Path("/Applications/QUsb2Snes.app").is_dir():
            found.append(Path("/Applications/QUsb2Snes.app"))
    else:
        for root in roots:
            candidate = root / "qusb2snes"
            if candidate.is_dir():
                found.append(candidate)
                break
        shared = Path("/usr/share/sd2snes-link-ubuntu/qusb2snes")
        if shared.is_dir() and shared not in found:
            found.append(shared)
    return found


def _launch_candidate(candidate: str | Path) -> bool:
    env = os.environ.copy()
    if sys.platform == "win32":
        exe = Path(candidate)
        if not exe.is_file():
            return False
        subprocess.Popen([str(exe)], cwd=str(exe.parent), env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        return True
    if sys.platform == "darwin":
        app = Path(candidate)
        if app.name == "QUsb2Snes.app" and app.is_dir():
            subprocess.Popen(["/usr/bin/open", str(app)], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    if shutil.which("flatpak") and subprocess.run(
        ["flatpak", "info", FLATPAK_ID], stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, check=False,
    ).returncode == 0:
        subprocess.Popen(["flatpak", "run", FLATPAK_ID], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True
    return False


def ensure_qusb2snes(wait_seconds: float = 8.0) -> str:
    """Return a human-readable status and try to start an included QUsb2Snes."""
    if port_open():
        return "QUsb2Snes já está ativo em 127.0.0.1:23074."
    started = False
    for candidate in _bundled_qusb2snes():
        try:
            if _launch_candidate(candidate):
                started = True
                break
        except OSError:
            continue
    if not started:
        return ("QUsb2Snes não está ativo. Abra o QUsb2Snes antes de iniciar a ponte; "
                "no Linux instale o flatpak incluído no pacote.")
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if port_open():
            return "QUsb2Snes iniciado pelo aplicativo em 127.0.0.1:23074."
        time.sleep(0.25)
    return ("QUsb2Snes foi aberto; aguarde ele conectar ao cartucho e confirme se "
            "127.0.0.1:23074 está ativo antes de iniciar a ponte.")
