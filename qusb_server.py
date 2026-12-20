"""Local QUsb2Snes-compatible WebSocket server for a raw SD2SNES serial port.

Used by the Android build so the existing host-side modules can keep talking to
``ws://127.0.0.1:23074`` while the Android app owns the USB serial connection.
The wire protocol follows QUsb2Snes' SD2SnesDevice implementation (USB2Snes
serial protocol, 512-byte command/response blocks with 64-byte VGET commands).
"""

from __future__ import annotations

import json
import threading
import time
from typing import Protocol

OP_GET = 0
OP_PUT = 1
OP_VGET = 2
OP_VPUT = 3
OP_LS = 4
OP_MKDIR = 5
OP_RM = 6
OP_MV = 7
OP_RESET = 8
OP_INFO = 11
OP_RESPONSE = 15

SPACE_FILE = 0
SPACE_SNES = 1

FLAG_NONE = 0
FLAG_NORESP = 64
FLAG_DATA64B = 128

DEVICE_NAME = "SD2SNES Android"


class SerialTransport(Protocol):
    def write(self, data: bytes) -> None: ...

    def read(self, max_bytes: int, timeout_ms: int) -> bytes: ...

    def close(self) -> None: ...


def _int32(value: int) -> bytes:
    return int(value & 0xFFFFFFFF).to_bytes(4, "big")


class SD2SnesSerial:
    """Synchronous USB2Snes serial protocol implementation."""

    def __init__(self, transport: SerialTransport):
        self.transport = transport

    def _read_exact(self, size: int, timeout: float = 5.0) -> bytes:
        out = bytearray()
        deadline = time.monotonic() + timeout
        while len(out) < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("tempo esgotado lendo do SD2SNES")
            chunk = self.transport.read(size - len(out), max(1, int(remaining * 1000)))
            if not chunk:
                continue
            out.extend(chunk)
        return bytes(out)

    def _write_padded(self, data: bytes, block_size: int) -> None:
        if not data:
            return
        pad = (-len(data)) % block_size
        payload = data + b"\x00" * pad
        for at in range(0, len(payload), block_size):
            self.transport.write(payload[at:at + block_size])

    def _command(self, opcode: int, space: int, flags: int = FLAG_NONE,
                 arg: bytes = b"", arg2: bytes = b"",
                 data: bytes = b"", expect_response: bool = True) -> bytes:
        block = bytearray(512)
        block[0:4] = b"USBA"
        block[4] = opcode
        block[5] = space
        block[6] = flags
        if arg2:
            offset = 8 if opcode == OP_MV else 252
            block[offset:offset + len(arg2)] = arg2
        if arg:
            block[256:256 + len(arg)] = arg
        self.transport.write(bytes(block))
        self._write_padded(data, 512)
        if not expect_response:
            return b""
        response = self._read_exact(512)
        if response[:5] != b"USBA" + bytes((OP_RESPONSE,)) or response[5] != 0:
            raise RuntimeError("resposta de erro do SD2SNES")
        return response

    def get_address(self, address: int, size: int) -> bytes:
        if size <= 0:
            return b""
        if size <= 64:
            # VGET: 64-byte command, NORESP|DATA64B, no response block.
            block = bytearray(64)
            block[0:4] = b"USBA"
            block[4] = OP_VGET
            block[5] = SPACE_SNES
            block[6] = FLAG_NORESP | FLAG_DATA64B
            block[32] = size & 0xFF
            block[33:36] = int(address & 0xFFFFFF).to_bytes(3, "big")
            self.transport.write(bytes(block))
            total = (size + 63) // 64 * 64
            return self._read_exact(total)[:size]
        response = self._command(OP_GET, SPACE_SNES, arg=_int32(address),
                                 arg2=_int32(size))
        received = int.from_bytes(response[252:256], "big") or size
        total = (received + 511) // 512 * 512
        return self._read_exact(total)[:received]

    def put_address(self, address: int, data: bytes) -> None:
        if not data:
            return
        self._command(OP_PUT, SPACE_SNES, arg=_int32(address),
                      arg2=_int32(len(data)), data=data)

    def get_file(self, path: str) -> bytes:
        raw_path = path.encode("latin1")
        if not raw_path or len(raw_path) > 255:
            raise ValueError("caminho inválido")
        response = self._command(OP_GET, SPACE_FILE, arg=raw_path)
        size = int.from_bytes(response[252:256], "big")
        total = (size + 511) // 512 * 512 if size else 0
        data = self._read_exact(total)[:size] if total else b""
        return data

    def put_file(self, path: str, data: bytes) -> None:
        raw_path = path.encode("latin1")
        if not raw_path or len(raw_path) > 255:
            raise ValueError("caminho inválido")
        self._command(OP_PUT, SPACE_FILE, arg=raw_path, arg2=_int32(len(data)),
                      data=data)

    def make_dir(self, path: str) -> None:
        self._command(OP_MKDIR, SPACE_FILE, arg=path.encode("latin1"))

    def remove(self, path: str) -> None:
        self._command(OP_RM, SPACE_FILE, arg=path.encode("latin1"))

    def rename(self, path: str, new_path: str) -> None:
        self._command(OP_MV, SPACE_FILE, arg=path.encode("latin1"),
                      arg2=new_path.encode("latin1"))

    @staticmethod
    def _ls_complete(data: bytes) -> bool:
        if len(data) < 512 or len(data) % 512:
            return False
        cpt = 0
        while cpt < len(data):
            kind = data[cpt]
            if kind == 0xFF:
                return True
            cpt += 1
            while cpt < len(data) and data[cpt] != 0:
                cpt += 1
            if cpt >= len(data):
                return False
            cpt += 1
        return False

    @staticmethod
    def _ls_parse(data: bytes) -> list[tuple[int, str]]:
        entries: list[tuple[int, str]] = []
        cpt = 0
        while cpt < len(data):
            kind = data[cpt]
            if kind == 0xFF:
                break
            if kind == 0x02:
                while cpt % 512:
                    cpt += 1
                if cpt >= len(data):
                    break
                kind = data[cpt]
            cpt += 1
            name = bytearray()
            while cpt < len(data) and data[cpt] != 0:
                name.append(data[cpt])
                cpt += 1
            cpt += 1
            entries.append((kind, name.decode("latin1", errors="replace")))
        return entries

    def list_files(self, path: str) -> list[tuple[int, str]]:
        self._command(OP_LS, SPACE_FILE, arg=path.encode("latin1"))
        data = bytearray()
        while True:
            data.extend(self._read_exact(512))
            if self._ls_complete(bytes(data)):
                break
            if len(data) > 4 * 1024 * 1024:
                raise RuntimeError("listagem do cartão muito grande")
        return self._ls_parse(bytes(data))

    def reset(self) -> None:
        self._command(OP_RESET, SPACE_SNES)

    def info(self) -> bytes:
        return self._command(OP_INFO, SPACE_FILE)


class QUsbServer:
    """WebSocket server speaking the QUsb2Snes JSON/binary protocol."""

    def __init__(self, transport: SerialTransport, host: str = "127.0.0.1",
                 port: int = 23074):
        self.serial = SD2SnesSerial(transport)
        self.host = host
        self.port = port
        self._server = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        from websockets.sync.server import serve

        self._server = serve(self._handle, self.host, self.port)
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        name="qusb-server", daemon=True)
        self._thread.start()

    def close(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            try:
                server.shutdown()
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        try:
            self.serial.transport.close()
        except Exception:
            pass

    @staticmethod
    def _reply(ws, results: list[str]) -> None:
        ws.send(json.dumps({"Results": results}))

    @staticmethod
    def _recv_binary(ws, size: int) -> bytes:
        data = bytearray()
        while len(data) < size:
            frame = ws.recv()
            if not isinstance(frame, (bytes, bytearray)):
                raise RuntimeError("dados binários esperados")
            data.extend(frame)
        if len(data) != size:
            raise RuntimeError("tamanho de dados binários inesperado")
        return bytes(data)

    def _handle(self, ws) -> None:
        try:
            while True:
                message = ws.recv()
                if not isinstance(message, str):
                    continue
                request = json.loads(message)
                opcode = request.get("Opcode", "")
                args = [str(a) for a in request.get("Operands", [])]
                if opcode == "DeviceList":
                    self._reply(ws, [DEVICE_NAME])
                elif opcode == "Attach":
                    pass
                elif opcode == "AppVersion":
                    self._reply(ws, ["QUsb2Snes-0.27.0-android-local"])
                elif opcode == "Name":
                    pass
                elif opcode == "Close":
                    ws.close()
                    return
                elif opcode == "GetAddress":
                    address = int(args[0], 16)
                    size = int(args[1], 16)
                    data = self.serial.get_address(address, size)
                    for at in range(0, len(data), 1024):
                        ws.send(data[at:at + 1024])
                elif opcode == "PutAddress":
                    address = int(args[0], 16)
                    size = int(args[1], 16)
                    data = self._recv_binary(ws, size)
                    self.serial.put_address(address, data)
                elif opcode == "GetFile":
                    data = self.serial.get_file(args[0])
                    self._reply(ws, [format(len(data), "X")])
                    for at in range(0, len(data), 1024):
                        ws.send(data[at:at + 1024])
                elif opcode == "PutFile":
                    size = int(args[1], 16)
                    data = self._recv_binary(ws, size)
                    self.serial.put_file(args[0], data)
                elif opcode == "List":
                    entries = self.serial.list_files(args[0])
                    results: list[str] = []
                    for kind, name in entries:
                        results.extend([str(kind), name])
                    self._reply(ws, results)
                elif opcode == "MakeDir":
                    self.serial.make_dir(args[0])
                elif opcode == "Remove":
                    self.serial.remove(args[0])
                elif opcode == "Rename":
                    self.serial.rename(args[0], args[1])
                elif opcode == "Info":
                    info = self.serial.info()
                    self._reply(ws, ["3.0.1", "SD2SNES", "", ""])
                elif opcode == "Reset":
                    self.serial.reset()
                else:
                    raise RuntimeError(f"opcode não suportado: {opcode}")
        except Exception as exc:
            try:
                ws.close(1011, str(exc)[:120])
            except Exception:
                pass


def start_server(transport: SerialTransport, host: str = "127.0.0.1",
                 port: int = 23074) -> QUsbServer:
    server = QUsbServer(transport, host, port)
    server.start()
    return server
