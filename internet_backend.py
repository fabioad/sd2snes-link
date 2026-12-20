"""Read-only internet backend for the Ubuntu Link replacement.

This checks the laptop's HTTPS connectivity and a firmware release, but cannot
forward arbitrary IP traffic to a cartridge that has no USB network interface.
No credentials, device writes or automatic downloads.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

RELEASE_URL = "https://api.github.com/repos/ludufre/sd2snes/releases/latest"
MAX_RESPONSE = 256 * 1024


@dataclass(frozen=True)
class Release:
    version: str
    page: str
    archive: str
    sha256: str


def _json_get(url: str, *, opener=urlopen) -> dict:
    if url != RELEASE_URL:
        raise ValueError("Destino de atualização não permitido")
    request = Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "sd2snes-link-ubuntu-prototype/0.1"})
    with opener(request, timeout=8) as response:
        if response.geturl() != RELEASE_URL:
            raise ValueError("Redirecionamento inesperado na consulta de atualização")
        raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise ValueError("Resposta grande demais")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Resposta inválida")
    return data


def latest_release(*, opener=urlopen) -> Release:
    data = _json_get(RELEASE_URL, opener=opener)
    tag = data.get("tag_name", "")
    page = data.get("html_url", "")
    if not isinstance(tag, str) or not tag.startswith("v") or not isinstance(page, str) or not page.startswith("https://github.com/ludufre/sd2snes/releases/tag/"):
        raise ValueError("Metadados da versão inesperados")
    for asset in data.get("assets", []):
        if asset.get("name") == f"sd2snes_firmware_{tag}.zip":
            archive = asset.get("browser_download_url", "")
            digest = asset.get("digest", "")
            if (not isinstance(archive, str)
                    or archive != f"https://github.com/ludufre/sd2snes/releases/download/{tag}/sd2snes_firmware_{tag}.zip"
                    or not isinstance(digest, str) or not digest.startswith("sha256:")
                    or len(digest) != 71 or not all(c in "0123456789abcdef" for c in digest[7:])):
                raise ValueError("URL ou checksum do release inesperado")
            return Release(tag, page, archive, digest[7:])
    raise ValueError("Pacote completo e checksum não encontrados no release")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica lançamento pela internet DO NOTEBOOK, sem instalar firmware")
    parser.add_argument("--check", action="store_true", help="Consulta a API HTTPS oficial do GitHub")
    args = parser.parse_args()
    if not args.check:
        parser.error("Use --check para autorizar a consulta HTTPS (somente leitura)")
    try:
        release = latest_release()
    except (HTTPError, URLError, OSError, ValueError, TimeoutError) as exc:
        print(f"Não foi possível verificar a internet do notebook: {exc}", file=sys.stderr)
        return 1
    print(f"Notebook alcançou GitHub por HTTPS; firmware disponível: {release.version}")
    print(f"Página: {release.page}\nPacote: {release.archive}\nSHA-256 anunciado: {release.sha256}")
    print("NENHUM arquivo foi baixado ou instalado. O cartucho ainda NÃO recebeu internet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
