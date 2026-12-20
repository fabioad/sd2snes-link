"""Android/Chaquopy entry points for the sd2snes-link bridge UI."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

DEFAULT_CONFIG = {
    "qusb2snes_url": "ws://127.0.0.1:23074",
    "usb_owner": "QUsb2Snes",
    "file_manager": "QFile2Snes",
    "network_name": "sd2snes-link",
    "start_automatically": False,
    "write_to_cartridge": True,
    "online_features": {
        "retroachievements": True,
        "cloud_saves": True,
        "downloads": True,
        "satellaview": True,
        "updates": True,
    },
}

_lock = threading.Lock()
_state: dict = {
    "running": False,
    "status": "Parado",
    "lines": [],
    "stop_event": None,
    "thread": None,
    "server": None,
}


def _prepare_environment(state_dir: str) -> None:
    os.environ["SD2SNES_LINK_STATE_DIR"] = state_dir
    cert = Path(state_dir) / "cacert.pem"
    if cert.exists():
        os.environ["SSL_CERT_FILE"] = str(cert)
    try:
        from java import jclass

        native_dir = jclass("org.sd2sneslink.bridge.UsbSerialBridge").getNativeLibraryDir()
        if native_dir:
            library = Path(str(native_dir)) / "librcheevos.so"
            if library.exists():
                os.environ["SD2SNES_LINK_RCHEEVOS_LIB"] = str(library)
    except Exception:
        pass


def _ensure_config(state_dir: str) -> None:
    from paths import config_path, load_config

    path = config_path()
    if not path.exists():
        path.write_text(json.dumps(DEFAULT_CONFIG, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    try:
        load_config()
    except Exception:
        path.write_text(json.dumps(DEFAULT_CONFIG, indent=2) + "\n", encoding="utf-8")


def initial_name(state_dir: str) -> str:
    _prepare_environment(state_dir)
    try:
        from paths import load_config
        from ubuntu_setup import network_name

        _ensure_config(state_dir)
        return network_name(load_config())
    except Exception:
        return str(DEFAULT_CONFIG["network_name"])


def _log(text: str) -> None:
    with _lock:
        _state["lines"].append(str(text))
        if len(_state["lines"]) > 500:
            del _state["lines"][: len(_state["lines"]) - 500]


def _set_status(text: str) -> None:
    with _lock:
        _state["status"] = text


def start(state_dir: str, ssid: str) -> str:
    _prepare_environment(state_dir)
    from paths import backup_dir, load_config
    from ubuntu_setup import network_name, validate

    _ensure_config(state_dir)
    config = load_config()
    config["network_name"] = ssid
    validate(config)
    ssid = network_name(config)

    with _lock:
        if _state["running"]:
            return "A ponte já está ativa."
        stop_event = threading.Event()
        _state.update({
            "running": True,
            "status": "Iniciando...",
            "lines": [],
            "stop_event": stop_event,
        })
        thread = threading.Thread(target=_worker, args=(config, ssid, stop_event, backup_dir()),
                                  name="sd2snes-bridge", daemon=True)
        _state["thread"] = thread
    thread.start()
    return ""


def _worker(config: dict, ssid: str, stop_event: threading.Event, backup_root: Path) -> None:
    from android_usb import AndroidUsbTransport
    from bsx_backend import BSXBackend
    from cloud_backend import CloudBackend
    from qusb_server import start_server
    from ra_backend import RAAccount
    from virtual_wifi import run

    server = None
    transport = None
    try:
        transport = AndroidUsbTransport()
        server = start_server(transport, "127.0.0.1", 23074)
        with _lock:
            _state["server"] = server
        _log("USB conectado ao SD2SNES.")
        _set_status("Ponte ativa — serviços online pelo Android.")
        features = config.get("online_features", {})
        account = RAAccount(bool(features.get("retroachievements", False)))
        bsx = BSXBackend(bool(features.get("satellaview", False)))
        cloud = CloudBackend(bool(features.get("cloud_saves", False)),
                             bool(features.get("downloads", False)))
        run(config["qusb2snes_url"], None, ssid, 0.5, stop_event,
            log=_log, account=account, hardcore=False, bsx=bsx, cloud=cloud,
            write_to_cartridge=bool(config.get("write_to_cartridge", False)),
            backup_root=backup_root)
        _set_status("Parado — conexão com o QUsb2Snes encerrada.")
    except Exception as exc:
        _log("Erro: " + str(exc))
        _set_status("Falha: " + str(exc))
    finally:
        if server is not None:
            try:
                server.close()
            except Exception:
                pass
        elif transport is not None:
            try:
                transport.close()
            except Exception:
                pass
        with _lock:
            _state["running"] = False
            _state["stop_event"] = None
            _state["thread"] = None
            _state["server"] = None


def poll() -> str:
    with _lock:
        lines = _state["lines"]
        _state["lines"] = []
        return json.dumps({
            "lines": lines,
            "running": bool(_state["running"]),
            "status": _state["status"],
        })


def stop() -> None:
    with _lock:
        event = _state["stop_event"]
        if event is not None:
            event.set()
        _state["status"] = "Parando..."
