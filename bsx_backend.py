"""Satellaview / BS-X host backend backed by the public GameDB API.

Implements transmissions/selection state, download-speed setting, schedule
cache and the BS-X page window hook used by the cartridge's NB_EV_BSX_LOAD.
No SD-card writes are performed here.
"""

from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass, field as dataclass_field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from paths import state_dir as _state_dir
ROOT = Path(__file__).resolve().parent
USER_AGENT = "sd2snes-ubuntu/0.1"
GAMEDB_BASE = "https://sd2snes.ludufre.com"
BSX_TRANSMISSIONS_URL = GAMEDB_BASE + "/api/bsx/transmissions"

# WQ_A_BSX_*
WQ_BSXF_ON = 0x01
WQ_BSXF_KEEP = 0x02
WQ_BSXF_ONLINE = 0x04
WQ_BSXF_PENDING = 0x08
WQ_BSXF_KBUSY = 0x10
WQ_BSXF_KFAIL = 0x20
WQ_BSXF_SPEED = 0x40
WQ_BSXF_ORIGINAL = 0x80
WQ_BSXT_ONAIR = 0x01
WQ_BSXT_DEFAULT = 0x02
WQ_BSX_CARD = 0xFD
WQ_BSX_NOLIST = 0xFF
WQ_BSX_MSG_NONE = 0
WQ_BSX_MSG_NOTX = 1
WQ_BSX_MSG_NOAIR = 2
WQ_BSX_MSG_CARD = 3
WQ_BSX_MSG_THIS = 4
WQ_BSX_MSG_OFF = 5
WQ_BSX_SET_SRC = 0x01
WQ_BSX_SET_KEEP = 0x02
WQ_BSX_SET_SPEED = 0x80
WQ_BSX_TXT_MARK = 0x4B
WQ_A_BSX_TXT = 60
WQ_A_BSX_FAST = 61
WQ_A_BSX_ORIG = 74
WQ_A_BSX_VAL_LEN = 13
WQ_A_BSX_LIST = 88
WQ_A_BSX_NMAX = 8
WQ_A_BSX_ENT = 21
WQ_A_BSX_NAME_LEN = 21
# WQ_A_SC_*
WQ_SC_OK = 0
WQ_SC_CARD = 1
WQ_SC_NONE = 2
WQ_SC_NONET = 3
WQ_SC_NOTX = 4
WQ_SC_PER = 4
WQ_SC_MAX = 32
WQ_SC_ENT = 42
WQ_SCF_ONAIR = 0x01
WQ_SCF_ALLDAY = 0x02
WQ_A_SC_STATE = 53
WQ_A_SC_N = 54
WQ_A_SC_PAGE = 55
WQ_A_SC_DAY = 56
WQ_A_SC_DAY_LEN = 11
WQ_A_SC_NAME = 67
WQ_A_SC_NAME_LEN = 21
WQ_A_SC_LIST = 88
WQ_SC_E_PNAME = 5
WQ_SC_E_BNAME = 26
WQ_SC_PNAME_LEN = 21
WQ_SC_BNAME_LEN = 16
# LINKTXT
LINKTXT_ADDRESS = 0xFF4580
LINKTXT_SIZE = 192
LT_BSXSPD_ROW = 0
LT_BSXSPD_ROW_LEN = 48
LT_BSXSPD_DESC = 48
LT_BSXSPD_DESC_LEN = 144
# BS-X page window
BSX_PAGE_ADDRESS = 0x900000
BSX_PAGE_SIZE = 0x80000


def ascii_text(value: Any, limit: int | None = None) -> bytes:
    text = str(value or "")
    out = bytearray()
    for ch in text:
        code = ord(ch)
        if 0x20 <= code < 0x7F:
            out.append(code)
        elif code == 0x00A0:
            out.append(0x20)
        else:
            out.append(0x3F)
        if limit is not None and len(out) >= limit:
            break
    return bytes(out)


def field(value: Any, length: int) -> bytes:
    raw = ascii_text(value, length - 1)
    return raw.ljust(length, b"\x00")


def _get(url: str, timeout: float = 8.0) -> bytes:
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(req, timeout=timeout) as response:
            return response.read(8 * 1024 * 1024)
    except HTTPError as exc:
        try:
            exc.close()
        except Exception:
            pass
        raise


def _get_json(url: str, timeout: float = 8.0) -> Any:
    return json.loads(_get(url, timeout).decode("utf-8", errors="replace"))


def _write_private(path: Path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp, path)
    except OSError:
        pass


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


@dataclass
class Transmission:
    slug: str
    name: str
    default: bool = False
    on_air: bool = False
    block: Any = None
    next_start: Any = None
    soundlink: str = ""
    window_tz: str = ""
    window_utc_offset: int = 0


@dataclass
class ScheduleEntry:
    start_at: int | None
    end_at: int | None
    start_text: str
    end_text: str
    program: str
    building: str
    lci: Any = None
    destination: Any = None


@dataclass
class ScheduleCache:
    slug: str
    name: str
    day: str
    entries: list[ScheduleEntry] = dataclass_field(default_factory=list)


class BSXError(Exception):
    def __init__(self, kind: str, message: str = ""):
        super().__init__(message or kind)
        self.kind = kind


class BSXBackend:
    def __init__(self, enabled: bool, state_dir: Path | None = None):
        self.enabled = enabled
        self.state_dir = Path(state_dir) if state_dir is not None else _state_dir()
        self.state_path = self.state_dir / "bsx_state.json"
        saved = _read_json(self.state_path)
        self.selected_slug: str | None = saved.get("source") if isinstance(saved.get("source"), str) else None
        self.original_speed = bool(saved.get("original_speed", False))
        self.keep = False  # local SD copy is not implemented until the card is backed up
        self.language = 0
        self.transmissions: list[Transmission] | None = None
        self.gen = 0
        self.last_fetch = 0.0
        self.message_code = ""
        self.last_error = ""
        self.schedule_cache: dict[str, ScheduleCache] = {}
        self._list_identity = None
        self._page_cache: bytes | None = None
        self._page_fetch_at = 0.0
        self._page_url_seen: set[str] = set()

    def _save_state(self) -> None:
        _write_private(self.state_path, {
            "source": self.selected_slug,
            "original_speed": self.original_speed,
        })

    def set_language(self, language: int) -> None:
        self.language = int(language) & 0x0F

    def refresh(self, force: bool = False) -> None:
        if not self.enabled:
            return
        now = time.monotonic()
        if not force and self.transmissions is not None and now - self.last_fetch < 30.0:
            return
        if not force and now - self.last_fetch < 30.0:
            return
        try:
            data = _get_json(BSX_TRANSMISSIONS_URL, timeout=6.0)
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
            self.last_error = str(exc)
            self.last_fetch = now
            return
        items = data.get("transmissions") if isinstance(data, dict) else None
        if not isinstance(items, list):
            self.last_fetch = now
            return
        parsed: list[Transmission] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            slug = str(item.get("slug") or "")
            name = str(item.get("name") or slug)
            if not slug:
                continue
            block = item.get("block")
            parsed.append(Transmission(
                slug=slug,
                name=name,
                default=bool(item.get("default")),
                on_air=bool(item.get("on_air")),
                block=block,
                next_start=item.get("next_start"),
                soundlink=str(item.get("soundlink") or ""),
                window_tz=str(item.get("window_tz") or ""),
                window_utc_offset=int(item.get("window_utc_offset") or 0),
            ))
        self.transmissions = parsed
        self.message_code = str(data.get("message_code") or "")
        identity = [(t.slug, t.name, t.default, t.on_air,
                     json.dumps(t.block, sort_keys=True, default=str)) for t in parsed]
        if identity != self._list_identity:
            self._list_identity = identity
            self.gen = (self.gen + 1) & 0xFF
            if self.gen == 0:
                self.gen = 1
            self._page_cache = None
        self.last_fetch = now
        self.last_error = ""

    def list_entries(self) -> list[Transmission]:
        return list(self.transmissions or [])[:WQ_A_BSX_NMAX]

    def selected_index(self) -> int:
        entries = self.list_entries()
        if self.selected_slug == "__card__":
            return WQ_BSX_CARD
        if self.selected_slug is not None:
            for i, entry in enumerate(entries):
                if entry.slug == self.selected_slug:
                    return i
            return WQ_BSX_NOLIST
        if entries:
            for i, entry in enumerate(entries):
                if entry.default:
                    return i
            return 0
        return WQ_BSX_NOLIST

    def selected_transmission(self) -> Transmission | None:
        idx = self.selected_index()
        entries = self.list_entries()
        if 0 <= idx < len(entries):
            return entries[idx]
        return None

    @property
    def online(self) -> bool:
        if not self.enabled:
            return False
        tx = self.selected_transmission()
        return bool(tx and tx.on_air)

    @property
    def has_broadcast(self) -> bool:
        return self.online

    def n_value(self) -> int:
        if self.transmissions is None:
            return WQ_BSX_NOLIST
        return min(len(self.transmissions), WQ_A_BSX_NMAX)

    def message_value(self) -> int:
        if not self.enabled:
            return WQ_BSX_MSG_OFF
        if self.selected_index() == WQ_BSX_CARD:
            return WQ_BSX_MSG_CARD
        entries = self.list_entries()
        if not entries:
            return WQ_BSX_MSG_NOTX
        tx = self.selected_transmission()
        if tx is None:
            return WQ_BSX_MSG_NOTX
        if tx.on_air:
            return WQ_BSX_MSG_NONE
        if any(e.on_air for e in entries):
            return WQ_BSX_MSG_THIS
        return WQ_BSX_MSG_NOAIR

    def flags_value(self) -> int:
        if not self.enabled:
            return 0
        flags = WQ_BSXF_ON | WQ_BSXF_SPEED
        if self.keep:
            flags |= WQ_BSXF_KEEP
        if self.original_speed:
            flags |= WQ_BSXF_ORIGINAL
        if self.online:
            flags |= WQ_BSXF_ONLINE
        return flags

    def set_source(self, src: int) -> bool:
        if src == WQ_BSX_CARD:
            self.selected_slug = "__card__"
            self._save_state()
            return True
        entries = self.list_entries()
        if 0 <= src < len(entries):
            self.selected_slug = entries[src].slug
            self._save_state()
            return True
        return False

    def set_speed(self, original: int) -> bool:
        if original not in (0, 1):
            return False
        self.original_speed = bool(original)
        self._save_state()
        return True

    def set_keep(self, keep: int) -> bool:
        if keep not in (0, 1):
            return False
        if keep == 1:
            # Writing a copy to /sd2snes/bsx/ requires a backed-up SD card.
            return False
        self.keep = False
        self._save_state()
        return True

    def speed_texts(self, txt_mark: bool) -> tuple[bytes, bytes, bytes, bytes]:
        if self.language == 1:  # Portuguese
            label = "Velocidade do download"
            desc = ("Rapida acompanha o ritmo da Cidade; Original usa o ritmo do satelite. "
                    "A copia local no cartao SD nao esta ativa.")
            fast, orig = "Rapida", "Original"
        else:
            label = "Download speed"
            desc = ("Fast follows the Town's pace; Original uses the satellite's own pace. "
                    "Local copy on the SD card is not active.")
            fast, orig = "Fast", "Original"
        if txt_mark:
            row_text = label
        else:
            row_text = f"{label}  {orig if self.original_speed else fast}"
        return (field(row_text, LT_BSXSPD_ROW_LEN),
                field(desc, LT_BSXSPD_DESC_LEN),
                field(fast, WQ_A_BSX_VAL_LEN),
                field(orig, WQ_A_BSX_VAL_LEN))

    def linktxt_block(self, txt_mark: bool) -> bytes:
        row, desc, _, _ = self.speed_texts(txt_mark)
        return (row + desc).ljust(LINKTXT_SIZE, b"\x00")[:LINKTXT_SIZE]

    def _parse_schedule(self, slug: str, data: dict) -> ScheduleCache:
        tx = data.get("transmission") if isinstance(data.get("transmission"), dict) else {}
        name = str(tx.get("name") or slug)
        day = str(data.get("day") or datetime.now().strftime("%Y-%m-%d"))
        schedule = data.get("schedule")
        entries: list[ScheduleEntry] = []
        if isinstance(schedule, dict):
            folders = schedule.get("folders")
            if isinstance(folders, list):
                for folder in folders:
                    if not isinstance(folder, dict):
                        continue
                    bname = str(folder.get("name") or "")
                    files = folder.get("files")
                    if not isinstance(files, list):
                        continue
                    for item in files:
                        if not isinstance(item, dict):
                            continue
                        start_at = item.get("start_at")
                        end_at = item.get("end_at")
                        try:
                            start_at_i = int(start_at) if start_at is not None else None
                        except (TypeError, ValueError):
                            start_at_i = None
                        try:
                            end_at_i = int(end_at) if end_at is not None else None
                        except (TypeError, ValueError):
                            end_at_i = None
                        entries.append(ScheduleEntry(
                            start_at=start_at_i,
                            end_at=end_at_i,
                            start_text=str(item.get("start") or ""),
                            end_text=str(item.get("end") or ""),
                            program=str(item.get("name") or ""),
                            building=bname,
                            lci=item.get("lci"),
                            destination=item.get("destination"),
                        ))
        entries.sort(key=lambda e: (e.start_at if e.start_at is not None else 2**62,
                                    e.start_text, e.program))
        capped = entries[:WQ_SC_MAX]
        return ScheduleCache(slug=slug, name=name, day=day, entries=capped)

    def fetch_schedule(self, fetch: bool = True) -> ScheduleCache | None:
        tx = self.selected_transmission()
        if tx is None:
            return None
        if not fetch:
            cache = self.schedule_cache.get(tx.slug)
            if cache is not None:
                return cache
            return None
        url = f"{GAMEDB_BASE}/api/bsx/{tx.slug}/schedule"
        data = _get_json(url, timeout=9.0)
        if not isinstance(data, dict):
            raise BSXError("network", "resposta inválida")
        cache = self._parse_schedule(tx.slug, data)
        self.schedule_cache[tx.slug] = cache
        return cache

    def schedule_state(self, cache: ScheduleCache | None, error_kind: str | None = None) -> int:
        tx = self.selected_transmission()
        if self.selected_index() == WQ_BSX_CARD:
            return WQ_SC_CARD
        if tx is None:
            return WQ_SC_NOTX
        if error_kind == "network":
            return WQ_SC_NONET
        if cache is None:
            return WQ_SC_NONE
        if not cache.entries:
            return WQ_SC_NONE
        return WQ_SC_OK

    @staticmethod
    def _bcd(value: int) -> int:
        return ((value // 10) << 4) | (value % 10)

    def schedule_payload_data(self, cache: ScheduleCache | None, page: int,
                              state: int) -> dict:
        day = cache.day if cache else ""
        name = cache.name if cache else (self.selected_transmission().name
                                         if self.selected_transmission() else "")
        entries = cache.entries if (cache and state == WQ_SC_OK) else []
        total = len(entries)
        page = max(0, min(int(page), 7))
        start = page * WQ_SC_PER
        page_entries = entries[start:start + WQ_SC_PER]
        now = int(time.time())
        out = []
        for e in page_entries:
            onair = False
            allday = False
            if e.start_at is not None and e.end_at is not None:
                onair = e.start_at <= now < e.end_at
                allday = (e.end_at - e.start_at) >= 24 * 3600 - 60
                try:
                    st = datetime.fromtimestamp(e.start_at)
                    en = datetime.fromtimestamp(e.end_at)
                    sh, sm, eh, em = st.hour, st.minute, en.hour, en.minute
                except (OSError, OverflowError, ValueError):
                    sh, sm, eh, em = self._from_text_times(e)
            else:
                sh, sm, eh, em = self._from_text_times(e)
                allday = (e.start_text.startswith("00:00") and
                          e.end_text in ("24:00", "23:59", "00:00"))
            out.append({
                "flags": (WQ_SCF_ONAIR if onair else 0) | (WQ_SCF_ALLDAY if allday else 0),
                "sh": self._bcd(sh & 0x1F), "sm": self._bcd(sm & 0x3F),
                "eh": self._bcd(eh & 0x1F), "em": self._bcd(em & 0x3F),
                "program": e.program, "building": e.building,
            })
        return {"state": state, "page": page, "day": day, "name": name,
                "total": total, "entries": out}

    @staticmethod
    def _from_text_times(entry: ScheduleEntry) -> tuple[int, int, int, int]:
        def parse(value: str, default_h: int) -> tuple[int, int]:
            try:
                parts = value.strip().split(":")
                return int(parts[0]), int(parts[1]) if len(parts) > 1 else 0
            except (ValueError, IndexError):
                return default_h, 0
        sh, sm = parse(entry.start_text, 0)
        eh, em = parse(entry.end_text, 23)
        return sh, sm, eh, em

    def fetch_page_window(self, timeout: float = 0.8) -> bytes | None:
        """Fetch the broadcast page window when the live block advertises it.

        The firmware waits at most 1.5 s for NB_EV_BSX_LOAD, so only explicit
        URLs embedded in the GameDB block or inline base64 data are tried, with
        a short timeout.  Without usable data the card's bsxpage.bin / existing
        PSRAM window is left untouched.
        """
        tx = self.selected_transmission()
        if not (self.enabled and tx and tx.on_air and isinstance(tx.block, dict)):
            return None
        now = time.monotonic()
        if self._page_cache is not None:
            return self._page_cache
        if now - self._page_fetch_at < 5.0:
            return None
        self._page_fetch_at = now
        block = tx.block
        # Base64 pages embedded directly in the block object.
        for key in ("pages", "window", "page_data", "data"):
            value = block.get(key)
            if isinstance(value, str) and len(value) >= 512:
                try:
                    raw = base64.b64decode(value, validate=False)
                    if 512 <= len(raw) <= BSX_PAGE_SIZE:
                        self._page_cache = raw
                        return raw
                except Exception:
                    pass
        for key in ("page_url", "pages_url", "window_url", "data_url", "url"):
            value = block.get(key)
            if not (isinstance(value, str) and value.startswith(("http://", "https://"))):
                continue
            if value in self._page_url_seen:
                continue
            self._page_url_seen.add(value)
            try:
                raw = _get(value, timeout=timeout)
            except Exception:
                continue
            if 512 <= len(raw) <= BSX_PAGE_SIZE and not raw.lstrip().startswith(b"{"):
                self._page_cache = raw
                return raw
        return None
