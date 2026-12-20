"""Chaquopy transport backed by the Android USB serial bridge."""

from __future__ import annotations


def _as_bytes(value) -> bytes:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    # Chaquopy byte[] comes back as a jarray('b'); signed bytes must be masked.
    return bytes(int(item) & 0xFF for item in value)


class AndroidUsbTransport:
    def __init__(self):
        from java import jclass

        self._cls = jclass("org.sd2sneslink.bridge.UsbSerialBridge")
        self._cls.openDevice()

    def write(self, data: bytes) -> None:
        from java import jarray

        values = [b if b < 128 else b - 256 for b in data]
        self._cls.write(jarray("b", values))

    def read(self, max_bytes: int, timeout_ms: int) -> bytes:
        return _as_bytes(self._cls.read(int(max_bytes), int(timeout_ms)))

    def close(self) -> None:
        try:
            self._cls.closeDevice()
        except Exception:
            pass
