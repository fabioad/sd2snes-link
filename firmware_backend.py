"""Cartridge firmware download and installation for the Ubuntu Link host.

Downloads the official GitHub release zip, verifies its SHA-256, backs up every
existing card file it is about to replace, then writes the files through the
local QUsb2Snes API (never opening the serial port directly).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import time
import zipfile
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from internet_backend import Release, latest_release

MAX_ARCHIVE = 96 * 1024 * 1024
USER_AGENT = "sd2snes-ubuntu/0.1"


def normalize_cart_version(text: str) -> str:
    text = (text or "").strip()
    if "-br-" in text:
        return text.split("-br-", 1)[1]
    return text


def version_key(text: str):
    text = normalize_cart_version(text).lstrip("v")
    parts = re.findall(r"\d+|[A-Za-z]+", text)
    out = []
    for part in parts:
        out.append((0, int(part)) if part.isdigit() else (1, part.lower()))
    return tuple(out)


def release_version(release: Release) -> str:
    return release.version.lstrip("v")


def is_newer(latest: str, installed: str) -> bool:
    if not installed or not latest:
        return False
    a = version_key(latest)
    b = version_key(installed)
    return a > b


def download_archive(release: Release, progress: Callable[[int], None] | None = None) -> bytes:
    req = Request(release.archive, headers={"User-Agent": USER_AGENT,
                                           "Accept": "application/octet-stream"})
    data = bytearray()
    try:
        with urlopen(req, timeout=30.0) as response:
            expected = int(response.headers.get("Content-Length") or 0)
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > MAX_ARCHIVE:
                    raise ValueError("pacote de firmware grande demais")
                if progress:
                    progress(int(len(data) * 100 / expected) if expected else 0)
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise ValueError(f"download do firmware falhou: {exc}") from exc
    raw = bytes(data)
    digest = hashlib.sha256(raw).hexdigest()
    if digest != release.sha256:
        raise ValueError("SHA-256 do firmware não confere")
    return raw


def extract_files(archive: bytes) -> list[tuple[str, bytes]]:
    files: list[tuple[str, bytes]] = []
    try:
        zf = zipfile.ZipFile(io.BytesIO(archive))
    except zipfile.BadZipFile as exc:
        raise ValueError("arquivo de firmware inválido") from exc
    with zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in name.split("/"):
                raise ValueError("caminho inseguro no pacote de firmware")
            if not name.startswith("sd2snes/"):
                continue
            rel = name[len("sd2snes/"):]
            if not rel or rel.endswith("/"):
                continue
            data = zf.read(info)
            files.append((rel, data))
    if not files:
        raise ValueError("pacote de firmware sem arquivos em sd2snes/")
    # Write firmware.img last so the next boot sees a complete release.
    files.sort(key=lambda item: (item[0] == "firmware.img", item[0].lower()))
    return files


def _list_card_tree(client, root: str = "/sd2snes", depth: int = 0) -> set[str]:
    found: set[str] = set()
    if depth > 12:
        return found
    try:
        entries = client.list_files(root)
    except Exception:
        return found
    for is_dir, name in entries:
        if name in (".", ".."):
            continue
        path = root.rstrip("/") + "/" + name
        if is_dir:
            found.update(_list_card_tree(client, path, depth + 1))
        else:
            found.add(path)
    return found


def backup_files(client, files: list[tuple[str, bytes]], backup_root: Path) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = backup_root / f"fw-{stamp}"
    manifest = {"created": stamp, "files": []}
    existing_paths = _list_card_tree(client)
    for rel, _data in files:
        card_path = "/sd2snes/" + rel
        existing = None
        if card_path in existing_paths:
            try:
                existing = client.get_file(card_path)
            except Exception:
                existing = None
        if existing is None:
            continue
        local = target / "sd2snes" / rel
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(existing)
        manifest["files"].append({"path": card_path, "backup": str(local.relative_to(target)),
                                  "size": len(existing)})
    target.mkdir(parents=True, exist_ok=True)
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n",
                                           encoding="utf-8")
    return target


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


def install_cartridge(client, archive: bytes,
                      backup_root: Path = Path(__file__).resolve().parent / "backups",
                      progress: Callable[[str, int, str], None] | None = None) -> list[str]:
    files = extract_files(archive)
    total = sum(len(data) for _rel, data in files) or 1
    backup_dir = backup_files(client, files, backup_root)
    made: set[str] = set()
    written = 0
    done = 0
    names: list[str] = []
    for rel, data in files:
        card_path = "/sd2snes/" + rel
        _ensure_remote_dirs(client, card_path, made)
        if progress:
            progress("WRITING", int(done * 100 / total), rel)
        client.put_file(card_path, data)
        done += len(data)
        written += 1
        names.append(rel)
        if progress:
            progress("WRITING", int(done * 100 / total), rel)
    return names
