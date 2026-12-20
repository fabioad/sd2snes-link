"""Offline Ubuntu-side setup checks; never contacts or changes the console."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
DEFAULT_CONFIG = PROJECT / "config.json"
FEATURES = frozenset(("retroachievements", "cloud_saves", "downloads", "satellaview", "updates"))
DEFAULT_NETWORK_NAME = "sd2snes-link"


def network_name(config: dict) -> str:
    value = config.get("network_name", DEFAULT_NETWORK_NAME)
    if not isinstance(value, str):
        raise ValueError("network_name deve ser texto")
    if any(ord(ch) < 32 or ord(ch) >= 127 for ch in value):
        raise ValueError("network_name deve usar somente caracteres ASCII imprimíveis")
    name = value.strip()
    if not name:
        raise ValueError("network_name não pode ficar vazio")
    if len(name) > 32:
        raise ValueError("network_name deve ter até 32 caracteres ASCII")
    return name


def validate(config: dict) -> None:
    network_name(config)
    if config.get("qusb2snes_url") != "ws://127.0.0.1:23074":
        raise ValueError("somente a API local do QUsb2Snes na porta 23074 é aceita")
    if config.get("usb_owner") != "QUsb2Snes" or config.get("file_manager") != "QFile2Snes":
        raise ValueError("a USB deve continuar com QUsb2Snes e as transferências com QFile2Snes")
    if config.get("start_automatically") is not False:
        raise ValueError("start_automatically deve permanecer false")
    if not isinstance(config.get("write_to_cartridge"), bool):
        raise ValueError("write_to_cartridge deve ser booleano")
    features = config.get("online_features")
    if (not isinstance(features, dict) or set(features) != FEATURES
            or any(not isinstance(v, bool) for v in features.values())):
        raise ValueError("online_features deve conter os cinco recursos com valores booleanos")


def main() -> int:
    parser = argparse.ArgumentParser(description="Configuração local sem acesso ao console")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()
    try:
        config = json.loads(args.config.read_text(encoding="utf-8"))
        validate(config)
    except (OSError, ValueError, TypeError) as exc:
        print(f"Configuração inválida: {exc}", file=sys.stderr)
        return 1
    print("Configuração local: válida (inicialização automática desligada).")
    print("Transporte previsto: QUsb2Snes local; transferências: QFile2Snes.")
    print(f"Dependência Python 'websockets': {'disponível' if importlib.util.find_spec('websockets') else 'ausente'}.")
    backup = PROJECT / "backups"
    print(f"Diretório de backup: {'presente' if backup.is_dir() else 'ausente'}.")
    print("Nenhum dispositivo, socket, cartão SD ou serviço de rede foi acessado.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
