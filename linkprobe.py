"""Non-invasive sd2snes+ Link ABI inspector, via the existing QUsb2Snes server.

This module intentionally sends no PutAddress, file operations or network requests.
The USB port stays owned by QUsb2Snes so QFile2Snes keeps working.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass

NETBLK_ADDRESS = 0xFF41C0  # sd2snes+ v3.0.1: src/netblk.h
NETBLK_SIZE = 512
MODES = {0: "boot", 1: "menu", 2: "game"}
EVENTS = {
    1: "menu_ready", 2: "game_start", 3: "game_exit",
    4: "save_written", 5: "config_changed", 6: "wifi_request",
    7: "bsx_load",
}


def _cstring(data: bytes) -> str:
    return data.split(b"\x00", 1)[0].decode("utf-8", errors="replace")


@dataclass(frozen=True)
class Event:
    type: str
    mode: str
    sequence: int
    argument: int


@dataclass(frozen=True)
class NetBlock:
    firmware: str
    mode: str
    sequence: int
    events: tuple[Event, ...]
    game_path: str
    last_save: str
    host_present: bool
    host_flags: int
    host_version: str
    capabilities: tuple[int, int, int]


def parse_netblock(raw: bytes) -> NetBlock:
    """Parse firmware-owned fields only; never interpret game memory as a Link block."""
    if len(raw) != NETBLK_SIZE or raw[:2] != b"NB" or raw[2] != 2:
        raise ValueError("NETBLK v2 não encontrado (cartucho desligado ou firmware incompatível)")
    if int.from_bytes(raw[4:6], "little") != NETBLK_SIZE or raw[7] != 8:
        raise ValueError("NETBLK com tamanho ou fila de eventos inesperados")
    if (int.from_bytes(raw[16:18], "little"), int.from_bytes(raw[18:20], "little"),
            int.from_bytes(raw[20:22], "little"), int.from_bytes(raw[22:24], "little")) != (160, 192, 96, 448):
        raise ValueError("NETBLK com offsets inesperados: não usar este ABI")

    seq = int.from_bytes(raw[8:12], "little")
    events = []
    for absolute in range(max(0, seq - 8), seq):
        entry = raw[32 + (absolute % 8) * 8:40 + (absolute % 8) * 8]
        if int.from_bytes(entry[2:4], "little") != ((absolute + 1) & 0xFFFF):
            continue  # a leitura atravessou uma atualização; não inventar um evento
        events.append(Event(EVENTS.get(entry[0], f"unknown_{entry[0]}"),
                            MODES.get(entry[1], f"unknown_{entry[1]}"),
                            absolute + 1, int.from_bytes(entry[4:8], "little")))
    host = raw[448:512]
    present = host[:2] == b"HS" and host[2] == 1
    return NetBlock(_cstring(raw[160:192]), MODES.get(raw[3], f"unknown_{raw[3]}"),
                    seq, tuple(events), _cstring(raw[192:448]), _cstring(raw[96:160]),
                    present, host[3] if present else 0,
                    _cstring(host[5:15]) if present else "", (raw[24], raw[25], raw[28]))


def inspect(url: str, device: str | None = None) -> NetBlock:
    try:
        from websockets.sync.client import connect
    except ImportError as exc:
        raise RuntimeError("Instale 'websockets' em um ambiente virtual Python") from exc

    with connect(url, open_timeout=4, close_timeout=2) as ws:
        def send(op: str, operands: list[str] | None = None) -> None:
            ws.send(json.dumps({"Opcode": op, "Space": "SNES", "Operands": operands or []}))

        send("DeviceList")
        reply = ws.recv(timeout=5)
        found = json.loads(reply)["Results"]
        if device is None:
            if len(found) != 1:
                raise RuntimeError(f"Escolha --device: {found!r}")
            device = found[0]
        if device not in found:
            raise RuntimeError(f"Cartucho {device!r} não encontrado: {found!r}")
        send("Attach", [device])
        send("GetAddress", [f"{NETBLK_ADDRESS:X}", f"{NETBLK_SIZE:X}"])
        buf = bytearray()
        while len(buf) < NETBLK_SIZE:
            frame = ws.recv(timeout=5)
            if not isinstance(frame, bytes) or not frame or len(buf) + len(frame) > NETBLK_SIZE:
                raise RuntimeError("Resposta inesperada ao ler NETBLK; conexão encerrada")
            buf.extend(frame)
        return parse_netblock(bytes(buf))


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspeção somente leitura do sd2snes+ no Ubuntu")
    parser.add_argument("--url", default="ws://127.0.0.1:23074", help="QUsb2Snes existente")
    parser.add_argument("--device", help="Nome exato de DeviceList (necessário com múltiplos dispositivos)")
    parser.add_argument("--show-paths", action="store_true", help="Exibir nome da ROM e último save")
    args = parser.parse_args()
    if args.url != "ws://127.0.0.1:23074":
        parser.error("Por segurança, esta versão só aceita QUsb2Snes local em ws://127.0.0.1:23074")
    try:
        block = inspect(args.url, args.device)
    except (RuntimeError, ValueError, OSError, TimeoutError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    print(f"Firmware: {block.firmware}; estado: {block.mode}; Link ativo: {'sim' if block.host_present else 'não'}")
    print(f"Capacidades v2: {', '.join(f'0x{x:02x}' for x in block.capabilities)}; sequência: {block.sequence}")
    if args.show_paths:
        print(f"ROM: {block.game_path}; último save: {block.last_save}")
    for event in block.events:
        print(f"  #{event.sequence} {event.type} ({event.mode}), arg=0x{event.argument:x}")
    print("Somente leitura: nenhuma função online foi habilitada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
