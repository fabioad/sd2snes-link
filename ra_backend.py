"""RetroAchievements backend for the Ubuntu sd2snes+ Link replacement.

HTTP/account work is done with urllib; achievement logic is evaluated by the
compiled rcheevos runtime in build/librcheevos.so.  Only the local QUsb2Snes API
is used for cartridge memory.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from paths import state_dir as _state_dir, rcheevos_library
ROOT = Path(__file__).resolve().parent
RA_URL = "https://retroachievements.org/dorequest.php"
USER_AGENT = "sd2snes-ubuntu/0.1 rcheevos/12.5.0"
GAMEDB_URL = "https://sd2snes.ludufre.com/api/games/lookup/by-crc/"

# WQ_A_RA_STATE
RA_NOACCT, RA_CONNECTED, RA_REFUSED, RA_TRYING, RA_MODOFF = 0, 1, 2, 3, 4
# RL_*
RL_VERSION = 1
RL_SRC_GAME, RL_SRC_LOOKUP = 1, 2
RL_ST_OK, RL_ST_NOSET, RL_ST_NONET, RL_ST_ERROR = 1, 3, 5, 7
RL_F_HARDCORE, RL_F_PARTIAL = 0x01, 0x02
RL_HDR = 80
RL_TITLE_OFF = 32
RL_TITLE_LEN = 48
RL_ROW = 8

RA_TYPE_NUM = {
    "standard": 0,
    "missable": 1,
    "progression": 2,
    "win_condition": 3,
    "win": 3,
}


class RAError(Exception):
    def __init__(self, kind: str, message: str = ""):
        super().__init__(message or kind)
        self.kind = kind  # denied, network, busy, server


def _menu_text(value: Any, limit: int | None = None) -> bytes:
    text = str(value or "").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    out = bytearray()
    for ch in text:
        code = ord(ch)
        if 0x20 <= code < 0x7F:
            out.append(code)
        elif code == 0x00A0:
            out.append(0x20)
        else:
            # The menu font is ASCII for the subset we use; avoid drawing garbage.
            out.append(0x3F)  # '?'
    if limit is not None:
        out = out[:limit]
    return bytes(out)


def _field(value: str, length: int) -> bytes:
    raw = _menu_text(value, length - 1)
    return raw.ljust(length, b"\x00")


def _write_private(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


@dataclass
class Achievement:
    id: int
    title: str
    description: str
    points: int
    flags: int
    memaddr: str
    type_name: str
    type_num: int
    state: int = 0  # 0 locked, 1 softcore unlock, 2 hardcore unlock


@dataclass
class GameData:
    game_id: int
    title: str
    achievements: list[Achievement]
    total_points: int
    console_id: int = 3


def parse_patch_data(data: dict) -> GameData:
    patch = data.get("PatchData")
    if not isinstance(patch, dict):
        raise RAError("server", "PatchData ausente")
    game_id = int(patch.get("ID") or 0)
    title = str(patch.get("Title") or "")
    achievements: list[Achievement] = []
    for item in patch.get("Achievements") or []:
        if not isinstance(item, dict):
            continue
        try:
            ach_id = int(item.get("ID") or 0)
            flags = int(item.get("Flags") or 0)
            points = int(item.get("Points") or 0)
        except (TypeError, ValueError):
            continue
        if not ach_id:
            continue
        # Matches RA2Snes/rcheevos: 3 is a promoted/core achievement.
        if flags != 3:
            continue
        type_name = str(item.get("Type") or "standard")
        title_text = str(item.get("Title") or "")
        if title_text.startswith("[m]"):
            title_text = title_text[3:].lstrip()
        elif title_text.endswith("[m]"):
            title_text = title_text[:-3].rstrip()
        achievements.append(Achievement(
            id=ach_id,
            title=title_text,
            description=str(item.get("Description") or ""),
            points=points,
            flags=flags,
            memaddr=str(item.get("MemAddr") or ""),
            type_name=type_name,
            type_num=RA_TYPE_NUM.get(type_name, 0),
        ))
    total_points = sum(a.points for a in achievements)
    return GameData(game_id, title, achievements, total_points, int(patch.get("ConsoleID") or 3))


def build_ra_block(*, source: int, status: int, title: str, rows: list[dict],
                   unlocked: int, unlocked_hardcore: int, points: int,
                   points_total: int, game_id: int, gen: int, key: int = 0,
                   req: int = 0, flags: int = 0, max_size: int = 0x10000) -> bytes:
    """Build a RALIST/RALOOK block.  Caller writes magic 0 first and writes the
    result without its first two bytes, then writes b'RL' last."""
    usable = min(max_size, 0xFFFF)
    candidates: list[tuple[dict, bytes, bytes, bytes]] = []
    size = RL_HDR
    partial = False
    for row in rows:
        if len(candidates) >= 0x7FF:
            partial = True
            break
        title_b = _menu_text(row.get("title", ""), 255) + b"\x00"
        desc_b = _menu_text(row.get("description", ""), 255) + b"\x00"
        meas_b = _menu_text(row.get("measured_text", ""), 255)
        if meas_b:
            meas_b += b"\x00"
        else:
            meas_b = b""
        need = RL_ROW + len(title_b) + len(desc_b) + len(meas_b)
        if size + need > usable:
            partial = True
            break
        size += need
        candidates.append((row, title_b, desc_b, meas_b))
    n = len(candidates)
    if partial:
        flags |= RL_F_PARTIAL
    block = bytearray(size)
    block[2] = RL_VERSION
    block[3] = source & 0xFF
    block[4] = status & 0xFF
    block[5] = flags & 0xFF
    block[6:8] = (n & 0xFFFF).to_bytes(2, "little")
    block[8:10] = (min(unlocked, 0xFFFF)).to_bytes(2, "little")
    block[10:12] = (min(unlocked_hardcore, 0xFFFF)).to_bytes(2, "little")
    block[12:14] = (min(points, 0xFFFF)).to_bytes(2, "little")
    block[14:16] = (min(points_total, 0xFFFF)).to_bytes(2, "little")
    block[16:20] = (game_id & 0xFFFFFFFF).to_bytes(4, "little")
    block[20:22] = (gen & 0xFFFF).to_bytes(2, "little")
    block[22:24] = (size & 0xFFFF).to_bytes(2, "little")
    block[24:28] = (key & 0xFFFFFFFF).to_bytes(4, "little")
    block[28] = req & 0xFF
    block[RL_TITLE_OFF:RL_TITLE_OFF + RL_TITLE_LEN] = _field(title, RL_TITLE_LEN)
    text_pos = RL_HDR + n * RL_ROW
    for i, (row, title_b, desc_b, meas_b) in enumerate(candidates):
        base = RL_HDR + i * RL_ROW
        block[base:base + 2] = text_pos.to_bytes(2, "little")
        state = int(row.get("state", 0)) & 0x0F
        typ = int(row.get("type", 0)) & 0x0F
        block[base + 2] = state | (typ << 4)
        block[base + 3] = max(0, min(int(row.get("points", 0)), 255))
        pct = row.get("percent", 255)
        block[base + 4] = 255 if pct is None else max(0, min(int(pct), 255))
        block[base + 5] = len(title_b) - 1
        block[base + 6] = len(desc_b) - 1
        block[base + 7] = max(0, len(meas_b) - 1) if meas_b else 0
        for raw in (title_b, desc_b, meas_b):
            if raw:
                block[text_pos:text_pos + len(raw)] = raw
                text_pos += len(raw)
    block[0:2] = b"RL"
    return bytes(block)


class RAAccount:
    def __init__(self, enabled: bool, state_dir: Path | None = None):
        self.enabled = enabled
        self.state_dir = Path(state_dir) if state_dir is not None else _state_dir()
        self.account_path = self.state_dir / "ra_account.json"
        self.cache_path = self.state_dir / "ra_cache.json"
        data = _read_json(self.account_path)
        self.username = str(data.get("username") or "")
        self.display_name = str(data.get("display_name") or self.username)
        self.token = str(data.get("token") or "")
        self._verified = False
        self._refused = False
        self._next_verify = 0.0
        self.cache = _read_json(self.cache_path)
        if not isinstance(self.cache.get("crc_md5"), dict):
            self.cache["crc_md5"] = {}
        if not isinstance(self.cache.get("md5_game"), dict):
            self.cache["md5_game"] = {}
        if not isinstance(self.cache.get("patches"), dict):
            self.cache["patches"] = {}

    @property
    def state(self) -> int:
        if not self.enabled:
            return RA_MODOFF
        if self._verified and self.username and self.token:
            return RA_CONNECTED
        if self._refused:
            return RA_REFUSED
        if self.username and self.token:
            return RA_TRYING
        return RA_NOACCT

    @property
    def connected(self) -> bool:
        return self.state == RA_CONNECTED

    def _save_account(self) -> None:
        _write_private(self.account_path, {
            "username": self.username,
            "display_name": self.display_name,
            "token": self.token,
        })

    def _save_cache(self) -> None:
        try:
            _write_private(self.cache_path, self.cache)
        except OSError:
            pass

    def clear_account(self) -> None:
        self.username = ""
        self.display_name = ""
        self.token = ""
        self._verified = False
        self._refused = False
        try:
            self.account_path.unlink()
        except OSError:
            pass

    def _post(self, params: dict, timeout: float = 12.0) -> dict:
        body = urlencode(params).encode("utf-8")
        req = Request(RA_URL, data=body, method="POST", headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        })
        try:
            with urlopen(req, timeout=timeout) as response:
                raw = response.read(4 * 1024 * 1024)
        except HTTPError as exc:
            raw = b""
            try:
                raw = exc.read(256 * 1024)
            except OSError:
                pass
            try:
                exc.close()
            except Exception:
                pass
            try:
                payload = json.loads(raw.decode("utf-8", errors="replace"))
            except ValueError:
                payload = {}
            code = str(payload.get("Code") or payload.get("code") or "") if isinstance(payload, dict) else ""
            if exc.code in (401, 403) or code in ("invalid_credentials", "invalid_api_token", "expired_api_token"):
                raise RAError("denied", str(payload.get("Error") or exc)) from exc
            if exc.code == 429 or exc.code >= 500:
                raise RAError("busy", f"HTTP {exc.code}") from exc
            raise RAError("server", f"HTTP {exc.code}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise RAError("network", str(exc)) from exc
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError as exc:
            raise RAError("server", "resposta não-JSON") from exc
        if not isinstance(payload, dict):
            raise RAError("server", "resposta inesperada")
        if payload.get("Success") is False or payload.get("Error"):
            code = str(payload.get("Code") or "")
            if code in ("invalid_credentials", "invalid_api_token", "expired_api_token"):
                raise RAError("denied", str(payload.get("Error") or code))
            if payload.get("Status") in (429, 500, 502, 503, 504):
                raise RAError("busy", str(payload.get("Error") or code))
            raise RAError("server", str(payload.get("Error") or code or "erro"))
        return payload

    def login(self, username: str, password: str | None = None, token: str | None = None) -> None:
        if not self.enabled:
            raise RAError("off", "módulo desligado")
        username = username.strip()
        if not username:
            raise RAError("denied", "usuário vazio")
        params = {"r": "login2", "u": username}
        if password:
            params["p"] = password
        elif token:
            params["t"] = token
        else:
            raise RAError("denied", "credenciais vazias")
        payload = self._post(params, timeout=30.0 if password else 15.0)
        user = str(payload.get("User") or username)
        tok = str(payload.get("Token") or "")
        if not user or not tok:
            raise RAError("denied", "sem token")
        self.username = user
        self.display_name = str(payload.get("DisplayName") or user)
        self.token = tok
        self._verified = True
        self._refused = False
        self._save_account()

    def verify_stored(self, force: bool = False) -> None:
        if not self.enabled or self._verified or not (self.username and self.token):
            return
        now = time.monotonic()
        if not force and now < self._next_verify:
            return
        try:
            payload = self._post({"r": "login2", "u": self.username, "t": self.token}, timeout=6.0)
            user = str(payload.get("User") or self.username)
            tok = str(payload.get("Token") or self.token)
            self.username = user
            self.display_name = str(payload.get("DisplayName") or user)
            self.token = tok
            self._verified = True
            self._refused = False
            self._save_account()
        except RAError as exc:
            if exc.kind == "denied":
                self._refused = True
                self._verified = False
            else:
                self._next_verify = now + 15.0

    def logout(self) -> None:
        self.clear_account()

    def _auth_params(self, r: str, **extra: Any) -> dict:
        if not (self.username and self.token):
            raise RAError("denied", "sem conta")
        params = {"r": r, "u": self.username, "t": self.token}
        for key, value in extra.items():
            if value is not None:
                params[key] = str(value)
        return params

    def resolve_hash(self, md5hex: str) -> int:
        md5hex = md5hex.lower()
        cached = self.cache["md5_game"].get(md5hex)
        if isinstance(cached, int):
            return cached
        payload = self._post({"r": "gameid", "m": md5hex}, timeout=12.0)
        game_id = int(payload.get("GameID") or 0)
        if game_id:
            self.cache["md5_game"][md5hex] = game_id
            self._save_cache()
        return game_id

    def fetch_game(self, game_id: int, use_cache: bool = True) -> GameData:
        if use_cache:
            cached = self.cache["patches"].get(str(game_id))
            if isinstance(cached, dict):
                try:
                    return parse_patch_data(cached)
                except RAError:
                    pass
        payload = self._post(self._auth_params("patch", g=game_id), timeout=15.0)
        try:
            game = parse_patch_data(payload)
        except RAError:
            raise
        self.cache["patches"][str(game_id)] = payload
        self._save_cache()
        return game

    def fetch_unlocks(self, game_id: int, hardcore: bool) -> set[int]:
        payload = self._post(self._auth_params("unlocks", g=game_id, h=1 if hardcore else 0), timeout=12.0)
        ids = payload.get("UserUnlocks") or []
        result = set()
        for item in ids:
            try:
                result.add(int(item))
            except (TypeError, ValueError):
                continue
        return result

    def start_session(self, game_id: int, md5hex: str, hardcore: bool) -> tuple[set[int], set[int]]:
        payload = self._post(self._auth_params(
            "startsession", g=game_id, h=1 if hardcore else 0, m=md5hex.lower(), l="12.5.0"
        ), timeout=15.0)
        unlocks: set[int] = set()
        hardcore_unlocks: set[int] = set()
        for item in payload.get("Unlocks") or []:
            if isinstance(item, dict):
                try:
                    unlocks.add(int(item.get("ID") or 0))
                except (TypeError, ValueError):
                    pass
        for item in payload.get("HardcoreUnlocks") or []:
            if isinstance(item, dict):
                try:
                    hardcore_unlocks.add(int(item.get("ID") or 0))
                except (TypeError, ValueError):
                    pass
        unlocks.discard(0)
        hardcore_unlocks.discard(0)
        return unlocks, hardcore_unlocks

    def award(self, game_id: int, achievement_id: int, hardcore: bool,
              md5hex: str, seconds_since: int = 0) -> dict:
        h = 1 if hardcore else 0
        sig = f"{achievement_id}{self.username}{h}"
        if seconds_since:
            sig += f"{achievement_id}{seconds_since}"
        params = self._auth_params(
            "awardachievement", a=achievement_id, h=h, m=md5hex.lower(),
            o=seconds_since if seconds_since else None, v=hashlib.md5(sig.encode("utf-8")).hexdigest()
        )
        return self._post(params, timeout=15.0)

    def gamedb_lookup(self, crc_text: str) -> dict | None:
        """Return the GameDB game, None for a 404 unknown ROM, raise on network."""
        url = GAMEDB_URL + crc_text.upper()
        req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with urlopen(req, timeout=10.0) as response:
                raw = response.read(2 * 1024 * 1024)
        except HTTPError as exc:
            if exc.code == 404:
                return None
            raise RAError("network", f"GameDB HTTP {exc.code}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise RAError("network", str(exc)) from exc
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    def game_by_crc(self, crc_text: str) -> tuple[GameData | None, str | None, str]:
        """Resolve CRC -> (game, md5, status_kind).

        md5 is returned so the caller can hash GIFILE when the cache misses.
        status_kind: ok, noset, nonet.
        """
        crc = crc_text.upper()
        md5hex = self.cache["crc_md5"].get(crc)
        if isinstance(md5hex, str) and md5hex:
            try:
                game_id = self.resolve_hash(md5hex)
                if not game_id:
                    return None, md5hex, "noset"
                return self.fetch_game(game_id), md5hex, "ok"
            except RAError as exc:
                return None, md5hex, "nonet" if exc.kind in ("network", "busy") else "noset"
        # Ask the GameDB whether it knows this CRC.  Its answer also gives a
        # useful title for diagnostics; the RA set still needs the ROM hash.
        try:
            game = self.gamedb_lookup(crc)
        except RAError:
            return None, None, "nonet"
        if game is None:
            return None, None, "noset"
        return None, None, "nohash"

    def remember_crc_md5(self, crc_text: str, md5hex: str) -> None:
        self.cache["crc_md5"][crc_text.upper()] = md5hex.lower()
        self._save_cache()

    def game_report(self, crc_text: str, md5hex: str, hardcore: bool = False) -> tuple[GameData | None, set[int], str]:
        try:
            game_id = self.resolve_hash(md5hex)
            if not game_id:
                return None, set(), "noset"
            game = self.fetch_game(game_id)
            if not game.achievements:
                return game, set(), "noset"
            unlocks = self.fetch_unlocks(game_id, hardcore) if self.connected else set()
            return game, unlocks, "ok"
        except RAError as exc:
            if exc.kind in ("network", "busy"):
                return None, set(), "nonet"
            if exc.kind == "denied":
                return None, set(), "nonet"
            return None, set(), "error"


class RCRuntimeEvent(ctypes.Structure):
    _fields_ = [("id", ctypes.c_uint32), ("value", ctypes.c_int32), ("type", ctypes.c_uint8)]


READ_CB = ctypes.CFUNCTYPE(ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint8),
                           ctypes.c_uint32, ctypes.c_void_p)
EVENT_CB = ctypes.CFUNCTYPE(None, ctypes.POINTER(RCRuntimeEvent))

# rc_runtime_do_frame has no userdata for its event handler; evaluation is
# synchronous on our single worker thread.
_EVENT_TARGET: "AchievementSession | None" = None


@EVENT_CB
def _runtime_event(event_ptr):
    target = _EVENT_TARGET
    if target is None or not event_ptr:
        return
    event = event_ptr.contents
    if event.type == 3:  # RC_RUNTIME_EVENT_ACHIEVEMENT_TRIGGERED
        target._triggered.add(int(event.id))
    elif event.type == 12:  # RC_RUNTIME_EVENT_ACHIEVEMENT_PROGRESS_UPDATED
        target._progress_changed = True


class AchievementSession:
    def __init__(self, client, account: RAAccount, game: GameData, md5hex: str,
                 unlocks: set[int], hardcore_unlocks: set[int], hardcore: bool,
                 sram_size: int = 0x2000):
        self.client = client
        self.sram_size = sram_size if sram_size and (sram_size & (sram_size - 1)) == 0 else 0x2000
        self.account = account
        self.game = game
        self.md5hex = md5hex
        self.unlocks = set(unlocks)
        self.hardcore_unlocks = set(hardcore_unlocks)
        self.hardcore = hardcore
        self._triggered: set[int] = set()
        self._progress_changed = False
        self.gen = 0
        self.last_req: int | None = None
        self._cache: dict[int, bytes] = {}
        lib_path = rcheevos_library()
        if not lib_path.exists():
            raise RuntimeError(f"biblioteca rcheevos ausente: {lib_path}")
        self._lib = ctypes.CDLL(str(lib_path))
        self._setup_lib()
        self.runtime = self._lib.rc_runtime_alloc()
        if not self.runtime:
            raise RuntimeError("rc_runtime_alloc falhou")
        self._activate()

    def _setup_lib(self):
        lib = self._lib
        lib.rc_runtime_alloc.restype = ctypes.c_void_p
        lib.rc_runtime_destroy.argtypes = [ctypes.c_void_p]
        lib.rc_runtime_init.argtypes = [ctypes.c_void_p]
        lib.rc_runtime_init.restype = None
        lib.rc_runtime_activate_achievement.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int]
        lib.rc_runtime_activate_achievement.restype = ctypes.c_int
        lib.rc_runtime_deactivate_achievement.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.rc_runtime_deactivate_achievement.restype = None
        lib.rc_runtime_do_frame.argtypes = [ctypes.c_void_p, EVENT_CB, READ_CB, ctypes.c_void_p, ctypes.c_void_p]
        lib.rc_runtime_do_frame.restype = None
        lib.rc_runtime_reset.argtypes = [ctypes.c_void_p]
        lib.rc_runtime_reset.restype = None
        lib.rc_runtime_get_achievement_measured.argtypes = [ctypes.c_void_p, ctypes.c_uint32,
                                                            ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
        lib.rc_runtime_get_achievement_measured.restype = ctypes.c_int
        lib.rc_runtime_format_achievement_measured.argtypes = [ctypes.c_void_p, ctypes.c_uint32,
                                                               ctypes.c_char_p, ctypes.c_size_t]
        lib.rc_runtime_format_achievement_measured.restype = ctypes.c_int
        self._read_cb = READ_CB(self._read_memory)

    def _activate(self):
        for ach in self.game.achievements:
            if ach.id in self.unlocks:
                ach.state = 2 if ach.id in self.hardcore_unlocks else 1
                continue
            if ach.memaddr:
                try:
                    result = self._lib.rc_runtime_activate_achievement(
                        self.runtime, ach.id, ach.memaddr.encode("utf-8"), None, 0)
                    if result != 0:
                        ach.memaddr = ""
                except Exception:
                    ach.memaddr = ""
            else:
                ach.memaddr = ""

    def _map_address(self, address: int) -> int | None:
        if 0 <= address <= 0x01FFFF:
            return 0xF50000 + address
        if 0x020000 <= address <= 0x09FFFF:
            # RA2Snes maps SRAM modulo the cartridge's save-RAM size.
            return 0xE00000 + (address % self.sram_size)
        if 0x0A0000 <= address <= 0x0A07FF:
            return 0xF50000 + 0x3000 + (address - 0x0A0000)
        return None

    def _read_memory(self, address: int, buffer, num_bytes: int, _ud) -> int:
        if not buffer or num_bytes == 0 or num_bytes > 4096:
            return 0
        try:
            out = bytearray()
            remaining = int(num_bytes)
            cur = int(address)
            while remaining > 0:
                qaddr = self._map_address(cur)
                if qaddr is None:
                    return 0
                block_start = qaddr & ~0xFF
                block = self._cache.get(block_start)
                if block is None:
                    block = self.client.read(block_start, 256)
                    self._cache[block_start] = block
                offset = qaddr - block_start
                chunk = min(remaining, 256 - offset)
                out.extend(block[offset:offset + chunk])
                cur += chunk
                remaining -= chunk
            ctypes.memmove(buffer, bytes(out), len(out))
            return len(out)
        except Exception:
            return 0

    def do_frame(self) -> bool:
        global _EVENT_TARGET
        self._cache = {}
        self._triggered = set()
        self._progress_changed = False
        _EVENT_TARGET = self
        try:
            self._lib.rc_runtime_do_frame(self.runtime, _runtime_event, self._read_cb, None, None)
        finally:
            _EVENT_TARGET = None
        changed = False
        for ach_id in self._triggered:
            ach = self._achievement(ach_id)
            if ach is None or ach.state:
                continue
            ach.state = 2 if self.hardcore else 1
            self.unlocks.add(ach_id)
            if self.hardcore:
                self.hardcore_unlocks.add(ach_id)
            changed = True
            try:
                now = time.time()
                self.account.award(self.game.game_id, ach_id, self.hardcore, self.md5hex, 0)
            except RAError:
                pass
        if changed or self._progress_changed:
            return True
        return False

    def _achievement(self, ach_id: int) -> Achievement | None:
        for ach in self.game.achievements:
            if ach.id == ach_id:
                return ach
        return None

    def measured(self, ach_id: int) -> tuple[int | None, str]:
        if ach_id not in {a.id for a in self.game.achievements}:
            return None, ""
        try:
            value = ctypes.c_uint(0)
            target = ctypes.c_uint(0)
            ok = self._lib.rc_runtime_get_achievement_measured(self.runtime, ach_id, ctypes.byref(value), ctypes.byref(target))
            if not ok or target.value == 0:
                return None, ""
            buf = ctypes.create_string_buffer(32)
            self._lib.rc_runtime_format_achievement_measured(self.runtime, ach_id, buf, len(buf))
            text = buf.value.decode("ascii", errors="replace")
            pct = min(100, max(0, int(value.value * 100 / target.value)))
            if text.endswith("%"):
                try:
                    pct = max(0, min(100, int(text[:-1])))
                except ValueError:
                    pass
            return pct, text
        except Exception:
            return None, ""

    def counts(self) -> tuple[int, int, int, int]:
        unlocked = sum(1 for a in self.game.achievements if a.state)
        unlocked_hc = sum(1 for a in self.game.achievements if a.state == 2)
        points = sum(a.points for a in self.game.achievements if a.state)
        return unlocked, unlocked_hc, points, self.game.total_points

    def rows(self) -> list[dict]:
        rows = []
        for ach in self.game.achievements:
            pct, text = self.measured(ach.id) if not ach.state else (None, "")
            rows.append({
                "title": ach.title,
                "description": ach.description,
                "state": ach.state,
                "type": ach.type_num,
                "points": ach.points,
                "percent": pct if pct is not None else 255,
                "measured_text": text,
            })
        return rows

    def block(self, req: int) -> bytes:
        unlocked, unlocked_hc, points, total = self.counts()
        self.gen = (self.gen + 1) & 0xFFFF
        if self.gen == 0:
            self.gen = 1
        flags = RL_F_HARDCORE if self.hardcore else 0
        return build_ra_block(
            source=RL_SRC_GAME, status=RL_ST_OK, title=self.game.title,
            rows=self.rows(), unlocked=unlocked, unlocked_hardcore=unlocked_hc,
            points=points, points_total=total, game_id=self.game.game_id,
            gen=self.gen, key=0, req=req, flags=flags,
        )

    @staticmethod
    def write_block(client, base_address: int, block: bytes) -> None:
        client.write(base_address, b"\x00\x00")
        client.write(base_address + 2, block[2:])
        client.write(base_address, block[:2])

    def close(self):
        try:
            if getattr(self, "runtime", None):
                self._lib.rc_runtime_destroy(self.runtime)
                self.runtime = None
        except Exception:
            pass
