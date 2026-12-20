#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
VERSION="0.27.0"
WINEPY="${WINEPY:-$HOME/.wine/drive_c/Python38/python.exe}"
WINEDEBUG="${WINEDEBUG:--all}"
STAGE="$(mktemp -d /tmp/sd2snes-win7-stage.XXXXXX)"
BUILD="$(mktemp -d /tmp/sd2snes-win7-build.XXXXXX)"
trap 'rm -rf "$STAGE" "$BUILD"' EXIT
cp packaging/config.release.json "$STAGE/config.json"
winpath() { printf 'Z:%s' "${1//\//\\}"; }
ROOTW="$(winpath "$ROOT")"
STAGEW="$(winpath "$STAGE")"
BUILDW="$(winpath "$BUILD")"
rm -rf "$BUILD/dist" "$BUILD/work" "$BUILD/spec"
WINEDEBUG="$WINEDEBUG" wine "$WINEPY" -m PyInstaller --noconfirm --clean --onefile --windowed \
  --name sd2snes-link \
  --add-data "$ROOTW\\build\\librcheevos.dll;build" \
  --add-data "$ROOTW\\config.example.json;." \
  --add-data "$STAGEW\\config.json;." \
  --hidden-import websockets --hidden-import websockets.sync.client \
  --distpath "$BUILDW\\dist" --workpath "$BUILDW\\work" --specpath "$BUILDW\\spec" \
  "$ROOTW\\app.py" >/tmp/sd2snes-win7-pyinstaller.log 2>&1 || { tail -60 /tmp/sd2snes-win7-pyinstaller.log; exit 1; }
mkdir -p dist/windows-win7
rm -rf "dist/windows-win7/sd2snes-link"
APP="dist/windows-win7/sd2snes-link"
mkdir -p "$APP/LICENSES"
cp "$BUILD/dist/sd2snes-link.exe" "$APP/"
cp -a vendor/qusb2snes/windows/QUsb2Snes-Win7 "$APP/QUsb2Snes"
# Universal CRT e Visual C++ Runtime app-local (também para o sd2snes-link.exe).
cp vendor/qusb2snes/windows/QUsb2Snes-Win7/api-ms-win-crt-*.dll "$APP/"
cp vendor/qusb2snes/windows/QUsb2Snes-Win7/ucrtbase.dll "$APP/"
cp MANUAL_INSTALACAO.md THIRD_PARTY_NOTICES.md "$APP/"
cp LICENSES/* "$APP/LICENSES/"
cp vendor/qusb2snes/LICENSE-GPLv3.txt vendor/qusb2snes/README.md "$APP/LICENSES/"
cp vendor/qusb2snes/windows/QUsb2Snes-Win7/Readme.txt "$APP/LEIA-ME-QUsb2Snes.txt"
mkdir -p "$APP/PREREQUISITOS"
cp packaging/windows/win7/Windows6.1-KB3118401-x64.msu "$APP/PREREQUISITOS/"
cp packaging/windows/win7/LEIA-ME-Windows7.txt "$APP/"
mkdir -p dist/packages
(cd dist/windows-win7 && rm -f "../packages/sd2snes-link-${VERSION}-Windows7-Portable.zip" && zip -q -r "../packages/sd2snes-link-${VERSION}-Windows7-Portable.zip" sd2snes-link)
NSIS="${MAKENSIS:-}"
if [ -z "$NSIS" ] && [ -x /tmp/nsisroot/usr/bin/makensis ]; then
  NSIS=/tmp/nsisroot/usr/bin/makensis
  export NSISDIR=/tmp/nsisroot/usr/share/nsis
elif [ -z "$NSIS" ]; then
  NSIS="$(command -v makensis || true)"
fi
if [ -n "$NSIS" ] && [ -x "$NSIS" ]; then
  "$NSIS" -V2 -DSTAGE_DIR="$ROOT/$APP" -DOUTFILE="$ROOT/dist/packages/sd2snes-link-${VERSION}-Windows7-Setup.exe" -DVERSION="$VERSION" packaging/windows/installer.nsi
else
  echo "makensis não encontrado; instalador NSIS não gerado" >&2
fi
ls -lh dist/packages/*Windows7*
