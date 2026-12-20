import socket
import threading
import time
import unittest

from qusb_server import QUsbServer
from virtual_wifi import QUsbClient


class FakeFirmware:
    """Minimal SD2SNES serial-protocol simulator for qusb_server tests."""

    def __init__(self):
        self.memory = bytearray(0x10000)
        self.files = {"/sd2snes/config.yml": b"cheats: true\n"}
        self.dirs = {"/", "/sd2snes"}
        self.command = None
        self.put_remaining = 0
        self.input = bytearray()
        self.output = bytearray()
        self.closed = False

    def write(self, data: bytes):
        self.input.extend(data)
        while True:
            if self.command is not None:
                if len(self.input) < self.put_remaining:
                    return
                payload = bytes(self.input[:self.put_remaining])
                del self.input[:self.put_remaining]
                self._finish_put(payload)
                continue
            if len(self.input) < 4:
                return
            if self.input[4] == 2:  # VGET is a 64-byte block
                if len(self.input) < 64:
                    return
                block = bytes(self.input[:64])
                del self.input[:64]
                size = block[32]
                address = int.from_bytes(block[33:36], "big")
                base = address & 0xFFFF
                data = bytes(self.memory[base:base + size])
                pad = (-len(data)) % 64
                self.output.extend(data + b"\x00" * pad)
                continue
            if len(self.input) < 512:
                return
            block = bytes(self.input[:512])
            del self.input[:512]
            self._start(block)

    def _response(self, status=0, size=None):
        block = bytearray(512)
        block[0:5] = b"USBA" + bytes((15,))
        block[5] = status
        if size is not None:
            block[252:256] = int(size).to_bytes(4, "big")
        self.output.extend(block)

    def _start(self, block):
        opcode, space = block[4], block[5]
        arg2 = block[252:256]
        if opcode == 0 and space == 1:  # GET SNES
            size = int.from_bytes(arg2, "big")
            address = int.from_bytes(block[256:260], "big")
            self._response(size=size)
            base = address & 0xFFFF
            data = bytes(self.memory[base:base + size])
            pad = (-len(data)) % 512
            self.output.extend(data + b"\x00" * pad)
        elif opcode == 0 and space == 0:  # GET FILE
            path = block[256:].split(b"\x00", 1)[0].decode("latin1")
            data = self.files.get(path)
            if data is None:
                self._response(status=1)
            else:
                self._response(size=len(data))
                pad = (-len(data)) % 512
                self.output.extend(data + b"\x00" * pad)
        elif opcode == 1 and space == 0:  # PUT FILE
            path = block[256:].split(b"\x00", 1)[0].decode("latin1")
            self.command = ("put_file", path)
            self.put_size = int.from_bytes(arg2, "big")
            self.put_remaining = self.put_size + ((-self.put_size) % 512)
        elif opcode == 1 and space == 1:  # PUT SNES
            self.command = ("put_snes", int.from_bytes(block[256:260], "big"))
            self.put_size = int.from_bytes(arg2, "big")
            self.put_remaining = self.put_size + ((-self.put_size) % 512)
        elif opcode == 4 and space == 0:  # LS
            path = block[256:].split(b"\x00", 1)[0].decode("latin1")
            self._response()
            entries = bytearray()
            prefix = path.rstrip("/") + "/"
            for name in sorted(self.files):
                if name.startswith(prefix) and "/" not in name[len(prefix):]:
                    entries.extend(b"\x01" + name[len(prefix):].encode() + b"\x00")
            for name in sorted(self.dirs):
                if name != path and name.startswith(prefix) and "/" not in name[len(prefix):]:
                    entries.extend(b"\x00" + name[len(prefix):].encode() + b"\x00")
            entries.append(0xFF)
            pad = (-len(entries)) % 512
            self.output.extend(bytes(entries) + b"\x00" * pad)
        elif opcode in (5, 6, 8):
            if opcode == 5:
                path = block[256:].split(b"\x00", 1)[0].decode("latin1")
                self.dirs.add(path)
            elif opcode == 6:
                path = block[256:].split(b"\x00", 1)[0].decode("latin1")
                self.files.pop(path, None)
            self._response()
        else:
            self._response(status=1)

    def _finish_put(self, payload):
        kind, where = self.command
        self.command = None
        self.put_remaining = 0
        if kind == "put_snes":
            data = payload[:self.put_size]
            for i, value in enumerate(data):
                self.memory[(where + i) & 0xFFFF] = value
        else:
            data = payload[:self.put_size]
            self.files[where] = data
        self._response()

    def read(self, max_bytes: int, timeout_ms: int) -> bytes:
        while not self.output:
            time.sleep(0.001)
        data = bytes(self.output[:max_bytes])
        del self.output[:len(data)]
        return data

    def close(self):
        self.closed = True


class QUsbServerTest(unittest.TestCase):
    def setUp(self):
        self.firmware = FakeFirmware()
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        sock.close()
        self.server = QUsbServer(self.firmware, "127.0.0.1", self.port)
        self.server.start()

    def tearDown(self):
        self.server.close()

    def test_address_file_and_list_operations(self):
        client = QUsbClient(f"ws://127.0.0.1:{self.port}", None)
        try:
            client.write(0x1000, b"A" * 100)
            self.assertEqual(client.read(0x1000, 2), b"AA")
            self.assertEqual(client.read(0x1000, 100), b"A" * 100)
            self.assertEqual(client.get_file("/sd2snes/config.yml"), b"cheats: true\n")
            client.put_file("/sd2snes/new.txt", b"hello")
            self.assertEqual(client.get_file("/sd2snes/new.txt"), b"hello")
            entries = dict((name, is_dir) for is_dir, name in client.list_files("/sd2snes"))
            self.assertEqual(entries["config.yml"], False)
            self.assertEqual(entries["new.txt"], False)
            client.make_dir("/sd2snes/backup")
            client.remove_file("/sd2snes/new.txt")
            with self.assertRaises(Exception):
                client.get_file("/sd2snes/new.txt")
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
