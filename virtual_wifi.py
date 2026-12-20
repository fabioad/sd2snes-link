"""Experimental USB virtual network and Host-side online services.

Run only by explicit opt-in. Writes only Link-owned volatile blocks: WIFI_BLK,
NETBLK host area, RALIST/RALOOK and RA_SFX. Does not open /dev/ttyACM0, change
USB ownership, configure NetworkManager or write the SD card.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import threading
from typing import Callable
from pathlib import Path

from linkprobe import NETBLK_ADDRESS, NETBLK_SIZE, parse_netblock
from ra_backend import (
    AchievementSession, GameData, RAError, RAAccount, RL_SRC_GAME, RL_SRC_LOOKUP,
    RL_ST_ERROR, RL_ST_NONET, RL_ST_NOSET, RL_ST_OK, build_ra_block,
)
from cloud_backend import (
    CloudBackend, CloudError, WQ_CLOUD_NONE, WQ_CLOUD_PAIRED, WQ_CLOUD_PAIRING,
    WQ_CV_R_NONE, WQ_CV_R_NONET, WQ_CV_R_NOINET, WQ_CV_R_NOTPAIRED,
    WQ_CV_R_RATE, WQ_CV_R_GONE, WQ_CV_R_STALE, WQ_CV_R_CARD, WQ_CV_R_DAMAGED,
    WQ_CV_R_BUSY, WQ_CV_R_CANCEL, WQ_CV_R_GAME, WQ_CV_R_BADARG, WQ_CV_R_UNSUP,
    WQ_CV_R_UNKNOWN, WQ_CV_PH_PREP, WQ_CV_PH_DOWN, WQ_CV_PH_WRITE,
    WQ_CV_PH_CHECK, WQ_CV_PH_DONE, WQ_CVRF_SAME, WQ_CVF_PARTIAL,
    WQ_PX_R_NONE, WQ_PX_R_CANCEL, WQ_PX_R_GAME, WQ_PX_R_BADARG,
    WQ_PX_R_FORMAT, WQ_PX_R_SPACE, WQ_PX_R_DAMAGED, WQ_PX_R_CARD,
    WQ_PX_R_PATH, WQ_PX_R_NOPIC, WQ_PX_R_UNKNOWN,
    WQ_PX_PH_PREP, WQ_PX_PH_DOWN, WQ_PX_PH_WRITE, WQ_PX_PH_CHECK, WQ_PX_PH_DONE,
    WQ_PX_PF_GSS, WQ_PX_PF_COV, build_patchlist, patch_reason, derive_slot_paths,
    fnv1a_path, format_size_text,
)
from firmware_backend import (
    download_archive, extract_files, install_cartridge, is_newer,
    normalize_cart_version, release_version,
)
from paths import backup_dir as _backup_dir, config_path as _config_path, load_config as _load_config
from bsx_backend import (
    BSXBackend, BSXError, WQ_A_BSX_ENT, WQ_A_BSX_FAST, WQ_A_BSX_LIST,
    WQ_A_BSX_NAME_LEN, WQ_A_BSX_ORIG, WQ_A_BSX_TXT, WQ_A_BSX_VAL_LEN,
    WQ_A_SC_DAY, WQ_A_SC_DAY_LEN, WQ_A_SC_LIST, WQ_A_SC_NAME, WQ_A_SC_NAME_LEN,
    WQ_A_SC_N, WQ_A_SC_PAGE, WQ_A_SC_STATE, WQ_BSX_CARD, WQ_BSX_NOLIST,
    WQ_BSX_SET_KEEP, WQ_BSX_SET_SPEED, WQ_BSX_SET_SRC, WQ_BSX_TXT_MARK,
    WQ_BSXF_ONLINE, WQ_BSXT_DEFAULT, WQ_BSXT_ONAIR, WQ_SC_CARD, WQ_SC_ENT,
    WQ_SC_E_BNAME, WQ_SC_E_PNAME, WQ_SC_NONE, WQ_SC_NONET, WQ_SC_NOTX,
    WQ_SC_OK, WQ_SC_PER, WQ_BSX_MSG_OFF, WQ_SC_PNAME_LEN, WQ_SC_BNAME_LEN,
    LINKTXT_ADDRESS,
)

ROOT = Path(__file__).resolve().parent
WIFI_ADDRESS = 0xFF4000
HOST_ADDRESS = NETBLK_ADDRESS + 448
SSID = "sd2snes-link"
IP = "10.0.0.2"  # display-only; NOT an IP assigned to the cartridge
HOST_VERSION = "0.27.0"  # menu needs >= 0.20 for RA lists; host features parsed as 0.x
SCAN, STATUS, CONNECT, FORGET = 1, 2, 3, 4
RA_STATUS, RA_LOGIN, RA_LOGOUT = 7, 8, 9
BSX_STATUS, BSX_SET, BSX_SCHED = 15, 16, 17
BACKUP, PAIR, BACKUP_DEL, UNPAIR = 5, 6, 10, 12
FW_CHAN = 27
PATCH_LIST, PATCH_PIC, PATCH_GET = 28, 29, 32
CLOUD_VERS, CLOUD_GET, CLOUD_VDEL, CLOUD_GDEL = 34, 35, 36, 37
RA_ACCOUNT_OPS = (RA_STATUS, RA_LOGIN, RA_LOGOUT)
FW_STATUS, FW_INSTALL = 20, 21
RA_GAME = 23
ST_BUSY, ST_OK, ST_FAIL = 1, 2, 3
ST_NONET = 5
ST_HOSTBUSY = 6
ST_RA_DENIED = 7
ST_RA_OFF = 8
ST_RA_NET = 9
ST_BSX_STALE = 10
WQ_A_CLOUD = 89
WQ_A_CLOUD_CODE = 90
WQ_A_CLOUD_USER = 98
WQ_A_QR_SIDE = 131
WQ_A_NAT = 52
# firmware constants
WQ_FW_CART, WQ_FW_HOST = 1, 2
WQ_A_FW_MAGIC = 52
WQ_A_FW_CST = 53
WQ_A_FW_CPCT = 54
WQ_A_FW_HST = 55
WQ_A_FW_HPCT = 56
WQ_A_FW_FLAGS = 57
WQ_A_FW_ERR = 58
WQ_A_FW_TICK = 59
WQ_A_FW_CINST = 60
WQ_A_FW_CLAT = 80
WQ_A_FW_HLAT = 100
WQ_A_FW_FILE = 112
WQ_A_FW_FILELEN = 32
WQ_A_FW_CHAN = 144
WQ_A_FW_SRC = 145
WQ_FWS_IDLE, WQ_FWS_CHECKING, WQ_FWS_AVAILABLE = 0, 1, 2
WQ_FWS_DOWNLOADING, WQ_FWS_WRITING, WQ_FWS_DONE = 3, 4, 5
WQ_FWS_RESTART, WQ_FWS_ERROR = 6, 7
WQ_FWF_CDEV, WQ_FWF_NONET, WQ_FWF_RADIO = 0x01, 0x02, 0x04
WQ_FWF_CHAN, WQ_FWF_SHORTVER = 0x08, 0x10
WQ_FWE_NONE, WQ_FWE_NONET, WQ_FWE_RADIO, WQ_FWE_BUSY = 0, 1, 2, 3
WQ_FWE_NOUPD, WQ_FWE_DOWNLOAD, WQ_FWE_WRITE, WQ_FWE_IMAGE, WQ_FWE_OTHER = 4, 5, 6, 7, 8
WQ_FWC_STABLE, WQ_FWC_BETA = 1, 2
WQ_FWSRC_NONE, WQ_FWSRC_CDN, WQ_FWSRC_GITHUB = 0, 1, 2
# cloud/patch/firmware blocks
PATCHLIST_ADDRESS = 0xED0000
PATCHPIC_ADDRESS = 0xEC8000
CLOUDIDX_ADDRESS = 0xEC0000
CLOUDVER_ADDRESS = 0xECA000
LROOM_ADDRESS = 0xFF4640
LROOM_HOST_LEN = 96
LR_HCAPS = 19
LR_FLAGS = 11
LR_GEN = 4
LR_F_PAIRED = 0x01
LR_HC_PATCHES, LR_HC_CLOUDVER, LR_HC_CLOUDDEL = 0x04, 0x10, 0x20
NB_HS_F_PAIRED = 0x02
NB_HS_USER = 15
NB_HS_USER_LEN = 32
WQ_A_PX_MAGIC = 52
WQ_A_PX_REASON = 53
WQ_A_PX_N = 54
WQ_A_PX_GEN = 56
WQ_A_PX_FLAGS = 57
WQ_A_PX_TOTAL = 58
WQ_A_PX_PHASE = 54
WQ_A_PX_FILE = 55
WQ_A_PX_FILES = 56
WQ_A_PX_PCT = 57
WQ_A_PX_DONE = 58
WQ_A_PX_SIZE = 62
WQ_A_PX_TICK = 66
WQ_A_PX_NAME = 67
WQ_A_PX_NAME_LEN = 64
WQ_A_PX_RETRY = 131
WQ_A_PX_PAIRHELPS = 133
WQ_A_CV_MAGIC = 52
WQ_A_CV_REASON = 53
WQ_A_CV_N = 54
WQ_A_CV_PHASE = 54
WQ_A_CV_GEN = 55
WQ_A_CV_PCT = 55
WQ_A_CV_FLAGS = 56
WQ_A_CV_TICK = 56
WQ_A_CV_RFLAGS = 57
WQ_A_CV_RETRY = 58
WQ_A_CVD_DELETED = 54
WQ_A_CVD_FAILED = 55
WQ_A_CVD_TOTAL = 55
_ACTIVE_CLOUD: CloudBackend | None = None
RA_MODULE_OFF = 4
# WIFI_BLK answer offsets (payload-relative)
WQ_A_RA_MAGIC = 52
WQ_A_RA_STATE = 53
WQ_A_RA_USER = 54
WQ_A_RA_LMODE = 87
WQ_A_RG_MAGIC = 52
WQ_A_RG_STATUS = 53
WQ_A_RG_CRC = 54
WQ_A_RG_TICK = 62
WQ_A_RG_TEXT = 63
WQ_A_RG_TEXT_LEN = 25
WQ_RG_NONE, WQ_RG_OK = 0, 1
WQ_REQ_RG_LIST = 10
WQ_RG_LIST_MARK = 0xA5
WQ_A_VER = 262
WQ_A_VER_LEN = 10
# Cartridge blocks
RALIST_ADDRESS = 0xDE0000
RALOOK_ADDRESS = 0xEE0000
RA_SFX_ADDRESS = 0xFF43F8
GIFILE_ADDRESS = 0xFF5E00
GIFILE_SIZE = 272
GF_STATE = 9
GF_MAGIC = 10
GF_READY = 2
GF_PATH = 16
GF_PATH_LEN = 256
NB_GF_HARDCORE = 0x08
NB_GF_RA_OFF = 0x10
NB_GF_CRC = 0x80
NB_CAP_RA_SFX = 0x08
NB_CAP_RA_LIST = 0x10
NB_HS_F_WIFI = 0x01
NB_HS_F_HC = 0x04
NB_HS_F_RA = 0x10
NB_HS_F_BSX = 0x40
NB_HS_BSX_ACK = 63
BSX_PAGE_ADDRESS = 0x900000


def _field(value: str, length: int) -> bytes:
    raw = value.encode("ascii")
    if len(raw) >= length or any(ch < 32 or ch >= 127 for ch in raw):
        raise ValueError("texto inválido ou longo demais para o ABI do menu")
    return raw.ljust(length, b"\x00")


def _display_field(value: str, length: int) -> bytes:
    safe = "".join(ch if 0x20 <= ord(ch) < 0x7F else "?" for ch in str(value or ""))
    return safe.encode("ascii")[:length - 1].ljust(length, b"\x00")


def _ra_line_field(line: str) -> bytes:
    raw = _display_field(line, 25)[:24].rstrip(b"\x00")
    # Right-aligned in 24 columns, NUL-terminated in the 25th byte.
    out = b" " * max(0, 24 - len(raw)) + raw[:24]
    return out[:24] + b"\x00"


def _base_payload(connected: bool, ssid: str) -> bytearray:
    payload = bytearray(272)
    payload[0] = 1 if connected else 0
    payload[1] = 0xCE  # -50 dBm, UI simulation only
    if connected:
        payload[2:35] = _field(ssid, 33)
        payload[35:51] = _field(IP, 16)
    payload[WQ_A_VER:WQ_A_VER + WQ_A_VER_LEN] = _field(HOST_VERSION, WQ_A_VER_LEN)
    return payload


def wifi_answer(op: int, seq: int, connected: bool, ssid: str = SSID) -> tuple[bytes, bytes, bytes]:
    """Ordered VPUTs: payload, status+op, finally answered sequence."""
    payload = _base_payload(connected, ssid)
    if op == SCAN:
        payload[51] = 1
        payload[52] = 0xCE
        payload[53] = 0  # open virtual network; no real Wi-Fi password
        payload[54:87] = _field(ssid, 33)
    # Plain Wi-Fi replies advertise no host version or online service capabilities.
    status = ST_OK if op in (SCAN, STATUS, FORGET) or (op == CONNECT and connected) else ST_NONET
    return bytes(payload), bytes((status, op)), bytes((seq,))


def host_area(counter: int, connected: bool, ra_connected: bool = False,
              hardcore: bool = False, bsx: bool = False, bsx_ack: int = 0,
              paired: bool = False, user: str = "") -> bytes:
    block = bytearray(64)
    block[:3] = b"HS\x01"
    flags = NB_HS_F_WIFI if connected else 0
    if ra_connected:
        flags |= NB_HS_F_RA
        if hardcore:
            flags |= NB_HS_F_HC
    if bsx:
        flags |= NB_HS_F_BSX
    if paired:
        flags |= NB_HS_F_PAIRED
    block[3] = flags
    block[4] = counter & 0xFF
    block[5:15] = _field(HOST_VERSION, 10)
    if paired and user:
        block[NB_HS_USER:NB_HS_USER + NB_HS_USER_LEN] = _display_field(user, NB_HS_USER_LEN)
    if connected:
        block[47:63] = _field(IP, 16)
    block[NB_HS_BSX_ACK] = bsx_ack & 0xFF
    return bytes(block)


def ra_account_answer(op: int, seq: int, connected: bool, state: int,
                      user: str = "", hardcore: bool = False, status: int = ST_OK,
                      ssid: str = SSID) -> tuple[bytes, bytes, bytes]:
    payload = _base_payload(connected, ssid)
    payload[51] = 0
    payload[WQ_A_RA_MAGIC] = ord("R")
    payload[WQ_A_RA_STATE] = state & 0xFF
    payload[WQ_A_RA_USER:WQ_A_RA_USER + 33] = _display_field(user, 33)
    payload[WQ_A_RA_LMODE] = 1 if hardcore else 0
    return bytes(payload), bytes((status, op)), bytes((seq,))


def ra_game_answer(op: int, seq: int, connected: bool, crc: bytes, status: int,
                   tick: int = 0, rg_status: int = WQ_RG_NONE, line: str = "",
                   ssid: str = SSID) -> tuple[bytes, bytes, bytes]:
    payload = _base_payload(connected, ssid)
    payload[51] = 0
    payload[WQ_A_RG_MAGIC] = ord("G")
    payload[WQ_A_RG_STATUS] = rg_status & 0xFF
    payload[WQ_A_RG_CRC:WQ_A_RG_CRC + 8] = (crc + b" " * 8)[:8]
    payload[WQ_A_RG_TICK] = tick & 0xFF
    payload[WQ_A_RG_TEXT:WQ_A_RG_TEXT + WQ_A_RG_TEXT_LEN] = _ra_line_field(line)
    return bytes(payload), bytes((status, op)), bytes((seq,))


def firmware_answer(op: int, seq: int, connected: bool, installed: str,
                    latest: str | None, ssid: str = SSID) -> tuple[bytes, bytes, bytes]:
    """FW_STATUS response. Never claim up-to-date or offer an unavailable install."""
    payload = bytearray(wifi_answer(STATUS, seq, connected, ssid)[0])
    payload[52] = ord("F")
    payload[53] = 0  # cartridge IDLE: never offer an install we cannot perform
    payload[55] = 7  # host ERROR: no ESP Link firmware or update channel on Ubuntu
    payload[57] = 0x10  # WQ_FWF_SHORTVER: accepts cart version "3.0.1" as published
    payload[58] = 4 if op == FW_INSTALL else 8  # NOUPD / unsupported host update
    payload[60:80] = _field(installed, 20)
    if latest:
        payload[80:100] = _field(latest, 20)
        payload[145] = 2  # GitHub release, no manifest
    payload[100:112] = _field(HOST_VERSION, 12)
    payload[WQ_A_VER:WQ_A_VER + WQ_A_VER_LEN] = _field(HOST_VERSION, WQ_A_VER_LEN)
    # The menu describes IDLE + known latest as "up to date". If an update
    # exists but installation is not implemented, reporting OK would lie.
    if op == FW_STATUS and latest is not None and latest != installed:
        payload[53] = 7  # WQ_FWS_ERROR: do not expose the install action
        payload[58] = 8  # WQ_FWE_OTHER (unsupported by this prototype)
    status = ST_FAIL if op == FW_INSTALL or latest is None else ST_OK
    return bytes(payload), bytes((status, op)), bytes((seq,))


def _bsx_state_payload(connected: bool, ssid: str, bsx: BSXBackend,
                       txt_mark: bool = False, magic: bytes = b"B") -> bytes:
    payload = _base_payload(connected, ssid)
    payload[51] = 0
    payload[52] = magic[0]
    payload[53] = bsx.flags_value()
    payload[54] = bsx.gen & 0xFF
    payload[55] = bsx.n_value()
    payload[56] = bsx.selected_index()
    payload[57] = bsx.message_value()
    payload[58] = 0
    payload[59] = 0
    payload[WQ_A_BSX_TXT] = WQ_BSX_TXT_MARK if txt_mark else 0
    _, _, fast, orig = bsx.speed_texts(txt_mark)
    payload[WQ_A_BSX_FAST:WQ_A_BSX_FAST + WQ_A_BSX_VAL_LEN] = fast
    payload[WQ_A_BSX_ORIG:WQ_A_BSX_ORIG + WQ_A_BSX_VAL_LEN] = orig
    payload[87] = 0
    entries = bsx.list_entries()
    for i, entry in enumerate(entries[:8]):
        base = WQ_A_BSX_LIST + i * WQ_A_BSX_ENT
        flags = 0
        if entry.on_air:
            flags |= WQ_BSXT_ONAIR
        if entry.default:
            flags |= WQ_BSXT_DEFAULT
        payload[base] = flags
        name = _display_field(entry.name, WQ_A_BSX_NAME_LEN)
        payload[base + 1:base + WQ_A_BSX_NAME_LEN] = name[:WQ_A_BSX_NAME_LEN]
    return bytes(payload)


def _bsx_sched_payload(connected: bool, ssid: str, data: dict) -> bytes:
    payload = _base_payload(connected, ssid)
    payload[51] = 0
    payload[52] = ord("S")
    payload[WQ_A_SC_STATE] = int(data.get("state", WQ_SC_NONE)) & 0xFF
    payload[WQ_A_SC_N] = min(int(data.get("total", 0)), 32) & 0xFF
    payload[WQ_A_SC_PAGE] = int(data.get("page", 0)) & 0xFF
    payload[WQ_A_SC_DAY:WQ_A_SC_DAY + WQ_A_SC_DAY_LEN] = _display_field(
        data.get("day", ""), WQ_A_SC_DAY_LEN)
    payload[WQ_A_SC_NAME:WQ_A_SC_NAME + WQ_A_SC_NAME_LEN] = _display_field(
        data.get("name", ""), WQ_A_SC_NAME_LEN)
    for i, entry in enumerate(data.get("entries", [])[:WQ_SC_PER]):
        base = WQ_A_SC_LIST + i * WQ_SC_ENT
        payload[base] = int(entry.get("flags", 0)) & 0xFF
        payload[base + 1] = int(entry.get("sh", 0)) & 0xFF
        payload[base + 2] = int(entry.get("sm", 0)) & 0xFF
        payload[base + 3] = int(entry.get("eh", 0)) & 0xFF
        payload[base + 4] = int(entry.get("em", 0)) & 0xFF
        payload[base + WQ_SC_E_PNAME:base + WQ_SC_E_PNAME + WQ_SC_PNAME_LEN] = \
            _display_field(entry.get("program", ""), WQ_SC_PNAME_LEN)
        payload[base + WQ_SC_E_BNAME:base + WQ_SC_E_BNAME + WQ_SC_BNAME_LEN] = \
            _display_field(entry.get("building", ""), WQ_SC_BNAME_LEN)
    return bytes(payload)


class QUsbClient:
    def __init__(self, url: str, device: str | None):
        from websockets.sync.client import connect

        self.ws = connect(url, open_timeout=4, close_timeout=2)
        try:
            self._send("DeviceList")
            devices = json.loads(self.ws.recv(timeout=5))["Results"]
            if device is None:
                if len(devices) != 1:
                    raise RuntimeError(f"Selecione --device entre: {devices!r}")
                device = devices[0]
            if device not in devices or not device.startswith("SD2SNES "):
                raise RuntimeError("O dispositivo selecionado não é um SD2SNES anunciado pelo QUsb2Snes")
            self._send("Attach", [device])
        except Exception:
            self.ws.close()
            raise

    def _send(self, op: str, operands: list[str] | None = None):
        self.ws.send(json.dumps({"Opcode": op, "Space": "SNES", "Operands": operands or []}))

    def read(self, address: int, size: int) -> bytes:
        self._send("GetAddress", [f"{address:X}", f"{size:X}"])
        data = bytearray()
        while len(data) < size:
            frame = self.ws.recv(timeout=5)
            if not isinstance(frame, bytes) or not frame or len(data) + len(frame) > size:
                raise RuntimeError("Resposta inesperada do QUsb2Snes")
            data.extend(frame)
        return bytes(data)

    def write(self, address: int, data: bytes):
        # QUsb2Snes / firmware USB accept up to 1024 bytes per binary frame.
        self._send("PutAddress", [f"{address:X}", f"{len(data):X}"])
        for at in range(0, len(data), 1024):
            self.ws.send(data[at:at + 1024])

    def get_file(self, path: str) -> bytes:
        if not path or not path.startswith("/") or len(path) > 255:
            raise RuntimeError("Caminho inválido para GetFile")
        self._send("GetFile", [path])
        reply = self.ws.recv(timeout=10)
        if not isinstance(reply, str):
            raise RuntimeError("Resposta inesperada do GetFile")
        try:
            info = json.loads(reply)
            size = int(info["Results"][0], 16)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"GetFile recusado: {reply[:120]}") from exc
        if size < 0 or size > 64 * 1024 * 1024:
            raise RuntimeError("Tamanho de arquivo inesperado")
        data = bytearray()
        while len(data) < size:
            frame = self.ws.recv(timeout=20)
            if not isinstance(frame, bytes) or not frame or len(data) + len(frame) > size:
                raise RuntimeError("Resposta binária inesperada do GetFile")
            data.extend(frame)
        return bytes(data)

    def put_file(self, path: str, data: bytes):
        if not path or not path.startswith("/"):
            raise RuntimeError("Caminho inválido para PutFile")
        self._send("PutFile", [path, f"{len(data):X}"])
        for at in range(0, len(data), 1024):
            self.ws.send(data[at:at + 1024])

    def list_files(self, path: str) -> list[tuple[bool, str]]:
        if not path.startswith("/"):
            raise RuntimeError("Caminho inválido para List")
        self._send("List", [path])
        reply = self.ws.recv(timeout=10)
        if not isinstance(reply, str):
            raise RuntimeError("Resposta inesperada do List")
        results = json.loads(reply).get("Results", [])
        out = []
        for i in range(0, len(results) - 1, 2):
            out.append((str(results[i]) == "0", str(results[i + 1])))
        return out

    def make_dir(self, path: str):
        self._send("MakeDir", [path])

    def remove_file(self, path: str):
        self._send("Remove", [path])

    def close(self):
        self.ws.close()


def rom_md5(data: bytes) -> str:
    """RetroAchievements SNES hash: strip a 512-byte copier header when present."""
    header = 512 if (len(data) % 0x2000) == 512 else 0
    return hashlib.md5(data[header:]).hexdigest()


def rom_sram_size(data: bytes) -> int:
    """Best-effort SNES save-RAM size from the internal header, defaulting to 8 KiB."""
    header = 512 if (len(data) % 0x2000) == 512 else 0
    body = data[header:]
    offsets = [0x7FC0, 0xFFC0]
    if len(body) > 0x410000:
        offsets.append(0x40FFC0)
    for off in offsets:
        if off + 0x20 > len(body):
            continue
        comp = int.from_bytes(body[off + 0x1C:off + 0x1E], "little")
        chk = int.from_bytes(body[off + 0x1E:off + 0x20], "little")
        if (comp ^ 0xFFFF) != chk:
            continue
        ram = body[off + 0x18]
        if ram == 0:
            return 0x2000
        size = 0x400 << ram
        if 0x400 <= size <= 0x80000:
            return size
    return 0x2000


def _write_block(client, address: int, block: bytes) -> None:
    # Every publication zeroes the magic first, writes the body, then magic last.
    client.write(address, b"\x00\x00")
    client.write(address + 2, block[2:])
    client.write(address, block[:2])


def _status_block(source: int, status: int, key: int, gen: int, req: int = 0) -> bytes:
    return build_ra_block(
        source=source, status=status, title="", rows=[], unlocked=0,
        unlocked_hardcore=0, points=0, points_total=0, game_id=0,
        gen=gen, key=key, req=req, flags=0,
    )


def _request_current(client, op: int, seq: int, answered_must_match: bool = False) -> bool:
    try:
        check = client.read(NETBLK_ADDRESS, NETBLK_SIZE)
        block = parse_netblock(check)
        if block.mode != "menu" or check[26] & 1:
            return False
        if client.read(WIFI_ADDRESS, 2) != bytes((op, seq)):
            return False
        if answered_must_match and client.read(WIFI_ADDRESS + 162, 1) != bytes((seq,)):
            return False
        return True
    except Exception:
        return False


def _apply_cloud_fields(payload: bytes, cloud: CloudBackend | None) -> bytes:
    if cloud is None:
        return payload
    data = bytearray(payload)
    state = cloud.state
    data[WQ_A_CLOUD] = state
    data[WQ_A_CLOUD_CODE:WQ_A_CLOUD_CODE + 8] = _display_field(
        cloud.code if state == WQ_CLOUD_PAIRING else "", 8)
    data[WQ_A_CLOUD_USER:WQ_A_CLOUD_USER + 33] = _display_field(
        cloud.user if state == WQ_CLOUD_PAIRED else "", 33)
    return bytes(data)


_CLOUD_FIELD_OPS = (STATUS, CONNECT, FORGET, PAIR, UNPAIR, BACKUP, BACKUP_DEL)


def _write_answer(client, payload: bytes, status: int, op: int, seq: int,
                  wipe_password: bool = False, cloud: CloudBackend | None = None) -> None:
    if op in _CLOUD_FIELD_OPS:
        payload = _apply_cloud_fields(payload, cloud if cloud is not None else _ACTIVE_CLOUD)
    client.write(WIFI_ADDRESS + 165, payload)
    if wipe_password:
        client.write(WIFI_ADDRESS + 35, bytes(64))
    client.write(WIFI_ADDRESS + 163, bytes((status, op)))
    client.write(WIFI_ADDRESS + 162, bytes((seq,)))


def _bsx_write_text(client, bsx: BSXBackend, txt_mark: bool) -> None:
    try:
        client.write(LINKTXT_ADDRESS, bsx.linktxt_block(txt_mark))
    except Exception:
        pass


def _handle_bsx_status(client, bsx: BSXBackend, op: int, seq: int, connected: bool,
                       ssid: str, log: Callable[[str], None]) -> None:
    try:
        refresh = client.read(WIFI_ADDRESS + 2, 1)[0]
        txt_mark = client.read(WIFI_ADDRESS + 7, 1)[0] == WQ_BSX_TXT_MARK
    except Exception:
        refresh, txt_mark = 0, False
    if bsx.enabled and refresh == 1:
        now = time.monotonic()
        if bsx.last_fetch == 0.0 or now - bsx.last_fetch >= 30.0:
            bsx.refresh(force=True)
    payload = _bsx_state_payload(connected, ssid, bsx, txt_mark)
    if not _request_current(client, op, seq):
        return
    _bsx_write_text(client, bsx, txt_mark)
    _write_answer(client, payload, ST_OK, op, seq)
    log(f"Satellaview: lista={bsx.n_value()} seleção={bsx.selected_index()} "
        f"online={bool(bsx.flags_value() & WQ_BSXF_ONLINE)}")


def _handle_bsx_set(client, bsx: BSXBackend, op: int, seq: int, connected: bool,
                    ssid: str, log: Callable[[str], None]) -> None:
    try:
        req = client.read(WIFI_ADDRESS + 2, 6)
        what, src, gen, keep, speed = req[:5]
        txt_mark = req[5] == WQ_BSX_TXT_MARK
    except Exception:
        what = src = gen = keep = speed = 0
        txt_mark = False
    status = ST_FAIL
    ok = True
    if what & ~(WQ_BSX_SET_SRC | WQ_BSX_SET_KEEP | WQ_BSX_SET_SPEED):
        ok = False
    if ok and (what & WQ_BSX_SET_SRC):
        if gen != bsx.gen:
            status = ST_BSX_STALE
            ok = False
        elif not bsx.set_source(src):
            ok = False
    if ok and (what & WQ_BSX_SET_KEEP):
        if not bsx.set_keep(keep):
            ok = False
    if ok and (what & WQ_BSX_SET_SPEED):
        if not bsx.set_speed(speed):
            ok = False
    if ok:
        status = ST_OK
    payload = _bsx_state_payload(connected, ssid, bsx, txt_mark)
    if not _request_current(client, op, seq):
        return
    _bsx_write_text(client, bsx, txt_mark)
    _write_answer(client, payload, status, op, seq)
    if status == ST_OK:
        log(f"Satellaview: opção atualizada (fonte={bsx.selected_index()}, "
            f"velocidade={'original' if bsx.original_speed else 'rápida'})")
    elif status == ST_BSX_STALE:
        log("Satellaview: lista mudou; escolha recusada e nova lista enviada")
    else:
        log("Satellaview: valor recusado")


def _bsx_schedule_data(bsx: BSXBackend, page: int, fetch: bool) -> tuple[dict, bool]:
    cache = None
    state = WQ_SC_NONE
    if bsx.selected_index() == WQ_BSX_CARD:
        state = WQ_SC_CARD
    elif bsx.selected_transmission() is None:
        state = WQ_SC_NOTX
    else:
        try:
            cache = bsx.fetch_schedule(fetch=fetch)
        except BSXError as exc:
            state = WQ_SC_NONET if exc.kind == "network" else WQ_SC_NONE
            cache = bsx.schedule_cache.get(bsx.selected_transmission().slug)
        except (OSError, ValueError, TimeoutError):
            state = WQ_SC_NONET
            cache = bsx.schedule_cache.get(bsx.selected_transmission().slug)
        else:
            if cache is None:
                state = WQ_SC_NONE if not fetch else WQ_SC_NONET
            elif not cache.entries:
                state = WQ_SC_NONE
            else:
                state = WQ_SC_OK
    return bsx.schedule_payload_data(cache, page, state), state == WQ_SC_OK


def _handle_bsx_sched(client, bsx: BSXBackend, op: int, seq: int, connected: bool,
                      ssid: str, log: Callable[[str], None]) -> None:
    try:
        req = client.read(WIFI_ADDRESS + 2, 2)
        page, fetch = req[0], req[1] == 1
    except Exception:
        page, fetch = 0, False
    if fetch:
        busy = _base_payload(connected, ssid)
        busy[51] = 0
        busy[52] = ord("S")
        if not _request_current(client, op, seq):
            return
        _write_answer(client, bytes(busy), ST_BUSY, op, seq)
    data, _ = _bsx_schedule_data(bsx, page, fetch)
    payload = _bsx_sched_payload(connected, ssid, data)
    if fetch:
        if not _request_current(client, op, seq, answered_must_match=True):
            return
    elif not _request_current(client, op, seq):
        return
    _write_answer(client, payload, ST_OK, op, seq)
    log(f"Satellaview: agenda {data.get('day', '')} estado={data.get('state')} "
        f"itens={data.get('total')} página={data.get('page')}")


def _handle_bsx_load(client, net_raw: bytes, bsx: BSXBackend, load_no: int,
                     connected: bool, ssid: str, log: Callable[[str], None]) -> None:
    pages = None
    if bsx.enabled and bsx.online:
        try:
            pages = bsx.fetch_page_window(timeout=0.8)
        except Exception:
            pages = None
    if pages:
        try:
            client.write(BSX_PAGE_ADDRESS, pages)
        except Exception as exc:
            log(f"Satellaview/BS-X: falha ao gravar páginas: {exc}")
    host = bytearray(net_raw[448:512])
    if host[:2] != b"HS":
        host[:] = host_area(0, connected, False, False, bsx.online, load_no)
    else:
        host[3] = host[3] | (NB_HS_F_BSX if bsx.online else 0)
        host[NB_HS_BSX_ACK] = load_no & 0xFF
    try:
        client.write(HOST_ADDRESS, bytes(host))
    except Exception:
        return
    log(f"BS-X: carga {load_no} reconhecida"
        + (" com páginas do GameDB" if pages else " sem páginas novas"))


def _publish_lroom(client, cloud: CloudBackend, state: dict) -> None:
    hcaps = 0
    if cloud.patches_enabled:
        hcaps |= LR_HC_PATCHES
    if cloud.enabled:
        hcaps |= LR_HC_CLOUDVER | LR_HC_CLOUDDEL
    flags = LR_F_PAIRED if cloud.paired else 0
    signature = (hcaps, flags)
    if state.get("lroom_sig") == signature:
        return
    state["lroom_sig"] = signature
    state["lroom_gen"] = ((state.get("lroom_gen", 0) + 1) & 0xFF) or 1
    block = bytearray(LROOM_HOST_LEN)
    block[0:2] = b"LR"
    block[2] = 1
    block[3] = 0
    block[4] = 0
    block[5] = 0
    block[LR_FLAGS] = flags
    block[LR_HCAPS] = hcaps
    block[LR_GEN] = state["lroom_gen"]
    try:
        client.write(LROOM_ADDRESS, bytes(block[:4]))
        client.write(LROOM_ADDRESS + 5, bytes(block[5:]))
        client.write(LROOM_ADDRESS + 4, bytes((state["lroom_gen"],)))
    except Exception:
        pass


def _publish_cloudidx(client, cloud: CloudBackend, state: dict, force: bool = False) -> None:
    if not cloud.enabled:
        return
    try:
        if not cloud.paired:
            if force or state.get("cloudidx_on"):
                client.write(CLOUDIDX_ADDRESS, b"\x00\x00")
                state["cloudidx_on"] = False
            return
        if not cloud.cloud_list_loaded:
            block = cloud.build_cloudidx({}, unavailable=True)
        else:
            block = cloud.build_cloudidx()
        client.write(CLOUDIDX_ADDRESS, b"\x00\x00")
        client.write(CLOUDIDX_ADDRESS + 2, block[2:])
        client.write(CLOUDIDX_ADDRESS, block[:2])
        state["cloudidx_on"] = True
    except Exception:
        pass


def _ensure_remote_dirs(client, path: str, made: set[str]) -> None:
    parts = path.rsplit("/", 1)[0].split("/")
    current = ""
    for part in parts:
        if not part:
            continue
        current += "/" + part
        if current in made:
            continue
        made.add(current)
        try:
            client.make_dir(current)
        except Exception:
            pass


def _backup_card_bytes(card_path: str, data: bytes, backup_root: Path) -> Path | None:
    try:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = backup_root / f"sd-{stamp}"
        local = target / card_path.lstrip("/")
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(data)
        manifest_path = target / "manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                manifest = {"files": []}
        except (OSError, ValueError):
            manifest = {"files": []}
        files = manifest.setdefault("files", [])
        if not any(f.get("path") == card_path for f in files if isinstance(f, dict)):
            files.append({"path": card_path, "backup": str(local.relative_to(target)),
                          "size": len(data)})
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return target
    except OSError:
        return None


def _remote_file_exists(client, card_path: str) -> bool:
    parent, _, name = card_path.rpartition("/")
    parent = parent or "/"
    try:
        return any((not is_dir) and entry == name
                   for is_dir, entry in client.list_files(parent))
    except Exception:
        return False


def _write_card_file(client, card_path: str, data: bytes, write_allowed: bool,
                     backup_root: Path, made_dirs: set[str]) -> bool:
    """Write a card file, backing up any existing content and checking the result.

    Returns True when bytes were written, False when the card already held the
    same bytes.  Raises PermissionError if writes are disabled and RuntimeError
    for card/readback failures.
    """
    if not write_allowed:
        raise PermissionError("gravação no cartão SD desabilitada")
    existing = None
    if _remote_file_exists(client, card_path):
        try:
            existing = client.get_file(card_path)
        except Exception:
            existing = None
    if existing is not None and existing == data:
        return False
    if existing is not None:
        if _backup_card_bytes(card_path, existing, backup_root) is None:
            raise RuntimeError("não foi possível criar o backup local")
    _ensure_remote_dirs(client, card_path, made_dirs)
    client.put_file(card_path, data)
    try:
        check = client.get_file(card_path)
    except Exception:
        check = None
    if check is not None and check != data:
        try:
            client.remove_file(card_path)
        except Exception:
            pass
        raise RuntimeError("leitura de verificação não confere")
    return True


def _list_card_files(client, root: str, depth: int = 0):
    if depth > 12:
        return
    try:
        entries = client.list_files(root)
    except Exception:
        return
    for is_dir, name in entries:
        if name in (".", ".."):
            continue
        path = root.rstrip("/") + "/" + name
        if is_dir:
            yield from _list_card_files(client, path, depth + 1)
        else:
            yield path


def _sync_one_cloud_file(client, cloud: CloudBackend, card_path: str) -> bool:
    try:
        data = client.get_file(card_path)
    except Exception:
        return False
    md5 = hashlib.md5(data).hexdigest()
    restored = cloud.sync_manifest.get("restored", {})
    if isinstance(restored, dict) and restored.get(card_path) == md5:
        return False
    prev = cloud.sync_manifest.get("files", {}).get(card_path)
    info = cloud.cloud_files.get(card_path)
    if prev == md5 and info is not None and int(info.get("size", -1)) == len(data):
        return False
    cloud.cloud_upload(card_path, data)
    cloud.sync_manifest.setdefault("files", {})[card_path] = md5
    restored = cloud.sync_manifest.get("restored")
    if isinstance(restored, dict):
        restored.pop(card_path, None)
    cloud._save_sync()
    return True


def _sync_all_saves(client, cloud: CloudBackend) -> int:
    count = 0
    roots = ("/sd2snes/saves/", "/sd2snes/states/", "/sd2snes/cheats/", "/sd2snes/patches/")
    for path in _list_card_files(client, "/sd2snes"):
        if not (path.startswith(roots) or path == "/sd2snes/config.yml"):
            continue
        try:
            if _sync_one_cloud_file(client, cloud, path):
                count += 1
        except CloudError:
            raise
        except Exception:
            continue
    cloud.refresh_cloud_list()
    return count


def _cloud_op_payload(connected: bool, ssid: str, payload_extra: dict | None = None) -> bytearray:
    payload = _base_payload(connected, ssid)
    payload[51] = 0
    payload[52] = ord("V")
    payload[53] = WQ_CV_R_NONE
    if payload_extra:
        for offset, data in payload_extra.items():
            if isinstance(data, int):
                payload[offset] = data & 0xFF
            else:
                payload[offset:offset + len(data)] = data
    return payload


def _cv_reason(exc: CloudError) -> int:
    return {
        "nonet": WQ_CV_R_NONET, "noinet": WQ_CV_R_NOINET,
        "notpaired": WQ_CV_R_NOTPAIRED, "rate": WQ_CV_R_RATE,
        "quota": WQ_CV_R_RATE, "busy": WQ_CV_R_BUSY,
        "gone": WQ_CV_R_GONE, "badarg": WQ_CV_R_BADARG,
        "damaged": WQ_CV_R_DAMAGED, "card": WQ_CV_R_CARD,
        "unsup": WQ_CV_R_UNSUP,
    }.get(exc.kind, WQ_CV_R_UNKNOWN)


def _patch_payload(connected: bool, ssid: str, reason: int = WQ_PX_R_NONE,
                   *, n: int = 0, gen: int = 0, flags: int = 0, total: int = 0,
                   retry: int = 0, pairhelps: int = 0,
                   phase: int = 0, file_i: int = 0, files: int = 0, pct: int = 0,
                   done: int = 0, size: int = 0, tick: int = 0, name: str = "") -> bytes:
    payload = _base_payload(connected, ssid)
    payload[51] = 0
    payload[52] = ord("X")
    payload[53] = reason & 0xFF
    if phase:
        payload[WQ_A_PX_PHASE] = phase & 0xFF
        payload[WQ_A_PX_FILE] = file_i & 0xFF
        payload[WQ_A_PX_FILES] = files & 0xFF
        payload[WQ_A_PX_PCT] = pct & 0xFF
        payload[WQ_A_PX_DONE:WQ_A_PX_DONE + 4] = (done & 0xFFFFFFFF).to_bytes(4, "little")
        payload[WQ_A_PX_SIZE:WQ_A_PX_SIZE + 4] = (size & 0xFFFFFFFF).to_bytes(4, "little")
        payload[WQ_A_PX_TICK] = tick & 0xFF
        payload[WQ_A_PX_NAME:WQ_A_PX_NAME + WQ_A_PX_NAME_LEN] = _display_field(name, WQ_A_PX_NAME_LEN)
    else:
        payload[WQ_A_PX_N:WQ_A_PX_N + 2] = (n & 0xFFFF).to_bytes(2, "little")
        payload[WQ_A_PX_GEN] = gen & 0xFF
        payload[WQ_A_PX_FLAGS] = flags & 0xFF
        payload[WQ_A_PX_TOTAL:WQ_A_PX_TOTAL + 2] = (total & 0xFFFF).to_bytes(2, "little")
        payload[WQ_A_PX_RETRY:WQ_A_PX_RETRY + 2] = (retry & 0xFFFF).to_bytes(2, "little")
        payload[WQ_A_PX_PAIRHELPS] = pairhelps & 0xFF
    return bytes(payload)


def _handle_cloud_account(client, cloud: CloudBackend, op: int, seq: int, connected: bool,
                          ssid: str, log: Callable[[str], None], cloud_state: dict,
                          write_allowed: bool = False) -> None:
    if op == PAIR:
        if not cloud.enabled:
            payload = _base_payload(connected, ssid)
            if not _request_current(client, op, seq):
                return
            _write_answer(client, bytes(payload), ST_FAIL, op, seq, cloud=cloud)
            return
        try:
            code = cloud.pair_start()
            payload = bytes(_base_payload(connected, ssid))
            _write_answer(client, payload, ST_OK, op, seq, cloud=cloud)
            log(f"Nuvem: código de pareamento {code} (válido por 10 minutos)")
        except CloudError as exc:
            payload = bytes(_base_payload(connected, ssid))
            _write_answer(client, payload, ST_FAIL, op, seq, cloud=cloud)
            log(f"Nuvem: não foi possível pedir código ({exc})")
        return
    if op == UNPAIR:
        if not cloud.enabled or not cloud.paired:
            payload = bytes(_base_payload(connected, ssid))
            if not _request_current(client, op, seq):
                return
            _write_answer(client, payload, ST_FAIL, op, seq, cloud=cloud)
            return
        cloud.unpair()
        _publish_lroom(client, cloud, cloud_state)
        _publish_cloudidx(client, cloud, cloud_state, force=True)
        payload = bytes(_base_payload(connected, ssid))
        _write_answer(client, payload, ST_OK, op, seq, cloud=cloud)
        log("Nuvem: conta removida do notebook")
        return
    if op == BACKUP:
        if not cloud.enabled or not cloud.paired:
            payload = bytes(_base_payload(connected, ssid))
            if not _request_current(client, op, seq):
                return
            _write_answer(client, payload, ST_FAIL, op, seq, cloud=cloud)
            return
        if not _request_current(client, op, seq):
            return
        payload = bytes(_base_payload(connected, ssid))
        _write_answer(client, payload, ST_BUSY, op, seq, cloud=cloud)
        try:
            count = _sync_all_saves(client, cloud)
            _publish_cloudidx(client, cloud, cloud_state, force=True)
            log(f"Nuvem: backup enviado ({count} arquivo(s) novo(s)/alterado(s))")
            status = ST_OK
        except CloudError as exc:
            log(f"Nuvem: backup falhou ({exc})")
            status = ST_NONET if exc.kind in ("nonet", "noinet") else ST_FAIL
        if _request_current(client, op, seq, answered_must_match=True):
            _write_answer(client, payload, status, op, seq, cloud=cloud)
        return
    if op == BACKUP_DEL:
        try:
            raw = client.read(WIFI_ADDRESS + 2, 159).split(b"\x00", 1)[0]
            path = raw.decode("cp1252", errors="replace")
        except Exception:
            path = ""
        if not cloud.enabled or not cloud.paired or not path.startswith("/"):
            payload = bytes(_base_payload(connected, ssid))
            if not _request_current(client, op, seq):
                return
            _write_answer(client, payload, ST_FAIL, op, seq, cloud=cloud)
            return
        if not _request_current(client, op, seq):
            return
        payload = bytes(_base_payload(connected, ssid))
        _write_answer(client, payload, ST_BUSY, op, seq, cloud=cloud)
        status = ST_OK
        try:
            cloud.cloud_delete(path)
            cloud.refresh_cloud_list()
            _publish_cloudidx(client, cloud, cloud_state, force=True)
            log(f"Nuvem: cópia removida do arquivo {path}")
        except CloudError as exc:
            status = ST_NONET if exc.kind in ("nonet", "noinet") else ST_FAIL
            log(f"Nuvem: remoção falhou ({exc})")
        if _request_current(client, op, seq, answered_must_match=True):
            _write_answer(client, payload, status, op, seq, cloud=cloud)
        return


def _handle_patch_list(client, cloud: CloudBackend, op: int, seq: int, connected: bool,
                       ssid: str, log: Callable[[str], None], px_state: dict) -> None:
    try:
        crc_raw = client.read(WIFI_ADDRESS + 2, 8)
        crc = crc_raw.decode("ascii").upper()
        if len(crc) != 8 or any(ch not in "0123456789ABCDEF" for ch in crc):
            raise ValueError
        fetch = client.read(WIFI_ADDRESS + 10, 1)[0] == 1
        lang = client.read(WIFI_ADDRESS + 11, 1)[0]
        caps = client.read(WIFI_ADDRESS + 12, 1)[0]
    except Exception:
        payload = _patch_payload(connected, ssid, WQ_PX_R_BADARG)
        _write_answer(client, payload, ST_FAIL, op, seq, cloud=cloud)
        return
    cached = px_state.get("list")
    use_cache = bool(not fetch and cached and cached.get("crc") == crc)
    if fetch or not use_cache:
        payload = _patch_payload(connected, ssid, 0)
        if not _request_current(client, op, seq):
            return
        _write_answer(client, payload, ST_BUSY, op, seq, cloud=cloud)
        if not cloud.patches_enabled:
            reason = WQ_PX_R_UNKNOWN
            if _request_current(client, op, seq, answered_must_match=True):
                _write_answer(client, _patch_payload(connected, ssid, reason), ST_FAIL,
                              op, seq, cloud=cloud)
            return
        try:
            data = cloud.patch_list(crc)
            px_state["list"] = {"crc": crc, "data": data}
        except CloudError as exc:
            reason, retry, pairhelps = patch_reason(exc)
            log(f"Patches: falha ao consultar {crc} ({exc})")
            if _request_current(client, op, seq, answered_must_match=True):
                _write_answer(client, _patch_payload(connected, ssid, reason, retry=retry,
                                                     pairhelps=pairhelps), ST_FAIL,
                              op, seq, cloud=cloud)
            return
    data = px_state.get("list", {}).get("data", {}) if crc == (px_state.get("list") or {}).get("crc") else {}
    px_state["gen"] = (px_state.get("gen", 0) + 1) & 0xFF or 1
    gen = px_state["gen"]
    block, n, total, flags = build_patchlist(seq, gen, crc, lang, caps, data, cloud.paired)
    try:
        _write_block(client, PATCHLIST_ADDRESS, block)
    except Exception:
        pass
    payload = _patch_payload(connected, ssid, 0, n=n, gen=gen, flags=flags, total=total)
    if fetch or not use_cache:
        if not _request_current(client, op, seq, answered_must_match=True):
            return
    elif not _request_current(client, op, seq):
        return
    _write_answer(client, payload, ST_OK, op, seq, cloud=cloud)
    log(f"Patches {crc}: {n} de {total} entradas")


def _handle_patch_pic(client, cloud: CloudBackend, op: int, seq: int, connected: bool,
                      ssid: str, log: Callable[[str], None]) -> None:
    try:
        req = client.read(WIFI_ADDRESS + 2, 15)
        src = req[0]
        entry_id_num = int.from_bytes(req[1:5], "little")
        n = req[5]
        crc = req[6:14].decode("ascii").upper()
        fmt = req[14]
        if src not in (1, 2, 3) or not entry_id_num or len(crc) != 8 or fmt not in (0, 1):
            raise ValueError
    except Exception:
        payload = _patch_payload(connected, ssid, WQ_PX_R_BADARG)
        _write_answer(client, payload, ST_FAIL, op, seq, cloud=cloud)
        return
    source = {1: "rhp", 2: "rhdn", 3: "smwc"}[src]
    entry_id = f"{source}:{entry_id_num}"
    busy = _patch_payload(connected, ssid, 0)
    if not _request_current(client, op, seq):
        return
    _write_answer(client, busy, ST_BUSY, op, seq, cloud=cloud)
    if not cloud.patches_enabled:
        if _request_current(client, op, seq, answered_must_match=True):
            _write_answer(client, _patch_payload(connected, ssid, WQ_PX_R_NOPIC),
                          ST_FAIL, op, seq, cloud=cloud)
        return
    try:
        image = cloud.patch_image(crc, source, entry_id, n, fmt)
        if not image or len(image) > 8192 - 16:
            raise CloudError("nopic", "imagem ausente")
        size = 16 + len(image)
        padded = max(512, ((size + 511) // 512) * 512)
        block = bytearray(padded)
        block[0:2] = b"PG"
        block[2] = seq & 0xFF
        block[3] = n & 0xFF
        block[4] = src & 0xFF
        block[5:9] = entry_id_num.to_bytes(4, "little")
        block[9] = fmt & 0xFF
        block[10:12] = len(image).to_bytes(2, "little")
        block[16:16 + len(image)] = image
        _write_block(client, PATCHPIC_ADDRESS, bytes(block))
        if _request_current(client, op, seq, answered_must_match=True):
            _write_answer(client, _patch_payload(connected, ssid, 0), ST_OK, op, seq, cloud=cloud)
            log(f"Patches: imagem {entry_id} #{n} carregada")
    except CloudError as exc:
        reason, retry, pairhelps = patch_reason(exc)
        if reason == WQ_PX_R_NONE and exc.kind in ("badarg", "gone", "noinet", "nopic"):
            reason = WQ_PX_R_NOPIC
        if _request_current(client, op, seq, answered_must_match=True):
            _write_answer(client, _patch_payload(connected, ssid, reason, retry=retry,
                                                 pairhelps=pairhelps), ST_FAIL, op, seq, cloud=cloud)


def _handle_patch_get(client, cloud: CloudBackend, op: int, seq: int, connected: bool,
                      ssid: str, log: Callable[[str], None], write_allowed: bool,
                      backup_root: Path) -> None:
    try:
        req = client.read(WIFI_ADDRESS + 2, 15)
        src = req[0]
        entry_id_num = int.from_bytes(req[1:5], "little")
        crc = req[6:14].decode("ascii").upper()
        lang = req[14]
    except Exception:
        src = 0
        entry_id_num = 0
        crc = ""
    if src == 0:
        payload = _patch_payload(connected, ssid, 0)
        if not _request_current(client, op, seq):
            return
        _write_answer(client, payload, ST_OK, op, seq, cloud=cloud)
        return
    if src not in (1, 2, 3) or not entry_id_num or len(crc) != 8:
        payload = _patch_payload(connected, ssid, WQ_PX_R_BADARG)
        if not _request_current(client, op, seq):
            return
        _write_answer(client, payload, ST_FAIL, op, seq, cloud=cloud)
        return
    source = {1: "rhp", 2: "rhdn", 3: "smwc"}[src]
    entry_id = f"{source}:{entry_id_num}"
    tick = 0
    written_paths: list[str] = []
    made_dirs: set[str] = set()

    def send_progress(phase: int, file_i: int = 0, files: int = 0, pct: int = 0,
                      done: int = 0, size: int = 0, name: str = "", first: bool = False):
        nonlocal tick
        tick = (tick + 1) & 0xFF
        payload = _patch_payload(connected, ssid, 0, phase=phase, file_i=file_i,
                                 files=files, pct=pct, done=done, size=size,
                                 tick=tick, name=name)
        if first:
            if not _request_current(client, op, seq):
                raise RuntimeError("stale")
            _write_answer(client, payload, ST_BUSY, op, seq, cloud=cloud)
        else:
            client.write(WIFI_ADDRESS + 165, payload)
            client.write(WIFI_ADDRESS + 163, bytes((ST_BUSY, op)))

    def fail(reason: int, message: str = ""):
        if _request_current(client, op, seq, answered_must_match=True):
            payload = _patch_payload(connected, ssid, reason, tick=tick)
            _write_answer(client, payload, ST_FAIL, op, seq, cloud=cloud)
        if message:
            log(f"Patches: {message}")

    try:
        send_progress(WQ_PX_PH_PREP, 0, 0, 0, 0, 0, "", first=True)
    except RuntimeError:
        return
    if not write_allowed:
        fail(WQ_PX_R_CARD, "gravação no cartão SD desabilitada")
        return
    if not cloud.patches_enabled:
        fail(WQ_PX_R_UNKNOWN, "módulo de patches desligado")
        return
    try:
        lroom = client.read(LROOM_ADDRESS, 384)
        rom_path = lroom[128:384].split(b"\x00", 1)[0].decode("cp1252", errors="replace")
        if not rom_path.startswith("/") or "/" not in rom_path[1:]:
            fail(WQ_PX_R_BADARG, "LR_PATH inválido")
            return
        rom_dir, rom_base = rom_path.rsplit("/", 1)
        rom_dir = rom_dir or "/"
        stem = rom_base.rsplit(".", 1)[0] if "." in rom_base else rom_base
        manifest = None
        for attempt in range(60):
            try:
                status, data = cloud.patch_download_manifest(crc, source, entry_id)
            except CloudError as exc:
                reason, _, _ = patch_reason(exc)
                fail(reason, f"manifesto falhou ({exc})")
                return
            status_text = str(data.get("status") or "").lower() if isinstance(data, dict) else ""
            if status == 202 or status_text == "preparing":
                send_progress(WQ_PX_PH_PREP, 0, 0, 5, 0, 0, "")
                time.sleep(2.0)
                continue
            if status_text and status_text != "ready":
                fail(WQ_PX_R_NOINET if status_text not in ("gone", "not_found") else WQ_PX_R_GONE)
                return
            manifest = data.get("entry") if isinstance(data, dict) and isinstance(data.get("entry"), dict) else data
            break
        if not isinstance(manifest, dict):
            fail(WQ_PX_R_NOINET, "manifesto ausente")
            return
        files = manifest.get("files") if isinstance(manifest.get("files"), list) else []
        apply_files = [f for f in files if isinstance(f, dict) and
                       str(f.get("format") or "").lower() in ("ips", "bps")]
        if not apply_files:
            fail(WQ_PX_R_FORMAT, "nenhum arquivo IPS/BPS")
            return
        total_size = sum(int(f.get("size") or 0) for f in apply_files)
        if total_size > 64 * 1024 * 1024:
            fail(WQ_PX_R_SPACE, "arquivos grandes demais")
            return
        downloaded: list[tuple[dict, bytes]] = []
        done = 0
        for idx, f in enumerate(apply_files, 1):
            fmt = str(f.get("format")).lower()
            try:
                content = cloud.patch_file(str(f.get("download") or ""))
            except CloudError as exc:
                reason, _, _ = patch_reason(exc)
                fail(reason, f"download falhou ({exc})")
                return
            expected = f.get("sha256")
            if expected and hashlib.sha256(content).hexdigest().lower() != str(expected).lower():
                fail(WQ_PX_R_DAMAGED, "SHA-256 do patch não confere")
                return
            done += len(content)
            send_progress(WQ_PX_PH_DOWN, idx, len(apply_files),
                          int(done * 40 / max(total_size, 1)), done, total_size,
                          str(f.get("name") or ""))
            downloaded.append((f, content))
        # final names and writes
        targets: list[tuple[str, str, bytes]] = []
        for f, content in downloaded:
            fmt = str(f.get("format")).lower()
            ext = "." + fmt
            suffix = str(f.get("suffix") or "")
            def make_name(suf: str) -> tuple[str, str]:
                base = stem + suf + ext
                return base, (rom_dir.rstrip("/") + "/" + base)
            base, full = make_name(suffix)
            while (len(base.encode("cp1252", errors="replace")) + 1 > 128 or
                   len(full.encode("cp1252", errors="replace")) + 1 > 192) and suffix:
                suffix = suffix[:-1].rstrip()
                base, full = make_name(suffix)
            if len(base.encode("cp1252", errors="replace")) + 1 > 128 or \
                    len(full.encode("cp1252", errors="replace")) + 1 > 192:
                fail(WQ_PX_R_PATH, "nome do patch não cabe no caminho")
                return
            targets.append((base, full, content))
        for idx, (base, full, content) in enumerate(targets, 1):
            send_progress(WQ_PX_PH_WRITE, idx, len(targets),
                          40 + int(idx * 50 / len(targets)), done, total_size, base)
            try:
                changed = _write_card_file(client, full, content, True, backup_root, made_dirs)
                if changed:
                    written_paths.append(full)
            except Exception as exc:
                fail(WQ_PX_R_CARD, f"gravação falhou ({exc})")
                return
        first_name = targets[0][0]
        tick = (tick + 1) & 0xFF
        final = _patch_payload(connected, ssid, 0, phase=WQ_PX_PH_DONE, file_i=1,
                               files=len(targets), pct=100, done=done,
                               size=total_size, tick=tick, name=first_name)
        if _request_current(client, op, seq, answered_must_match=True):
            _write_answer(client, final, ST_OK, op, seq, cloud=cloud)
            log(f"Patches: instalado {entry_id} ({len(targets)} arquivo(s))")
    except Exception as exc:
        try:
            fail(WQ_PX_R_UNKNOWN, f"erro inesperado ({exc})")
        except Exception:
            pass


def _handle_cloud_vers(client, cloud: CloudBackend, op: int, seq: int, connected: bool,
                       ssid: str, log: Callable[[str], None], cloud_state: dict) -> None:
    try:
        req = client.read(WIFI_ADDRESS + 2, 153)
        path = req[0:150].split(b"\x00", 1)[0].decode("cp1252", errors="replace")
        kind = req[150]
        lang = req[151]
        fetch = req[152]
    except Exception:
        path, kind, lang, fetch = "", 0, 0, 0
    busy = _cloud_op_payload(connected, ssid)
    if not _request_current(client, op, seq):
        return
    _write_answer(client, bytes(busy), ST_BUSY, op, seq, cloud=cloud)

    def fail(reason: int, retry: int = 0, message: str = ""):
        if _request_current(client, op, seq, answered_must_match=True):
            payload = _cloud_op_payload(connected, ssid)
            payload[WQ_A_CV_REASON] = reason
            payload[WQ_A_CV_RETRY:WQ_A_CV_RETRY + 2] = (retry & 0xFFFF).to_bytes(2, "little")
            _write_answer(client, bytes(payload), ST_FAIL, op, seq, cloud=cloud)
        if message:
            log(f"Nuvem: {message}")

    if not cloud.enabled:
        fail(WQ_CV_R_UNSUP, message="nuvem desligada")
        return
    if not cloud.paired:
        fail(WQ_CV_R_NOTPAIRED, message="conta não pareada")
        return
    if derive_slot_paths(path, kind) is None:
        fail(WQ_CV_R_BADARG, message="caminho/kind inválido")
        return
    try:
        records, partial = cloud.cloud_versions_for_slots(path, kind, lang & 0x0F)
        block, gen = cloud.build_cloudver(seq, records, kind, partial)
        _write_block(client, CLOUDVER_ADDRESS, block)
        cloud_state["cvl"] = {"gen": gen, "path": path, "kind": kind,
                              "records": records, "seq": seq}
        if not _request_current(client, op, seq, answered_must_match=True):
            return
        payload = _cloud_op_payload(connected, ssid)
        payload[WQ_A_CV_N] = min(len(records), 255)
        payload[WQ_A_CV_GEN] = gen & 0xFF
        payload[WQ_A_CV_FLAGS] = WQ_CVF_PARTIAL if partial else 0
        _write_answer(client, bytes(payload), ST_OK, op, seq, cloud=cloud)
        log(f"Nuvem: {len(records)} cópia(s) para {path}")
    except CloudError as exc:
        fail(_cv_reason(exc), exc.retry_minutes, f"lista falhou ({exc})")


def _handle_cloud_get(client, cloud: CloudBackend, op: int, seq: int, connected: bool,
                      ssid: str, log: Callable[[str], None], cloud_state: dict,
                      write_allowed: bool, backup_root: Path) -> None:
    try:
        req = client.read(WIFI_ADDRESS + 2, 156)
        path = req[0:150].split(b"\x00", 1)[0].decode("cp1252", errors="replace")
        kind = req[150]
        lang = req[151]
        fetch = req[152]
        gen = req[153]
        ent = req[154]
        dst = req[155]
    except Exception:
        path, kind, lang, gen, ent, dst = "", 0, 0, 0, 0xFF, 0
    if ent == 0xFF:
        payload = _cloud_op_payload(connected, ssid)
        if not _request_current(client, op, seq):
            return
        _write_answer(client, bytes(payload), ST_OK, op, seq, cloud=cloud)
        return
    tick = 0
    made_dirs: set[str] = set()

    def send_progress(phase: int, pct: int, first: bool = False, rflags: int | None = None):
        nonlocal tick
        tick = (tick + 1) & 0xFF
        payload = _cloud_op_payload(connected, ssid)
        payload[WQ_A_CV_PHASE] = phase & 0xFF
        payload[WQ_A_CV_PCT] = pct & 0xFF
        payload[WQ_A_CV_TICK] = tick & 0xFF
        if rflags is not None:
            payload[WQ_A_CV_RFLAGS] = rflags & 0xFF
        if first:
            if not _request_current(client, op, seq):
                raise RuntimeError("stale")
            _write_answer(client, bytes(payload), ST_BUSY, op, seq, cloud=cloud)
        else:
            client.write(WIFI_ADDRESS + 165, bytes(payload))
            client.write(WIFI_ADDRESS + 163, bytes((ST_BUSY, op)))

    def fail(reason: int, retry: int = 0, message: str = ""):
        if _request_current(client, op, seq, answered_must_match=True):
            payload = _cloud_op_payload(connected, ssid)
            payload[WQ_A_CV_REASON] = reason
            payload[WQ_A_CV_RETRY:WQ_A_CV_RETRY + 2] = (retry & 0xFFFF).to_bytes(2, "little")
            _write_answer(client, bytes(payload), ST_FAIL, op, seq, cloud=cloud)
        if message:
            log(f"Nuvem: {message}")

    try:
        send_progress(WQ_CV_PH_PREP, 0, first=True)
    except RuntimeError:
        return
    if not write_allowed:
        fail(WQ_CV_R_CARD, message="gravação no cartão SD desabilitada")
        return
    if not cloud.enabled or not cloud.paired:
        fail(WQ_CV_R_NOTPAIRED, message="conta não pareada")
        return
    cvl = cloud_state.get("cvl")
    if not cvl or cvl.get("seq") is None or gen != cvl.get("gen") or kind != cvl.get("kind"):
        fail(WQ_CV_R_STALE, message="geração da lista mudou")
        return
    if path != cvl.get("path"):
        if derive_slot_paths(path, kind) != derive_slot_paths(cvl.get("path", ""), kind):
            fail(WQ_CV_R_BADARG, message="caminho diferente da lista")
            return
    records = cvl.get("records", [])
    if ent >= len(records):
        fail(WQ_CV_R_BADARG, message="índice de cópia inválido")
        return
    dst = dst & 0x03
    slots = derive_slot_paths(path, kind)
    if slots is None:
        fail(WQ_CV_R_BADARG)
        return
    record = records[ent]
    try:
        data = cloud.cloud_download(record.get("path", path), record.get("version"))
        send_progress(WQ_CV_PH_DOWN, 50)
        if record.get("bytes") and len(data) != int(record["bytes"]):
            fail(WQ_CV_R_DAMAGED, message="tamanho baixado não confere")
            return
        dest_path = slots[dst]
        existing = None
        if _remote_file_exists(client, dest_path):
            try:
                existing = client.get_file(dest_path)
            except Exception:
                existing = None
        if existing is not None and existing == data:
            tick = (tick + 1) & 0xFF
            final = _cloud_op_payload(connected, ssid)
            final[WQ_A_CV_PHASE] = WQ_CV_PH_DONE
            final[WQ_A_CV_PCT] = 100
            final[WQ_A_CV_TICK] = tick & 0xFF
            final[WQ_A_CV_RFLAGS] = WQ_CVRF_SAME
            if _request_current(client, op, seq, answered_must_match=True):
                _write_answer(client, bytes(final), ST_OK, op, seq, cloud=cloud)
            return
        send_progress(WQ_CV_PH_WRITE, 75)
        _write_card_file(client, dest_path, data, True, backup_root, made_dirs)
        restored = cloud.sync_manifest.setdefault("restored", {})
        if isinstance(restored, dict):
            restored[dest_path] = hashlib.md5(data).hexdigest()
            cloud._save_sync()
        send_progress(WQ_CV_PH_CHECK, 90)
        tick = (tick + 1) & 0xFF
        final = _cloud_op_payload(connected, ssid)
        final[WQ_A_CV_PHASE] = WQ_CV_PH_DONE
        final[WQ_A_CV_PCT] = 100
        final[WQ_A_CV_TICK] = tick & 0xFF
        if _request_current(client, op, seq, answered_must_match=True):
            _write_answer(client, bytes(final), ST_OK, op, seq, cloud=cloud)
            log(f"Nuvem: restaurado {record.get('path')} como {dest_path}")
    except CloudError as exc:
        reason = _cv_reason(exc)
        if reason == WQ_CV_R_GONE:
            fail(reason, message="cópia não existe mais")
        else:
            fail(reason, exc.retry_minutes, f"restauração falhou ({exc})")
    except Exception as exc:
        fail(WQ_CV_R_CARD, message=f"gravação falhou ({exc})")


def _handle_cloud_delete_op(client, cloud: CloudBackend, op: int, seq: int,
                            connected: bool, ssid: str, log: Callable[[str], None],
                            cloud_state: dict) -> None:
    try:
        req = client.read(WIFI_ADDRESS + 2, 156)
        path = req[0:150].split(b"\x00", 1)[0].decode("cp1252", errors="replace")
        kind = req[150]
        lang = req[151]
        fetch = req[152]
        gen = req[153]
        ent = req[154]
    except Exception:
        path, kind, gen, ent = "", 0, 0, 0

    def fail(reason: int, message: str = ""):
        if _request_current(client, op, seq):
            payload = _cloud_op_payload(connected, ssid)
            payload[WQ_A_CV_REASON] = reason
            _write_answer(client, bytes(payload), ST_FAIL, op, seq, cloud=cloud)
        if message:
            log(f"Nuvem: {message}")

    if not cloud.enabled or not cloud.paired:
        fail(WQ_CV_R_NOTPAIRED)
        return
    busy = _cloud_op_payload(connected, ssid)
    if not _request_current(client, op, seq):
        return
    _write_answer(client, bytes(busy), ST_BUSY, op, seq, cloud=cloud)
    try:
        if op == CLOUD_VDEL:
            cvl = cloud_state.get("cvl")
            if not cvl or gen != cvl.get("gen"):
                fail(WQ_CV_R_STALE)
                return
            records = cvl.get("records", [])
            if ent >= len(records):
                fail(WQ_CV_R_BADARG)
                return
            rec = records[ent]
            if rec.get("flags", 0) & 0x01:
                fail(WQ_CV_R_BADARG, message="cópia atual: use apagar o arquivo")
                return
            cloud.cloud_delete(rec.get("path", path), rec.get("version"))
            cloud.refresh_cloud_list()
            _publish_cloudidx(client, cloud, cloud_state, force=True)
            if _request_current(client, op, seq, answered_must_match=True):
                _write_answer(client, bytes(_cloud_op_payload(connected, ssid)),
                              ST_OK, op, seq, cloud=cloud)
            return
        # GDEL: all files of the game matching base name and patch variants
        slots = derive_slot_paths(path, kind)
        if slots is None:
            fail(WQ_CV_R_BADARG)
            return
        base_name = path.rsplit("/", 1)[-1]
        base_stem = base_name
        for ext in (".01.srm", ".srm", ".02.state", ".state", ".mpk", ".ips", ".bps"):
            if base_stem.lower().endswith(ext):
                base_stem = base_stem[:-len(ext)]
                break
        cloud.refresh_cloud_list()
        matches = []
        for p in cloud.cloud_files:
            if not any(p.startswith(prefix) for prefix in (
                    "/sd2snes/saves/", "/sd2snes/states/", "/sd2snes/cheats/", "/sd2snes/patches/")):
                continue
            leaf = p.rsplit("/", 1)[-1]
            stem_leaf = leaf.rsplit(".", 1)[0]
            for ext in (".01", ".02", ".03", ".srm", ".state"):
                if stem_leaf.lower().endswith(ext):
                    stem_leaf = stem_leaf[:-len(ext)]
                    break
            if stem_leaf == base_stem or stem_leaf.startswith(base_stem + " - "):
                matches.append(p)
        total = len(matches)
        deleted = 0
        failed = 0
        for idx, p in enumerate(matches, 1):
            try:
                cloud.cloud_delete(p)
                deleted += 1
            except CloudError as exc:
                if exc.kind == "gone":
                    deleted += 1
                else:
                    failed += 1
            payload = _cloud_op_payload(connected, ssid)
            payload[WQ_A_CVD_DELETED] = min(deleted, 255)
            payload[WQ_A_CVD_TOTAL] = min(total, 255)
            client.write(WIFI_ADDRESS + 165, bytes(payload))
            client.write(WIFI_ADDRESS + 163, bytes((ST_BUSY, op)))
        cloud.refresh_cloud_list()
        _publish_cloudidx(client, cloud, cloud_state, force=True)
        if _request_current(client, op, seq, answered_must_match=True):
            final = _cloud_op_payload(connected, ssid)
            final[WQ_A_CVD_DELETED] = min(deleted, 255)
            final[WQ_A_CVD_FAILED] = min(failed, 255)
            _write_answer(client, bytes(final), ST_OK, op, seq, cloud=cloud)
            log(f"Nuvem: {deleted} arquivo(s) apagado(s), {failed} falha(s)")
    except CloudError as exc:
        fail(_cv_reason(exc), f"remoção falhou ({exc})")


def _fw_payload(connected: bool, ssid: str, *, cst: int = WQ_FWS_IDLE,
                cpct: int = 0, hst: int = WQ_FWS_ERROR, hpct: int = 0,
                flags: int = WQ_FWF_SHORTVER, err: int = WQ_FWE_NONE,
                tick: int = 0, cinst: str = "", clat: str = "",
                hlat: str = "", filename: str = "") -> bytes:
    payload = _base_payload(connected, ssid)
    payload[51] = 0
    payload[WQ_A_FW_MAGIC] = ord("F")
    payload[WQ_A_FW_CST] = cst & 0xFF
    payload[WQ_A_FW_CPCT] = cpct & 0x7F
    payload[WQ_A_FW_HST] = hst & 0xFF
    payload[WQ_A_FW_HPCT] = hpct & 0x7F
    payload[WQ_A_FW_FLAGS] = flags & 0xFF
    payload[WQ_A_FW_ERR] = err & 0xFF
    payload[WQ_A_FW_TICK] = tick & 0xFF
    payload[WQ_A_FW_CINST:WQ_A_FW_CINST + 20] = _display_field(cinst, 20)
    payload[WQ_A_FW_CLAT:WQ_A_FW_CLAT + 20] = _display_field(clat, 20)
    payload[WQ_A_FW_HLAT:WQ_A_FW_HLAT + 12] = _display_field(hlat, 12)
    payload[WQ_A_FW_FILE:WQ_A_FW_FILE + WQ_A_FW_FILELEN] = _display_field(filename, WQ_A_FW_FILELEN)
    return bytes(payload)


def _handle_fw_status(client, cloud: CloudBackend, op: int, seq: int, connected: bool,
                      ssid: str, block, log: Callable[[str], None], fw_state: dict) -> None:
    try:
        check = client.read(WIFI_ADDRESS + 2, 1)[0] == 1
    except Exception:
        check = False
    release = fw_state.get("release")
    last_check = fw_state.get("checked", 0.0)
    if check and (release is None or time.monotonic() - last_check >= 30.0):
        try:
            from internet_backend import latest_release
            release = latest_release()
            fw_state["release"] = release
            fw_state["checked"] = time.monotonic()
            fw_state["nettime"] = time.monotonic()
        except Exception as exc:
            log(f"Firmware: consulta HTTPS falhou ({exc})")
    installed = normalize_cart_version(block.firmware)
    latest = release_version(release) if release else ""
    flags = WQ_FWF_SHORTVER
    if not latest:
        flags |= WQ_FWF_NONET
    if latest:
        cst = WQ_FWS_AVAILABLE if is_newer(latest, installed) else WQ_FWS_IDLE
        status = ST_OK
    else:
        cst = WQ_FWS_IDLE
        status = ST_FAIL
    payload = _fw_payload(connected, ssid, cst=cst, cinst=installed, clat=latest,
                          flags=flags, tick=fw_state.get("tick", 0))
    if not _request_current(client, op, seq):
        return
    _write_answer(client, payload, status, op, seq, cloud=cloud)
    log(f"Firmware: cartucho {installed or '?'} / disponível {latest or '?'}")


def _handle_fw_install(client, cloud: CloudBackend, op: int, seq: int, connected: bool,
                       ssid: str, block, log: Callable[[str], None], fw_state: dict,
                       write_allowed: bool, backup_root: Path) -> None:
    try:
        what = client.read(WIFI_ADDRESS + 2, 1)[0]
    except Exception:
        what = 0
    installed = normalize_cart_version(block.firmware)
    release = fw_state.get("release")
    latest = release_version(release) if release else ""
    tick = fw_state.get("tick", 0)

    def fail(error: int, message: str = ""):
        payload = _fw_payload(connected, ssid, cst=WQ_FWS_ERROR, err=error,
                              cinst=installed, clat=latest, tick=tick)
        if _request_current(client, op, seq):
            _write_answer(client, payload, ST_FAIL, op, seq, cloud=cloud)
        if message:
            log(f"Firmware: {message}")

    if what != WQ_FW_CART:
        fail(WQ_FWE_OTHER, "atualização do host/Link não se aplica a este programa")
        return
    if not write_allowed:
        fail(WQ_FWE_OTHER, "gravação no cartão SD desabilitada")
        return
    if fw_state.get("installing"):
        fail(WQ_FWE_BUSY, "já existe uma instalação em curso")
        return
    if release is None or not latest:
        try:
            from internet_backend import latest_release
            release = latest_release()
            fw_state["release"] = release
            fw_state["checked"] = time.monotonic()
            latest = release_version(release)
        except Exception as exc:
            fail(WQ_FWE_NONET, f"consulta falhou ({exc})")
            return
    if not is_newer(latest, installed):
        fail(WQ_FWE_NOUPD, "nenhuma atualização disponível")
        return
    fw_state["installing"] = True
    busy_first = True

    def send_busy(state: int, pct: int, filename: str = ""):
        nonlocal tick, busy_first
        tick = (tick + 1) & 0xFF
        fw_state["tick"] = tick
        payload = _fw_payload(connected, ssid, cst=state, cpct=pct,
                              cinst=installed, clat=latest, tick=tick,
                              filename=filename)
        if busy_first:
            if not _request_current(client, op, seq):
                raise RuntimeError("stale")
            _write_answer(client, payload, ST_BUSY, op, seq, cloud=cloud)
            busy_first = False
        else:
            client.write(WIFI_ADDRESS + 165, payload)
            client.write(WIFI_ADDRESS + 163, bytes((ST_BUSY, op)))

    try:
        try:
            send_busy(WQ_FWS_DOWNLOADING, 0)
        except RuntimeError:
            return
        last_update = [0.0]
        def dl_progress(pct: int):
            now = time.monotonic()
            if now - last_update[0] >= 1.0:
                last_update[0] = now
                try:
                    send_busy(WQ_FWS_DOWNLOADING, max(0, min(pct, 100)))
                except Exception:
                    pass
        try:
            archive = download_archive(release, progress=dl_progress)
        except Exception as exc:
            fail(WQ_FWE_DOWNLOAD, f"download falhou ({exc})")
            return
        try:
            extract_files(archive)
        except Exception as exc:
            fail(WQ_FWE_IMAGE, f"pacote inválido ({exc})")
            return
        def inst_progress(phase: str, pct: int, rel: str):
            now = time.monotonic()
            if now - last_update[0] >= 0.4 or pct >= 100:
                last_update[0] = now
                try:
                    send_busy(WQ_FWS_WRITING, max(0, min(pct, 100)), rel)
                except Exception:
                    pass
        try:
            names = install_cartridge(client, archive, backup_root, progress=inst_progress)
        except Exception as exc:
            fail(WQ_FWE_WRITE, f"gravação falhou ({exc})")
            return
        tick = (tick + 1) & 0xFF
        final = _fw_payload(connected, ssid, cst=WQ_FWS_DONE, cpct=100,
                            cinst=installed, clat=latest, tick=tick,
                            filename=names[-1] if names else "")
        if _request_current(client, op, seq, answered_must_match=True):
            _write_answer(client, final, ST_OK, op, seq, cloud=cloud)
        log(f"Firmware: {latest} gravado no cartão ({len(names)} arquivos); desligue e ligue o console")
    finally:
        fw_state["installing"] = False


def _handle_ra_account(client, account: RAAccount, op: int, seq: int, connected: bool,
                       ssid: str, hardcore: bool, log: Callable[[str], None]) -> None:
    if op == RA_STATUS:
        account.verify_stored()
        state = account.state
        user = account.display_name if account.username else ""
        payload, result, answered = ra_account_answer(
            op, seq, connected, state, user, hardcore, ST_OK, ssid)
        _write_answer(client, payload, result[0], op, seq)
        log(f"RetroAchievements: estado {state} ({user or 'sem conta'})")
        return
    if op == RA_LOGOUT:
        account.logout()
        payload, result, answered = ra_account_answer(
            op, seq, connected, account.state, "", hardcore, ST_OK, ssid)
        _write_answer(client, payload, result[0], op, seq)
        log("RetroAchievements: conta removida do notebook")
        return
    if op != RA_LOGIN:
        return
    user_raw = client.read(WIFI_ADDRESS + 2, 33).split(b"\x00", 1)[0]
    pass_raw = client.read(WIFI_ADDRESS + 35, 64).split(b"\x00", 1)[0]
    username = user_raw.decode("latin1", errors="replace").strip()
    password = pass_raw.decode("latin1", errors="replace")
    payload, _, _ = ra_account_answer(
        op, seq, connected, 3, account.display_name or username, hardcore, ST_BUSY, ssid)
    # BUSY first; the password leaves WIFI_BLK before the answer is marked.
    _write_answer(client, payload, ST_BUSY, op, seq, wipe_password=True)
    log("RetroAchievements: autenticando…")
    state = account.state
    user = ""
    status = ST_FAIL
    if not account.enabled:
        status = ST_RA_OFF
        state = RA_MODULE_OFF
        log("RetroAchievements: módulo desligado na configuração")
    else:
        try:
            account.login(username, password=password)
            status = ST_OK
            state = account.state
            user = account.display_name or account.username
            log(f"RetroAchievements: conectado como {user}")
        except RAError as exc:
            if exc.kind == "denied":
                status = ST_RA_DENIED
                if account.username and account.token:
                    state = 2  # WQ_RA_REFUSED
                    account._refused = True
                    account._verified = False
                else:
                    state = 0  # WQ_RA_NOACCT
                log("RetroAchievements: usuário ou senha recusados")
            elif exc.kind == "network":
                status = ST_RA_NET
                state = account.state
                log("RetroAchievements: servidor inalcançável")
            elif exc.kind == "busy":
                status = ST_HOSTBUSY
                state = account.state
                log("RetroAchievements: servidor ocupado")
            else:
                status = ST_FAIL
                state = account.state
                log(f"RetroAchievements: falha no login ({exc})")
    if not _request_current(client, op, seq, answered_must_match=True):
        return
    payload, _, _ = ra_account_answer(op, seq, connected, state, user, hardcore, status, ssid)
    _write_answer(client, payload, status, op, seq)


def _lookup_for_menu(client, account: RAAccount, crc_text: str, list_mark: bool,
                     connected: bool, ssid: str, hardcore: bool,
                     lookup_state: dict, make_tick: Callable[[], None],
                     log: Callable[[str], None]) -> tuple[int, str, bytes | None]:
    """Returns (WQ_RG_* status, line, RALOOK block or None)."""

    def status_result(status: int):
        if not list_mark:
            return WQ_RG_NONE, "", None
        lookup_state["gen"] += 1
        return WQ_RG_NONE, "", _status_block(
            RL_SRC_LOOKUP, status, int(crc_upper, 16), lookup_state["gen"])

    crc_upper = crc_text.upper()
    if not account.enabled:
        return status_result(RL_ST_NONET)
    if account.state == 3:
        account.verify_stored()
    if not account.connected:
        return status_result(RL_ST_NONET)
    md5hex = account.cache["crc_md5"].get(crc_upper)
    if not isinstance(md5hex, str) or not md5hex:
        # GIFILE names the file of this CRC when the firmware's value matches.
        path = None
        try:
            gi = client.read(GIFILE_ADDRESS, GIFILE_SIZE)
            digits = gi[0:8]
            if (digits.decode("ascii", errors="ignore").upper() == crc_upper
                    and gi[8] == 0 and gi[GF_STATE] == GF_READY
                    and gi[GF_MAGIC:GF_MAGIC + 2] == b"CR"):
                raw_path = gi[GF_PATH:GF_PATH + GF_PATH_LEN].split(b"\x00", 1)[0]
                candidate = raw_path.decode("latin1")
                if candidate.startswith("/"):
                    path = candidate
        except Exception:
            path = None
        if path:
            try:
                make_tick()
                rom = client.get_file(path)
                md5hex = rom_md5(rom)
                account.remember_crc_md5(crc_upper, md5hex)
                make_tick()
                log(f"RetroAchievements: ROM lida ({len(rom)} B), hash {md5hex}")
            except Exception as exc:
                log(f"RetroAchievements: não foi possível ler a ROM: {exc}")
                md5hex = None
        if not md5hex:
            # Ask the GameDB only to distinguish an unknown ROM from no network.
            try:
                known = account.gamedb_lookup(crc_upper)
            except RAError:
                return status_result(RL_ST_NONET)
            error_status = RL_ST_NOSET if known is None else RL_ST_ERROR
            return status_result(error_status)
    make_tick()
    game, unlocks, kind = account.game_report(crc_upper, md5hex, hardcore=hardcore)
    make_tick()
    if kind == "ok" and game is not None:
        unlocked_ids = {a.id for a in game.achievements if a.id in unlocks}
        rows = []
        for ach in game.achievements:
            rows.append({
                "title": ach.title, "description": ach.description,
                "state": 1 if ach.id in unlocked_ids else 0,
                "type": ach.type_num, "points": ach.points,
                "percent": 255, "measured_text": "",
            })
        unlocked_count = len(unlocked_ids)
        points = sum(a.points for a in game.achievements if a.id in unlocked_ids)
        line = (f"RA {unlocked_count}/{len(game.achievements)}  "
                f"{points}/{game.total_points}")
        block = None
        if list_mark:
            lookup_state["gen"] += 1
            block = build_ra_block(
                source=RL_SRC_LOOKUP, status=RL_ST_OK, title=game.title, rows=rows,
                unlocked=unlocked_count, unlocked_hardcore=0, points=points,
                points_total=game.total_points, game_id=game.game_id,
                gen=lookup_state["gen"], key=int(crc_upper, 16), req=0, flags=0,
            )
            if game.achievements:
                line = "Start: " + line
            line = line[:24]
        return WQ_RG_OK, line, block
    if kind == "noset":
        status = RL_ST_NOSET
    elif kind == "nonet":
        status = RL_ST_NONET
    else:
        status = RL_ST_ERROR
    block = None
    if list_mark:
        lookup_state["gen"] += 1
        block = _status_block(RL_SRC_LOOKUP, status, int(crc_upper, 16), lookup_state["gen"])
    return WQ_RG_NONE, "", block


def _handle_ra_game(client, account: RAAccount, op: int, seq: int, connected: bool,
                    ssid: str, hardcore: bool, lookup_state: dict,
                    log: Callable[[str], None]) -> None:
    try:
        req = client.read(WIFI_ADDRESS + 2, 9)
        crc = req[:8]
        list_mark = len(req) > 8 and req[8] == WQ_RG_LIST_MARK
        crc_str = crc.decode("ascii")
        if len(crc_str) != 8 or any(ch not in "0123456789abcdefABCDEF" for ch in crc_str):
            raise ValueError("CRC inválido")
    except Exception:
        payload, result, answered = ra_game_answer(
            op, seq, connected, b"00000000", ST_FAIL, 0, WQ_RG_NONE, "", ssid)
        _write_answer(client, payload, ST_FAIL, op, seq)
        log("RA_GAME: pedido inválido")
        return
    # A game running means the sheet's request is stale; answer FAIL at once.
    try:
        check = parse_netblock(client.read(NETBLK_ADDRESS, NETBLK_SIZE))
        if check.mode != "menu":
            payload, result, answered = ra_game_answer(
                op, seq, connected, crc, ST_FAIL, 0, WQ_RG_NONE, "", ssid)
            _write_answer(client, payload, ST_FAIL, op, seq)
            return
    except Exception:
        payload, result, answered = ra_game_answer(
            op, seq, connected, crc, ST_FAIL, 0, WQ_RG_NONE, "", ssid)
        _write_answer(client, payload, ST_FAIL, op, seq)
        return

    tick = 0
    aborted = False

    def make_tick():
        nonlocal tick, aborted
        if aborted:
            raise RuntimeError("pedido obsoleto")
        tick = (tick + 1) & 0xFF
        payload, _, _ = ra_game_answer(
            op, seq, connected, crc, ST_BUSY, tick, WQ_RG_NONE, "", ssid)
        # Keep BUSY while updating the payload/tick.
        client.write(WIFI_ADDRESS + 165, payload)
        client.write(WIFI_ADDRESS + 163, bytes((ST_BUSY, op)))

    payload, _, _ = ra_game_answer(op, seq, connected, crc, ST_BUSY, 0, WQ_RG_NONE, "", ssid)
    _write_answer(client, payload, ST_BUSY, op, seq)
    try:
        rg_status, line, block = _lookup_for_menu(
            client, account, crc_str, list_mark, connected, ssid, hardcore,
            lookup_state, make_tick, log)
        if list_mark and block is not None:
            _write_block(client, RALOOK_ADDRESS, block)
        if not _request_current(client, op, seq, answered_must_match=True):
            aborted = True
            return
        payload, _, _ = ra_game_answer(
            op, seq, connected, crc, ST_OK, tick, rg_status, line, ssid)
        _write_answer(client, payload, ST_OK, op, seq)
        log(f"RA_GAME {crc_str}: {line.strip() or 'sem linha'}")
    except Exception as exc:
        aborted = True
        log(f"RA_GAME: falha ({exc})")
        try:
            if _request_current(client, op, seq, answered_must_match=True):
                payload, _, _ = ra_game_answer(
                    op, seq, connected, crc, ST_FAIL, tick, WQ_RG_NONE, "", ssid)
                _write_answer(client, payload, ST_FAIL, op, seq)
        except Exception:
            pass


def _game_session_key(raw: bytes, path: str, hardcore: bool) -> tuple:
    crc = None
    if raw[6] & NB_GF_CRC:
        crc = int.from_bytes(raw[12:16], "little")
    return (path, crc, hardcore)


def _handle_game(client, net_raw: bytes, block, account: RAAccount,
                 game_state: dict, log: Callable[[str], None],
                 get_config_hardcore: Callable[[], bool]) -> None:
    raw = net_raw
    gflags = raw[6]
    caps = raw[24]
    hardcore = bool(gflags & NB_GF_HARDCORE)
    if account.state == 3:
        account.verify_stored()
    if not account.enabled or not account.connected or gflags & NB_GF_RA_OFF:
        if game_state.get("session") is not None:
            game_state["session"].close()
            game_state["session"] = None
        game_state["key"] = None
        game_state["failed_key"] = None
        return
    path = block.game_path
    key = _game_session_key(raw, path, hardcore)
    session: AchievementSession | None = game_state.get("session")
    if session is not None and game_state.get("key") == key:
        _run_game_frame(client, session, caps, game_state, log)
        return
    if session is not None:
        session.close()
        game_state["session"] = None
    now = time.monotonic()
    if game_state.get("failed_key") == key and now - game_state.get("last_try", 0) < 30:
        return
    game_state["key"] = key
    game_state["last_try"] = now
    crc_int = int.from_bytes(raw[12:16], "little") if gflags & NB_GF_CRC else 0
    crc_text = f"{crc_int:08X}" if crc_int else ""
    req = 0
    try:
        req = client.read(RALIST_ADDRESS + 28, 1)[0]
    except Exception:
        pass
    game_state["req"] = req
    md5hex = None
    sram_size = 0x2000
    if path:
        try:
            rom = client.get_file(path)
            md5hex = rom_md5(rom)
            sram_size = rom_sram_size(rom)
            if crc_text:
                account.remember_crc_md5(crc_text, md5hex)
        except Exception as exc:
            log(f"RetroAchievements: falha ao ler ROM do jogo: {exc}")
    if not md5hex and crc_text:
        cached = account.cache["crc_md5"].get(crc_text)
        if isinstance(cached, str) and cached:
            md5hex = cached
    if not md5hex:
        game_state["failed_key"] = key
        _publish_game_status(client, game_state, RL_ST_ERROR, req, caps)
        log("RetroAchievements: jogo sem hash de ROM")
        return
    try:
        game_id = account.resolve_hash(md5hex)
        if not game_id:
            game_state["failed_key"] = key
            _publish_game_status(client, game_state, RL_ST_NOSET, req, caps)
            log("RetroAchievements: conjunto não encontrado para este jogo")
            return
        game = account.fetch_game(game_id)
        if not game.achievements:
            game_state["failed_key"] = key
            _publish_game_status(client, game_state, RL_ST_NOSET, req, caps)
            return
        try:
            unlocks, hardcore_unlocks = account.start_session(game_id, md5hex, hardcore)
        except RAError:
            unlocks = account.fetch_unlocks(game_id, hardcore)
            hardcore_unlocks = set(unlocks) if hardcore else set()
        if hardcore:
            active_unlocks = set(hardcore_unlocks)
        else:
            active_unlocks = set(unlocks) | set(hardcore_unlocks)
        session = AchievementSession(
            client, account, game, md5hex, active_unlocks, hardcore_unlocks, hardcore,
            sram_size)
        game_state["session"] = session
        game_state["failed_key"] = None
        _rewrite_game_list(client, session, caps, game_state)
        log(f"RetroAchievements: sessão iniciada — {game.title} "
            f"({len(game.achievements)} conquistas, {'hardcore' if hardcore else 'softcore'})")
    except RAError as exc:
        game_state["failed_key"] = key
        status = RL_ST_NONET if exc.kind in ("network", "busy", "denied") else RL_ST_ERROR
        _publish_game_status(client, game_state, status, req, caps)
        log(f"RetroAchievements: falha ao carregar conjunto ({exc})")


def _publish_game_status(client, game_state: dict, status: int, req: int, caps: int) -> None:
    game_state["gen"] = (game_state.get("gen", 0) + 1) & 0xFFFF or 1
    if caps & NB_CAP_RA_LIST:
        block = _status_block(RL_SRC_GAME, status, 0, game_state["gen"], req)
        _write_block(client, RALIST_ADDRESS, block)


def _rewrite_game_list(client, session: AchievementSession, caps: int, game_state: dict) -> None:
    if not (caps & NB_CAP_RA_LIST):
        return
    req = game_state.get("req", 0)
    block = session.block(req)
    game_state["gen"] = session.gen
    _write_block(client, RALIST_ADDRESS, block)


def _run_game_frame(client, session: AchievementSession, caps: int,
                    game_state: dict, log: Callable[[str], None]) -> None:
    try:
        req = client.read(RALIST_ADDRESS + 28, 1)[0]
    except Exception:
        req = game_state.get("req", 0)
    if req != game_state.get("req", 0):
        game_state["req"] = req
        _rewrite_game_list(client, session, caps, game_state)
    before_unlocked = sum(1 for a in session.game.achievements if a.state)
    changed = session.do_frame()
    after_unlocked = sum(1 for a in session.game.achievements if a.state)
    if after_unlocked > before_unlocked:
        if caps & NB_CAP_RA_SFX:
            try:
                current = client.read(RA_SFX_ADDRESS, 1)[0]
                client.write(RA_SFX_ADDRESS, bytes(((current + 1) & 0xFF, 0)))
            except Exception:
                pass
        unlocked_now = [a.title for a in session.game.achievements if a.state]
        log(f"RetroAchievements: conquista desbloqueada! ({after_unlocked}/{len(session.game.achievements)})")
    if changed:
        _rewrite_game_list(client, session, caps, game_state)


def run(url: str, device: str | None, ssid: str, interval: float,
        stop_event: threading.Event | None = None,
        log: Callable[[str], None] | None = None,
        account: RAAccount | None = None,
        hardcore: bool = False,
        bsx: BSXBackend | None = None,
        cloud: CloudBackend | None = None,
        write_to_cartridge: bool = False,
        backup_root: Path | None = None):
    _field(ssid, 33)
    if not 0.25 <= interval <= 10:
        raise ValueError("Intervalo fora da faixa 0,25–10 s")
    if stop_event is None:
        stop_event = threading.Event()
    if log is None:
        log = lambda text: print(text, flush=True)
    if account is None:
        account = RAAccount(enabled=False)
    if bsx is None:
        bsx = BSXBackend(enabled=False)
    if cloud is None:
        cloud = CloudBackend(enabled=False, patches_enabled=False)
    if backup_root is None:
        backup_root = _backup_dir()
    global _ACTIVE_CLOUD
    _ACTIVE_CLOUD = cloud
    client = QUsbClient(url, device)
    connected = False
    last_event_sequence = None
    counter = 0
    last_heartbeat = 0.0
    lookup_state = {"gen": 0}
    game_state: dict = {"session": None, "key": None, "gen": 0, "req": 0}
    lroom_state: dict = {}
    cloud_state: dict = {}
    px_state: dict = {}
    fw_state: dict = {}
    next_cloud_poll = 0.0
    next_cloud_refresh = 0.0
    last_game_event_sequence = None
    log("Ponte USB experimental ativa: rede virtual, atualizações e RetroAchievements "
        "pelo notebook. Ctrl-C para parar.")
    try:
        while not stop_event.is_set():
            net_raw = client.read(NETBLK_ADDRESS, NETBLK_SIZE)
            block = parse_netblock(net_raw)
            if block.host_present and block.host_version != HOST_VERSION:
                raise RuntimeError("Outro host Link está presente; recusando sobrescrever seus dados")
            if block.mode == "game":
                last_event_sequence = None
                if last_game_event_sequence is None or block.sequence < last_game_event_sequence:
                    last_game_event_sequence = block.sequence
                fresh_game = [e for e in block.events
                              if e.sequence > last_game_event_sequence]
                last_game_event_sequence = block.sequence
                for event in fresh_game:
                    if (event.type == "save_written" and cloud.enabled and cloud.paired
                            and block.last_save):
                        try:
                            _sync_one_cloud_file(client, cloud, block.last_save)
                        except Exception:
                            pass
                _handle_game(client, net_raw, block, account, game_state, log,
                             lambda: hardcore)
            elif block.mode != "menu":
                last_event_sequence = None
                if game_state.get("session") is not None:
                    game_state["session"].close()
                    game_state["session"] = None
                game_state["key"] = None
                stop_event.wait(interval)
                continue
            else:
                last_game_event_sequence = None
                if game_state.get("session") is not None:
                    game_state["session"].close()
                    game_state["session"] = None
                game_state["key"] = None
                if last_event_sequence is None or block.sequence < last_event_sequence:
                    # Never answer an old request left in RAM when this process starts.
                    last_event_sequence = block.sequence
                fresh_events = [event for event in block.events if event.sequence > last_event_sequence]
                last_event_sequence = block.sequence
                bsx_events = [event for event in fresh_events if event.type == "bsx_load"]
                if bsx_events:
                    _handle_bsx_load(client, net_raw, bsx, bsx_events[-1].argument,
                                     connected, ssid, log)
                    last_heartbeat = 0.0
                save_events = [event for event in fresh_events if event.type == "save_written"]
                if save_events and cloud.enabled and cloud.paired and block.last_save:
                    try:
                        if _sync_one_cloud_file(client, cloud, block.last_save):
                            cloud.refresh_cloud_list()
                        _publish_cloudidx(client, cloud, cloud_state, force=True)
                    except Exception:
                        pass
                if net_raw[26] & 1:  # NB_ST_LOADING: menu is loading a game
                    stop_event.wait(interval)
                    continue
                wifi_events = [event for event in fresh_events if event.type == "wifi_request"]
                if wifi_events:
                    event = wifi_events[-1]
                    op = event.argument & 0xFF
                    seq = (event.argument >> 8) & 0xFF
                    if op not in (SCAN, STATUS, CONNECT, FORGET, BACKUP, PAIR,
                                  BACKUP_DEL, UNPAIR, FW_STATUS, FW_INSTALL, FW_CHAN,
                                  RA_GAME, BSX_STATUS, BSX_SET, BSX_SCHED,
                                  PATCH_LIST, PATCH_PIC, PATCH_GET,
                                  CLOUD_VERS, CLOUD_GET, CLOUD_VDEL, CLOUD_GDEL,
                                  *RA_ACCOUNT_OPS):
                        pass
                    elif client.read(WIFI_ADDRESS, 2) == bytes((op, seq)) and \
                            client.read(WIFI_ADDRESS + 162, 1) != bytes((seq,)):
                        if op == STATUS:
                            try:
                                lang = client.read(WIFI_ADDRESS + 2, 1)[0]
                                if (lang & 0xF0) == 0xA0:
                                    bsx.set_language(lang & 0x0F)
                            except Exception:
                                pass
                        if op == CONNECT:
                            requested = client.read(WIFI_ADDRESS + 2, 33).split(b"\x00", 1)[0]
                            connected = requested == ssid.encode("ascii")
                        elif op == FORGET:
                            connected = False
                        if op == FW_STATUS:
                            _handle_fw_status(client, cloud, op, seq, connected, ssid,
                                              block, log, fw_state)
                        elif op == FW_INSTALL:
                            _handle_fw_install(client, cloud, op, seq, connected, ssid,
                                               block, log, fw_state, write_to_cartridge,
                                               backup_root)
                        elif op == FW_CHAN:
                            try:
                                chan = client.read(WIFI_ADDRESS + 2, 1)[0]
                            except Exception:
                                chan = 0
                            payload = _fw_payload(connected, ssid, cst=WQ_FWS_ERROR,
                                                  err=WQ_FWE_OTHER if chan not in (1, 2) else WQ_FWE_OTHER,
                                                  cinst=normalize_cart_version(block.firmware),
                                                  flags=WQ_FWF_SHORTVER)
                            if _request_current(client, op, seq):
                                _write_answer(client, payload, ST_FAIL, op, seq, cloud=cloud)
                        elif op in (PAIR, UNPAIR, BACKUP, BACKUP_DEL):
                            _handle_cloud_account(client, cloud, op, seq, connected, ssid,
                                                  log, cloud_state, write_to_cartridge)
                            last_heartbeat = 0.0
                        elif op == PATCH_LIST:
                            _handle_patch_list(client, cloud, op, seq, connected, ssid,
                                               log, px_state)
                        elif op == PATCH_PIC:
                            _handle_patch_pic(client, cloud, op, seq, connected, ssid, log)
                        elif op == PATCH_GET:
                            _handle_patch_get(client, cloud, op, seq, connected, ssid, log,
                                              write_to_cartridge, backup_root)
                        elif op == CLOUD_VERS:
                            _handle_cloud_vers(client, cloud, op, seq, connected, ssid,
                                               log, cloud_state)
                        elif op == CLOUD_GET:
                            _handle_cloud_get(client, cloud, op, seq, connected, ssid,
                                              log, cloud_state, write_to_cartridge,
                                              backup_root)
                        elif op in (CLOUD_VDEL, CLOUD_GDEL):
                            _handle_cloud_delete_op(client, cloud, op, seq, connected, ssid,
                                                    log, cloud_state)
                        elif op in RA_ACCOUNT_OPS:
                            _handle_ra_account(client, account, op, seq, connected, ssid,
                                               hardcore, log)
                        elif op == RA_GAME:
                            _handle_ra_game(client, account, op, seq, connected, ssid,
                                            hardcore, lookup_state, log)
                        elif op == BSX_STATUS:
                            _handle_bsx_status(client, bsx, op, seq, connected, ssid, log)
                            last_heartbeat = 0.0
                        elif op == BSX_SET:
                            _handle_bsx_set(client, bsx, op, seq, connected, ssid, log)
                            last_heartbeat = 0.0
                        elif op == BSX_SCHED:
                            _handle_bsx_sched(client, bsx, op, seq, connected, ssid, log)
                        else:
                            payload, result, answered = wifi_answer(op, seq, connected, ssid)
                            check = client.read(NETBLK_ADDRESS, NETBLK_SIZE)
                            if parse_netblock(check).mode != "menu" or check[26] & 1:
                                continue
                            if client.read(WIFI_ADDRESS, 2) != bytes((op, seq)):
                                continue
                            _write_answer(client, payload, result[0], op, seq)
                            log(f"Menu: operação {op}; rede virtual "
                                f"{'selecionada' if connected else 'não conectada'}")
            if block.mode == "menu":
                now_mono = time.monotonic()
                if cloud.state == WQ_CLOUD_PAIRING and now_mono >= next_cloud_poll:
                    next_cloud_poll = now_mono + 2.0
                    was = cloud.state
                    state_now = cloud.poll_pair()
                    if was != state_now:
                        last_heartbeat = 0.0
                        if state_now == WQ_CLOUD_PAIRED:
                            _publish_cloudidx(client, cloud, cloud_state, force=True)
                if cloud.enabled and cloud.paired and now_mono >= next_cloud_refresh:
                    next_cloud_refresh = now_mono + 30.0
                    try:
                        if not cloud.cloud_list_loaded:
                            cloud.refresh_cloud_list()
                            _publish_cloudidx(client, cloud, cloud_state, force=True)
                    except CloudError:
                        pass
            if time.monotonic() - last_heartbeat >= 2:
                check = client.read(NETBLK_ADDRESS, NETBLK_SIZE)
                check_block = parse_netblock(check)
                if check_block.mode in ("menu", "game") and not check[26] & 1:
                    counter += 1
                    _publish_lroom(client, cloud, lroom_state)
                    client.write(HOST_ADDRESS, host_area(
                        counter, connected, account.connected, hardcore,
                        bsx=bsx.online, paired=cloud.paired, user=cloud.user))
                    last_heartbeat = time.monotonic()
            stop_event.wait(min(interval, 0.2) if block.mode == "game" else interval)
    finally:
        if game_state.get("session") is not None:
            game_state["session"].close()
            game_state["session"] = None
        try:
            check = client.read(NETBLK_ADDRESS, NETBLK_SIZE)
            block = parse_netblock(check)
            if block.mode in ("menu", "game") and not check[26] & 1 and block.host_version == HOST_VERSION:
                client.write(HOST_ADDRESS, bytes(64))
        except Exception:
            pass  # the firmware will expire the host state if disconnected
        finally:
            client.close()


def main():
    parser = argparse.ArgumentParser(description="Ponte USB experimental para o sd2snes+")
    parser.add_argument("--enable-experimental-ui", action="store_true", help="Permite gravar respostas voláteis no cartucho")
    parser.add_argument("--device", help="Dispositivo da API usb2snes (se houver mais de um)")
    parser.add_argument("--ssid", default=None, help="Nome ASCII da rede virtual (padrão: network_name do config)")
    parser.add_argument("--interval", type=float, default=0.5)
    parser.add_argument("--hardcore", action="store_true", help="Sessões RetroAchievements em hardcore")
    args = parser.parse_args()
    if not args.enable_experimental_ui:
        parser.error("Apenas teste de interface: use --enable-experimental-ui após ler o README")
    if args.interval < 0.25:
        parser.error("O intervalo mínimo é 0,25 s")
    config = _load_config()
    from ubuntu_setup import network_name, validate

    validate(config)
    ssid = args.ssid if args.ssid is not None else network_name(config)
    features = config.get("online_features", {})
    account = RAAccount(bool(features.get("retroachievements", False)))
    bsx = BSXBackend(bool(features.get("satellaview", False)))
    cloud = CloudBackend(bool(features.get("cloud_saves", False)),
                         bool(features.get("downloads", False)))
    try:
        run(config["qusb2snes_url"], args.device, ssid, args.interval,
            account=account, hardcore=args.hardcore, bsx=bsx, cloud=cloud,
            write_to_cartridge=bool(config.get("write_to_cartridge", False)))
    except KeyboardInterrupt:
        print("Ponte experimental encerrada.")
    except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
