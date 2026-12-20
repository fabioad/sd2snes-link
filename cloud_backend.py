"""sd2snes+ cloud account, cloud patches and cloud save helpers.

Talks to the public link-cloud API used by the sd2snes+ Link:
  https://sd2snes.ludufre.com/api/link-cloud/v1

The account token and sync metadata stay on the notebook (mode 600).  Card
writes are performed by the caller after its backup gate, never here.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from dataclasses import dataclass, field as dataclass_field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from paths import state_dir as _state_dir
ROOT = Path(__file__).resolve().parent
USER_AGENT = "sd2snes-ubuntu/0.1"
CLOUD_ROOT = "https://sd2snes.ludufre.com/api/link-cloud"
CLOUD_BASE = CLOUD_ROOT + "/v1"

WQ_CLOUD_NONE, WQ_CLOUD_PAIRED, WQ_CLOUD_PAIRING = 0, 1, 2

# patch reasons / phases
WQ_PX_R_NONE = 0
WQ_PX_R_NONET = 1
WQ_PX_R_NOINET = 2
WQ_PX_R_RATE = 3
WQ_PX_R_QUOTA = 4
WQ_PX_R_BUSY = 5
WQ_PX_R_NOTOKEN = 6
WQ_PX_R_PAIR = 7
WQ_PX_R_FAILED = 8
WQ_PX_R_GONE = 9
WQ_PX_R_CARD = 10
WQ_PX_R_PATH = 11
WQ_PX_R_SPACE = 12
WQ_PX_R_FORMAT = 13
WQ_PX_R_CANCEL = 14
WQ_PX_R_GAME = 15
WQ_PX_R_BADARG = 16
WQ_PX_R_DAMAGED = 17
WQ_PX_R_NOPIC = 18
WQ_PX_R_UNKNOWN = 255
WQ_PX_PH_PREP, WQ_PX_PH_DOWN, WQ_PX_PH_WRITE, WQ_PX_PH_CHECK, WQ_PX_PH_DONE = 1, 2, 3, 4, 5
WQ_PX_PF_GSS, WQ_PX_PF_COV = 0, 1

# cloud restore/delete reasons / phases
WQ_CV_R_NONE = 0
WQ_CV_R_NONET = 1
WQ_CV_R_NOINET = 2
WQ_CV_R_NOTPAIRED = 3
WQ_CV_R_RATE = 4
WQ_CV_R_GONE = 5
WQ_CV_R_STALE = 6
WQ_CV_R_CARD = 7
WQ_CV_R_DAMAGED = 9
WQ_CV_R_BUSY = 10
WQ_CV_R_CANCEL = 11
WQ_CV_R_GAME = 12
WQ_CV_R_BADARG = 13
WQ_CV_R_UNSUP = 14
WQ_CV_R_UNKNOWN = 255
WQ_CV_PH_PREP, WQ_CV_PH_DOWN, WQ_CV_PH_WRITE, WQ_CV_PH_CHECK, WQ_CV_PH_DONE = 1, 2, 4, 5, 7
WQ_CVRF_SAME = 0x01
WQ_CVF_PARTIAL = 0x01
CI_MAX = (0x8000 - 16) // 12
CV_MAX = 20
CI_F_PARTIAL = 0x01
CI_F_UNAVAIL = 0x02


class CloudError(Exception):
    def __init__(self, kind: str, message: str = "", *, retry_minutes: int = 0,
                 status: int = 0):
        super().__init__(message or kind)
        self.kind = kind
        self.retry_minutes = retry_minutes
        self.status = status


def fnv1a_path(path: str) -> int:
    raw = path.encode("cp1252", errors="replace")
    h = 0x811C9DC5
    for byte in raw:
        if 0x61 <= byte <= 0x7A:
            byte -= 0x20
        h ^= byte
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def fat_datetime(ts: int | float | None) -> tuple[int, int]:
    if not ts:
        return 0, 0
    try:
        dt = datetime.fromtimestamp(float(ts))
    except (OSError, OverflowError, ValueError):
        return 0, 0
    if dt.year < 1980:
        return 0, 0
    fdate = ((dt.year - 1980) << 9) | (dt.month << 5) | dt.day
    ftime = (dt.hour << 11) | (dt.minute << 5) | (dt.second // 2)
    return fdate, ftime


def _parse_timestamp(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        val = float(value)
        if val > 1e12:
            val /= 1000.0
        return int(val)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            num = float(text)
            if num > 1e12:
                num /= 1000.0
            return int(num)
        except ValueError:
            pass
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return int(dt.timestamp())
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y %H:%M"):
                try:
                    return int(datetime.strptime(text, fmt).timestamp())
                except ValueError:
                    continue
    return None


_DATE_FMT = {0: "md", 1: "dmy", 2: "dmy", 3: "dmy", 4: "dmy", 5: "dmy",
             6: "dmy", 7: "dmy", 8: "ymd", 9: "md"}
_DATE_SEP = {0: "/", 1: "/", 2: "/", 3: ".", 4: "/", 5: "/", 6: ".", 7: "-",
             8: "/", 9: "/"}


def format_menu_date(ts: int | float | None, language: int = 0) -> str:
    if not ts:
        return ""
    try:
        dt = datetime.fromtimestamp(float(ts))
    except (OSError, OverflowError, ValueError):
        return ""
    order = _DATE_FMT.get(language & 0x0F, "md")
    sep = _DATE_SEP.get(language & 0x0F, "/")
    date = (f"{dt.month:02d}{sep}{dt.day:02d}{sep}{dt.year:04d}" if order == "md"
            else f"{dt.year:04d}{sep}{dt.month:02d}{sep}{dt.day:02d}" if order == "ymd"
            else f"{dt.day:02d}{sep}{dt.month:02d}{sep}{dt.year:04d}")
    return f"{date} {dt.hour:02d}:{dt.minute:02d}"


def format_release_date(text: str, language: int = 0) -> str:
    if not text:
        return ""
    try:
        dt = datetime.strptime(text[:10], "%Y-%m-%d")
    except ValueError:
        return text[:10]
    order = _DATE_FMT.get(language & 0x0F, "md")
    sep = _DATE_SEP.get(language & 0x0F, "/")
    if order == "md":
        return f"{dt.month:02d}{sep}{dt.day:02d}{sep}{dt.year:04d}"
    if order == "ymd":
        return f"{dt.year:04d}{sep}{dt.month:02d}{sep}{dt.day:02d}"
    return f"{dt.day:02d}{sep}{dt.month:02d}{sep}{dt.year:04d}"


def format_size_text(size: int) -> str:
    size = max(0, int(size or 0))
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{max(1, round(size / 1024))} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def ascii_bytes(value: Any, limit: int) -> bytes:
    text = str(value or "")
    out = bytearray()
    for ch in text:
        code = ord(ch)
        out.append(code if 0x20 <= code < 0x7F else 0x3F)
        if len(out) >= limit:
            break
    return bytes(out)


def field(value: Any, length: int) -> bytes:
    return ascii_bytes(value, length - 1).ljust(length, b"\x00")


def derive_slot_paths(slot1_path: str, kind: int) -> list[str] | None:
    path = slot1_path
    if not path.startswith("/") or "\x00" in path:
        return None
    if kind == 0:  # SRM: slot0 ".srm", slot1 ".01.srm", slot2 ".02.srm", slot3 ".03.srm"
        if not path.lower().endswith(".srm"):
            return None
        base = path[:-4]
        for n in (1, 2, 3):
            suffix = f".0{n}"
            if base.endswith(suffix):
                base = base[:-3]
                break
        return [f"{base}.srm", f"{base}.01.srm", f"{base}.02.srm", f"{base}.03.srm"]
    if kind == 1:  # savestates: slot0 01.state .. slot3 04.state
        if not path.lower().endswith(".state"):
            return None
        base = path[:-6]
        if not re.search(r"0[1-4]$", base):
            return None
        stem = base[:-2]
        return [f"{stem}0{i}.state" for i in (1, 2, 3, 4)]
    return None


@dataclass
class CloudVersion:
    kind: str = "current"
    version: Any = None
    timestamp: int = 0
    size: int = 0
    current: bool = False
    raw: dict = dataclass_field(default_factory=dict)


class CloudBackend:
    def __init__(self, enabled: bool, patches_enabled: bool = False,
                 state_dir: Path | None = None):
        self.enabled = enabled
        self.patches_enabled = patches_enabled
        self.state_dir = Path(state_dir) if state_dir is not None else _state_dir()
        self.account_path = self.state_dir / "cloud_account.json"
        self.sync_path = self.state_dir / "cloud_sync.json"
        data = self._read_json(self.account_path)
        self.device_id = str(data.get("device_id") or "")
        if not re.fullmatch(r"[0-9a-fA-F]{12}", self.device_id):
            self.device_id = secrets.token_hex(6)
        self.hw = str(data.get("hw") or "sd2snes-ubuntu-0.1")
        self.anon_token = str(data.get("anon_token") or "")
        self.paired_token = str(data.get("paired_token") or "")
        self.user = str(data.get("user") or "")
        self.code = str(data.get("code") or "")
        self.poll_token = str(data.get("poll_token") or "")
        self.code_expires = float(data.get("code_expires") or 0.0)
        self.last_pair_error = ""
        self.cloud_files: dict[str, dict] = {}
        self.cloud_list_loaded = False
        self.index_gen = 0
        self.cvl_gen = 0
        self.last_cvl: dict | None = None
        self.last_cvl_seq = 0
        self.sync_manifest = self._read_json(self.sync_path)
        if not isinstance(self.sync_manifest.get("files"), dict):
            self.sync_manifest["files"] = {}
        if self.enabled or self.patches_enabled:
            self._save_account()

    def _read_json(self, path: Path) -> dict:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_account(self) -> None:
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.account_path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({
                    "device_id": self.device_id, "hw": self.hw,
                    "anon_token": self.anon_token, "paired_token": self.paired_token,
                    "user": self.user, "code": self.code,
                    "poll_token": self.poll_token, "code_expires": self.code_expires,
                }, handle, indent=2, sort_keys=True)
                handle.write("\n")
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.account_path)
        except OSError:
            pass

    def _save_sync(self) -> None:
        try:
            tmp = self.sync_path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self.sync_manifest, handle, indent=2, sort_keys=True)
                handle.write("\n")
            os.replace(tmp, self.sync_path)
        except OSError:
            pass

    @property
    def paired(self) -> bool:
        return bool(self.paired_token and self.user)

    @property
    def state(self) -> int:
        if not self.enabled:
            return WQ_CLOUD_NONE
        if self.code and time.time() > self.code_expires > 0:
            self.code = ""
            self.poll_token = ""
            self.code_expires = 0.0
            self._save_account()
        if self.paired:
            return WQ_CLOUD_PAIRED
        if self.code or self.poll_token:
            return WQ_CLOUD_PAIRING
        return WQ_CLOUD_NONE

    def _request(self, method: str, path: str, *, token: str | None = None,
                 json_body: Any = None, data: bytes | None = None,
                 timeout: float = 12.0, content_type: str | None = None,
                 accept: str = "application/json") -> tuple[int, bytes]:
        url = path if path.startswith("http") else CLOUD_BASE + path
        headers = {"User-Agent": USER_AGENT, "Accept": accept}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        body = data
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif content_type:
            headers["Content-Type"] = content_type
        req = Request(url, data=body, method=method.upper(), headers=headers)
        try:
            with urlopen(req, timeout=timeout) as response:
                return int(response.status), response.read(64 * 1024 * 1024)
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
            self._raise_http(exc.code, raw)
            raise CloudError("unknown", status=exc.code)
        except (URLError, TimeoutError, OSError) as exc:
            raise CloudError("nonet", str(exc)) from exc

    @staticmethod
    def _raise_http(status: int, raw: bytes) -> None:
        payload = {}
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            pass
        err = str(payload.get("error") or "") if isinstance(payload, dict) else ""
        msg = str(payload.get("message") or err or f"HTTP {status}") if isinstance(payload, dict) else f"HTTP {status}"
        retry_min = 0
        try:
            retry_min = int(payload.get("retry_after") or payload.get("retry_minutes") or 0)
        except (TypeError, ValueError, AttributeError):
            pass
        if status == 401:
            raise CloudError("notpaired", msg, status=status)
        if status == 403 and err == "pair_required":
            raise CloudError("pair", msg, status=status)
        if status == 403:
            raise CloudError("notpaired", msg, status=status)
        if status == 404:
            raise CloudError("gone", msg, status=status)
        if status == 429 or err in ("rate_limited", "quota_exceeded", "busy"):
            kind = {"rate_limited": "rate", "quota_exceeded": "quota", "busy": "busy"}.get(err, "rate")
            raise CloudError(kind, msg, retry_minutes=retry_min, status=status)
        if status == 502 or err == "upstream_failed":
            raise CloudError("upstream", msg, status=status)
        if status >= 500:
            raise CloudError("noinet", msg, status=status)
        if err == "not_found":
            raise CloudError("gone", msg, status=status)
        raise CloudError("noinet", msg, status=status)

    def ensure_token(self, *, require_paired: bool = False) -> str:
        if not self.enabled and not self.patches_enabled:
            raise CloudError("off", "módulo desligado")
        if self.paired and self.paired_token:
            return self.paired_token
        if require_paired:
            raise CloudError("notpaired", "conta não pareada")
        if self.anon_token:
            return self.anon_token
        status, raw = self._request("POST", "/device/register", json_body={
            "device_id": self.device_id, "hw": self.hw,
        }, timeout=10.0)
        payload = json.loads(raw.decode("utf-8", errors="replace"))
        token = str(payload.get("device_token") or "")
        if not token:
            raise CloudError("notoken", "registro anônimo sem token")
        if payload.get("kind") == "paired":
            self.paired_token = token
            self.user = self._extract_user(payload) or self.user or "Conta"
        else:
            self.anon_token = token
        self._save_account()
        return token

    @staticmethod
    def _extract_user(payload: Any) -> str:
        if not isinstance(payload, dict):
            return ""
        for key in ("display_name", "displayName", "nickname", "user", "username", "name"):
            val = payload.get(key)
            if isinstance(val, str) and val:
                return val
            if isinstance(val, dict):
                nested = CloudBackend._extract_user(val)
                if nested:
                    return nested
        return ""

    def pair_start(self) -> str:
        if not self.enabled:
            raise CloudError("off", "nuvem desligada")
        try:
            status, raw = self._request("POST", "/pair/start", json_body={
                "device_id": self.device_id, "hw": self.hw,
            }, timeout=10.0)
        except CloudError as exc:
            if exc.kind == "nonet":
                raise
            raise
        payload = json.loads(raw.decode("utf-8", errors="replace"))
        code = str(payload.get("code") or "")
        poll_token = str(payload.get("poll_token") or "")
        if not code or not poll_token:
            raise CloudError("noinet", "código de pareamento ausente")
        expires = float(payload.get("expires_in") or 600)
        self.code = code
        self.poll_token = poll_token
        self.code_expires = time.time() + expires
        self._save_account()
        return code

    def poll_pair(self) -> int:
        if self.state != WQ_CLOUD_PAIRING or not self.poll_token:
            return self.state
        try:
            status, raw = self._request(
                "GET", "/pair/poll?" + urlencode({"poll_token": self.poll_token}),
                timeout=6.0)
            payload = json.loads(raw.decode("utf-8", errors="replace"))
        except (CloudError, ValueError) as exc:
            if isinstance(exc, CloudError) and exc.kind == "gone":
                self.code = ""
                self.poll_token = ""
                self._save_account()
            return self.state
        if not isinstance(payload, dict):
            return self.state
        state_text = str(payload.get("status") or payload.get("state") or "").lower()
        token = (payload.get("device_token") or payload.get("token") or
                 payload.get("paired_token") or payload.get("link_token"))
        if state_text in ("paired", "approved", "ok", "success") or token:
            if not token:
                try:
                    token = self.ensure_token(require_paired=False)
                except CloudError:
                    token = None
            if token:
                self.paired_token = str(token)
                self.user = self._extract_user(payload) or self.user or "Conta"
                self.code = ""
                self.poll_token = ""
                self.code_expires = 0.0
                self._save_account()
                return WQ_CLOUD_PAIRED
        if state_text in ("expired", "denied", "failed", "error", "cancelled", "canceled"):
            self.code = ""
            self.poll_token = ""
            self.code_expires = 0.0
            self._save_account()
        return self.state

    def unpair(self) -> None:
        token = self.paired_token
        if token:
            for path in ("/device", "/device/register"):
                try:
                    self._request("DELETE", path, token=token, timeout=6.0)
                    break
                except CloudError:
                    continue
        self.paired_token = ""
        self.user = ""
        self.code = ""
        self.poll_token = ""
        self.code_expires = 0.0
        self.cloud_files = {}
        self.cloud_list_loaded = False
        self._save_account()

    # ---- patches ----
    @staticmethod
    def parse_entry_id(entry_id: str) -> tuple[str, int]:
        match = re.match(r"^(rhp|rhdn|smwc):(\d+)$", str(entry_id or "").lower())
        if not match:
            raise CloudError("badarg", "id inválido")
        return match.group(1), int(match.group(2))

    def patch_list(self, crc: str) -> dict:
        crc = crc.upper()
        if not re.fullmatch(r"[0-9A-F]{8}", crc):
            raise CloudError("badarg", "CRC inválido")
        token = self.ensure_token(require_paired=False)
        status, raw = self._request("GET", f"/patches?crc={crc}", token=token, timeout=15.0)
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError as exc:
            raise CloudError("noinet", "resposta inválida") from exc
        if not isinstance(data, dict):
            raise CloudError("noinet", "resposta inválida")
        return data

    def patch_download_manifest(self, crc: str, source: str, entry_id: str) -> tuple[int, dict]:
        crc = crc.upper()
        token = self.ensure_token(require_paired=False)
        query = urlencode({"crc": crc, "src": source, "id": entry_id})
        status, raw = self._request("GET", "/patches/download?" + query, token=token, timeout=20.0)
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError as exc:
            raise CloudError("noinet", "resposta inválida") from exc
        return status, data if isinstance(data, dict) else {}

    def patch_file(self, download_path: str) -> bytes:
        if not isinstance(download_path, str) or not download_path.startswith("/"):
            raise CloudError("noinet", "caminho de arquivo inválido")
        if download_path.startswith("/v1/"):
            url = CLOUD_ROOT + download_path
        elif download_path.startswith("/api/"):
            url = "https://sd2snes.ludufre.com" + download_path
        else:
            url = CLOUD_BASE + download_path
        token = self.ensure_token(require_paired=False)
        status, raw = self._request("GET", url, token=token, timeout=30.0,
                                    accept="application/octet-stream")
        return raw

    def patch_image(self, crc: str, source: str, entry_id: str, n: int, fmt: int) -> bytes:
        crc = crc.upper()
        token = self.ensure_token(require_paired=False)
        query = {"crc": crc, "src": source, "id": entry_id, "n": str(int(n))}
        if fmt == 1:
            query["fmt"] = "cov"
        status, raw = self._request("GET", "/patches/image?" + urlencode(query),
                                    token=token, timeout=15.0,
                                    accept="application/octet-stream")
        return raw

    # ---- cloud saves ----
    def _parse_file_list(self, payload: Any) -> dict[str, dict]:
        entries: list[Any]
        if isinstance(payload, list):
            entries = payload
        elif isinstance(payload, dict):
            for key in ("files", "items", "entries", "backups", "list", "data"):
                if isinstance(payload.get(key), list):
                    entries = payload[key]
                    break
            else:
                entries = []
                # dict keyed by path
                for key, val in payload.items():
                    if isinstance(key, str) and key.startswith("/") and isinstance(val, dict):
                        entries.append({"path": key, **val})
        else:
            entries = []
        files: dict[str, dict] = {}
        for item in entries:
            if not isinstance(item, dict):
                continue
            path = None
            for key in ("path", "card_path", "file", "filename", "name", "key"):
                val = item.get(key)
                if isinstance(val, str) and val.startswith("/"):
                    path = val
                    break
            if not path:
                continue
            size = 0
            for key in ("size", "bytes", "length", "size_bytes"):
                try:
                    if item.get(key) is not None:
                        size = int(item[key])
                        break
                except (TypeError, ValueError):
                    pass
            ts = None
            for key in ("mtime", "modified", "updated_at", "timestamp", "created_at",
                        "date", "taken_at", "time", "uploaded_at"):
                ts = _parse_timestamp(item.get(key))
                if ts is not None:
                    break
            fdate, ftime = fat_datetime(ts)
            version = item.get("version", item.get("id"))
            files[path] = {"path": path, "size": size, "timestamp": ts or 0,
                           "fdate": fdate, "ftime": ftime, "version": version}
        return files

    def refresh_cloud_list(self) -> dict[str, dict]:
        token = self.ensure_token(require_paired=True)
        last_exc: CloudError | None = None
        for path in ("/backup", "/backup/files", "/backup/list"):
            try:
                status, raw = self._request("GET", path, token=token, timeout=15.0)
                payload = json.loads(raw.decode("utf-8", errors="replace"))
                self.cloud_files = self._parse_file_list(payload)
                self.cloud_list_loaded = True
                self.index_gen = (self.index_gen + 1) & 0xFFFFFFFF
                return self.cloud_files
            except CloudError as exc:
                last_exc = exc
                if exc.kind == "gone":
                    continue
                raise
        if last_exc:
            raise last_exc
        return self.cloud_files

    def cloud_versions(self, path: str) -> list[CloudVersion]:
        token = self.ensure_token(require_paired=True)
        status, raw = self._request(
            "GET", "/backup/versions?" + urlencode({"path": path}),
            token=token, timeout=15.0)
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError as exc:
            raise CloudError("noinet", "resposta inválida") from exc
        items: list[Any] = []
        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict):
            for key in ("versions", "items", "files", "history", "entries"):
                if isinstance(payload.get(key), list):
                    items = payload[key]
                    break
        result: list[CloudVersion] = []
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            version = item.get("version", item.get("id", i))
            ts = None
            for key in ("mtime", "modified", "created_at", "updated_at", "timestamp",
                        "date", "taken_at", "time", "saved_at"):
                ts = _parse_timestamp(item.get(key))
                if ts is not None:
                    break
            try:
                size = int(item.get("size", item.get("bytes", 0)) or 0)
            except (TypeError, ValueError):
                size = 0
            current = bool(item.get("is_current", item.get("current", False)))
            result.append(CloudVersion(
                kind=str(item.get("kind") or "current"), version=version,
                timestamp=ts or 0, size=size, current=current, raw=item))
        if result and not any(v.current for v in result):
            result[0].current = True
        result.sort(key=lambda v: (0 if v.current else 1, -(v.timestamp or 0)))
        return result

    def cloud_versions_for_slots(self, slot1_path: str, kind: int,
                                 language: int = 0) -> tuple[list[dict], bool]:
        paths = derive_slot_paths(slot1_path, kind)
        if paths is None:
            raise CloudError("badarg", "caminho de slot inválido")
        records: list[dict] = []
        partial = False
        for slot, path in enumerate(paths):
            versions = self.cloud_versions(path)
            for ver in versions:
                info = ver.raw
                cur = bool(info.get("is_current", info.get("current", ver.current)))
                ts = ver.timestamp
                for key in ("mtime", "modified", "created_at", "updated_at", "timestamp", "date"):
                    parsed = _parse_timestamp(info.get(key))
                    if parsed is not None:
                        ts = parsed
                        break
                size = ver.size
                if not size:
                    try:
                        size = int(info.get("size", info.get("bytes", 0)) or 0)
                    except (TypeError, ValueError):
                        size = 0
                records.append({
                    "flags": 0x01 if cur else 0,
                    "date": format_menu_date(ts, language),
                    "size_text": format_size_text(size),
                    "slot": slot, "bytes": size,
                    "path": path, "version": ver.version,
                    "timestamp": ts, "current": cur,
                })
                if len(records) >= CV_MAX:
                    partial = True
                    break
            if partial:
                break
        records.sort(key=lambda r: (r["slot"], 0 if r["current"] else 1, -(r["timestamp"] or 0)))
        return records[:CV_MAX], partial

    def cloud_download(self, path: str, version: Any = None) -> bytes:
        token = self.ensure_token(require_paired=True)
        query = {"path": path}
        if version is not None:
            query["version"] = str(version)
        status, raw = self._request("GET", "/backup/file?" + urlencode(query),
                                    token=token, timeout=60.0,
                                    accept="application/octet-stream")
        return raw

    def cloud_upload(self, path: str, data: bytes) -> None:
        token = self.ensure_token(require_paired=True)
        query = "?" + urlencode({"path": path})
        attempts = (
            ("PUT", "/backup/file" + query),
            ("POST", "/backup/file" + query),
            ("PUT", "/backup/sync" + query),
            ("PUT", "/backup" + query),
        )
        last: CloudError | None = None
        for method, sub in attempts:
            try:
                self._request(method, sub, token=token, data=data, timeout=60.0,
                              content_type="application/octet-stream")
                fdate, ftime = fat_datetime(time.time())
                self.cloud_files[path] = {"path": path, "size": len(data),
                                          "timestamp": int(time.time()),
                                          "fdate": fdate, "ftime": ftime,
                                          "version": None}
                self.cloud_list_loaded = True
                return
            except CloudError as exc:
                last = exc
                if exc.kind in ("gone", "noinet") and exc.status in (404, 405):
                    continue
                raise
        if last:
            raise last

    def cloud_delete(self, path: str, version: Any = None) -> None:
        token = self.ensure_token(require_paired=True)
        query = {"path": path}
        if version is not None:
            query["version"] = str(version)
        status, raw = self._request(
            "DELETE", "/backup/file?" + urlencode(query), token=token, timeout=20.0)
        self.cloud_files.pop(path, None)

    def build_cloudidx(self, files: dict[str, dict] | None = None,
                       gen: int | None = None, unavailable: bool = False) -> bytes:
        files = self.cloud_files if files is None else files
        entries = []
        for path, info in files.items():
            if not (path.startswith("/sd2snes/saves/") or path.startswith("/sd2snes/states/")):
                continue
            entries.append((fnv1a_path(path), int(info.get("size", 0)),
                            int(info.get("fdate", 0)), int(info.get("ftime", 0))))
        entries.sort(key=lambda row: row[0])
        partial = False
        if len(entries) > CI_MAX:
            entries = entries[:CI_MAX]
            partial = True
        flags = 0
        if unavailable:
            flags = CI_F_PARTIAL | CI_F_UNAVAIL
            entries = []
        elif partial:
            flags = CI_F_PARTIAL
        gen_val = (self.index_gen if gen is None else gen) & 0xFFFFFFFF
        out = bytearray(16 + len(entries) * 12)
        out[0:2] = b"CI"
        out[2] = 1
        out[3] = flags
        out[4:6] = (len(entries) & 0xFFFF).to_bytes(2, "little")
        out[6:8] = (12).to_bytes(2, "little")
        out[8:12] = gen_val.to_bytes(4, "little")
        for i, (h, size, fdate, ftime) in enumerate(entries):
            base = 16 + i * 12
            out[base:base + 4] = h.to_bytes(4, "little")
            out[base + 4:base + 8] = (size & 0xFFFFFFFF).to_bytes(4, "little")
            out[base + 8:base + 10] = (fdate & 0xFFFF).to_bytes(2, "little")
            out[base + 10:base + 12] = (ftime & 0xFFFF).to_bytes(2, "little")
        return bytes(out)

    def build_cloudver(self, seq: int, records: list[dict], kind: int,
                       partial: bool = False) -> tuple[bytes, int]:
        self.cvl_gen = (self.cvl_gen + 1) & 0xFF
        if self.cvl_gen == 0:
            self.cvl_gen = 1
        n = min(len(records), CV_MAX)
        out = bytearray(16 + n * 32)
        out[0:2] = b"CV"
        out[2] = 1
        out[3] = seq & 0xFF
        out[4] = self.cvl_gen
        out[5] = kind & 0xFF
        out[6] = n & 0xFF
        out[7] = WQ_CVF_PARTIAL if partial else 0
        for i, rec in enumerate(records[:n]):
            base = 16 + i * 32
            out[base] = int(rec.get("flags", 0)) & 0xFF
            out[base + 1:base + 18] = field(rec.get("date", ""), 17)
            out[base + 18:base + 26] = field(rec.get("size_text", ""), 8)
            out[base + 26] = int(rec.get("slot", 0)) & 0xFF
            out[base + 28:base + 32] = (int(rec.get("bytes", 0)) & 0xFFFFFFFF).to_bytes(4, "little")
        return bytes(out), self.cvl_gen


_LANG_ISO = {
    "english": "EN", "portuguese": "PT", "spanish": "ES", "french": "FR",
    "german": "DE", "italian": "IT", "dutch": "NL", "russian": "RU",
    "japanese": "JA", "chinese": "ZH", "korean": "KO", "polish": "PL",
    "swedish": "SV", "norwegian": "NO", "danish": "DA", "finnish": "FI",
}
_LANG_NAME = {0: "english", 1: "portuguese", 2: "spanish", 3: "german",
              4: "french", 5: "italian", 6: "dutch", 7: "russian",
              8: "japanese", 9: "chinese"}


def patch_reason(exc: CloudError) -> tuple[int, int, int]:
    kind = exc.kind
    if kind == "nonet":
        return WQ_PX_R_NONET, 0, 0
    if kind == "notpaired":
        return WQ_PX_R_NOTOKEN, 0, 0
    if kind == "pair":
        return WQ_PX_R_PAIR, 0, 1
    if kind == "rate":
        return WQ_PX_R_RATE, exc.retry_minutes, 1
    if kind == "quota":
        return WQ_PX_R_QUOTA, exc.retry_minutes, 1
    if kind == "busy":
        return WQ_PX_R_BUSY, exc.retry_minutes, 0
    if kind == "upstream":
        return WQ_PX_R_FAILED, 0, 0
    if kind == "gone":
        return WQ_PX_R_GONE, 0, 0
    if kind == "badarg":
        return WQ_PX_R_BADARG, 0, 0
    if kind == "space":
        return WQ_PX_R_SPACE, 0, 0
    if kind == "damaged":
        return WQ_PX_R_DAMAGED, 0, 0
    if kind == "path":
        return WQ_PX_R_PATH, 0, 0
    if kind == "format":
        return WQ_PX_R_FORMAT, 0, 0
    if kind == "card":
        return WQ_PX_R_CARD, 0, 0
    if kind == "cancel":
        return WQ_PX_R_CANCEL, 0, 0
    if kind == "game":
        return WQ_PX_R_GAME, 0, 0
    if kind == "nopic":
        return WQ_PX_R_NOPIC, 0, 0
    return WQ_PX_R_NOINET if kind == "noinet" else WQ_PX_R_UNKNOWN, 0, 0


def build_patchlist(seq: int, gen: int, crc: str, lang_mark: int, caps: int,
                    data: dict, paired: bool) -> tuple[bytes, int, int, int]:
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        entries = []
    total = int(data.get("total", len(entries)) or len(entries)) if isinstance(data, dict) else len(entries)
    language = _LANG_NAME.get(lang_mark & 0x0F, "english")
    filtered: list[dict] = []
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        source = str(entry.get("source") or "").lower()
        if source == "smwc" and not (caps & 0x01):
            continue
        filtered.append((idx, entry))
    def is_trans_lang(item):
        idx, entry = item
        if str(entry.get("type") or "").lower() != "translation":
            return False
        lang = (entry.get("language") or "").lower()
        if not lang:
            return False
        if language == "english":
            return lang in ("english", "en")
        return language in lang or lang.startswith(language[:3])
    ordered = sorted(filtered, key=lambda it: (0 if is_trans_lang(it) else 1, it[0]))
    records = []
    for _idx, entry in ordered[:255]:
        src_name = str(entry.get("source") or "rhp").lower()
        try:
            source_token, src_id = CloudBackend.parse_entry_id(str(entry.get("id") or f"{src_name}:0"))
            src_num = {"rhp": 1, "rhdn": 2, "smwc": 3}[source_token]
        except (CloudError, KeyError):
            continue
        typ = 1 if str(entry.get("type") or "").lower() == "translation" else 0
        files = entry.get("files") if isinstance(entry.get("files"), list) else []
        apply_files = [f for f in files if isinstance(f, dict) and
                       str(f.get("format") or "").lower() in ("ips", "bps")]
        fmts = 0
        total_size = 0
        for f in apply_files:
            if str(f.get("format")).lower() == "ips":
                fmts |= 1
            elif str(f.get("format")).lower() == "bps":
                fmts |= 2
            try:
                total_size += int(f.get("size") or 0)
            except (TypeError, ValueError):
                pass
        header = 0
        if apply_files:
            hdr = str(apply_files[0].get("header") or "auto").lower()
            header = 1 if hdr == "headered" else 2 if hdr == "headerless" else 0
        flags = 0x01 if (not entry.get("ready") and not paired) else 0
        if str(entry.get("type") or "").lower() == "translation" and is_trans_lang((0, entry)):
            flags |= 0x02
        lang_name = entry.get("language")
        iso = _LANG_ISO.get(str(lang_name or "").lower(), "  ") if lang_name else "  "
        authors = entry.get("authors")
        if isinstance(authors, list):
            auth_text = ", ".join(str(a) for a in authors if a)
        else:
            auth_text = str(authors or "")
        summary = " ".join(str(entry.get("summary") or "").split())
        if len(summary) > 111:
            cut = summary[:111]
            if " " in cut:
                cut = cut.rsplit(" ", 1)[0]
            summary = cut
        rec = bytearray(256)
        rec[0] = src_num
        rec[1] = typ
        rec[2] = flags
        try:
            rec[3] = max(0, min(int(entry.get("images") or 0), 255))
        except (TypeError, ValueError):
            rec[3] = 0
        rec[4:8] = (src_id & 0xFFFFFFFF).to_bytes(4, "little")
        iso_raw = ascii_bytes(iso, 2)
        rec[8:10] = iso_raw if len(iso_raw) == 2 else (iso_raw + b" " * (2 - len(iso_raw)))
        rec[10:22] = field(entry.get("version") or "", 12)
        rec[22:33] = field(format_release_date(str(entry.get("released") or ""), lang_mark & 0x0F), 11)
        rec[33] = min(len(apply_files), 255)
        rec[34] = fmts
        rec[35] = header
        rec[36:40] = (total_size & 0xFFFFFFFF).to_bytes(4, "little")
        rec[40:104] = field(entry.get("short") or entry.get("title") or "", 64)
        rec[104:144] = field(auth_text, 40)
        rec[144:256] = field(summary, 112)
        records.append(bytes(rec))
    n = len(records)
    block = bytearray(256 + n * 256)
    block[0:2] = b"PX"
    block[2] = 1
    block[3] = seq & 0xFF
    block[4] = gen & 0xFF
    block[5] = ((0x01 if total > 255 else 0) | (0x02 if paired else 0))
    block[6:8] = (n & 0xFFFF).to_bytes(2, "little")
    block[8:10] = (min(total, 0xFFFF)).to_bytes(2, "little")
    block[10:12] = (sum(1 for i, _e in ordered[:n] if str(_e.get("type") or "").lower() == "translation") & 0xFFFF).to_bytes(2, "little")
    block[12:14] = (n - int.from_bytes(block[10:12], "little") & 0xFFFF).to_bytes(2, "little")
    block[14:22] = (crc.upper().encode("ascii")[:8]).ljust(8, b"\x00")
    block[22] = lang_mark & 0xFF
    for i, rec in enumerate(records):
        block[256 + i * 256:256 + (i + 1) * 256] = rec
    return bytes(block), n, total, block[5]
