#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
VERSION="0.27.0"
WINEPY="${WINEPY:-$HOME/.wine/drive_c/Python312/python.exe}"
WINEDEBUG="${WINEDEBUG:--all}"
STAGE="$(mktemp -d /tmp/sd2snes-win-stage.XXXXXX)"
BUILD="$(mktemp -d /tmp/sd2snes-win-build.XXXXXX)"
trap 'rm -rf "$STAGE" "$BUILD"' EXIT
cp packaging/config.release.json "$STAGE/config.json"
# Converte caminhos POSIX para a unidade Z: do Wine.
winpath() { printf 'Z:%s' "${1//\//\\}"; }
ROOTW="$(winpath "$ROOT")"
STAGEW="$(winpath "$STAGE")"
BUILDW="$(winpath "$BUILD")"
rm -rf "$BUILD/dist" "$BUILD/work" "$BUILD/spec"
WINEDEBUG="$WINEDEBUG" wine "$WINEPY" -m PyInstaller --noconfirm --clean --onefile --windowed \
  --name sd2snes-link-ubuntu \
  --add-data "$ROOTW\\build\\librcheevos.dll;build" \
  --add-data "$ROOTW\\config.example.json;." \
  --add-data "$STAGEW\\config.json;." \
  --hidden-import websockets --hidden-import websockets.sync.client \
  --distpath "$BUILDW\\dist" --workpath "$BUILDW\\work" --specpath "$BUILDW\\spec" \
  "$ROOTW\\app.py" >/tmp/sd2snes-win-pyinstaller.log 2>&1 || { tail -40 /tmp/sd2snes-win-pyinstaller.log; exit 1; }
mkdir -p dist/windows
rm -rf "dist/windows/sd2snes-link-ubuntu"
APP="dist/windows/sd2snes-link-ubuntu"
mkdir -p "$APP/LICENSES"
cp "$BUILD/dist/sd2snes-link-ubuntu.exe" "$APP/"
cp -a vendor/qusb2snes/windows/QUsb2Snes "$APP/QUsb2Snes"
cp MANUAL_INSTALACAO.md THIRD_PARTY_NOTICES.md "$APP/"
cp LICENSES/* "$APP/LICENSES/"
cp vendor/qusb2snes/LICENSE-GPLv3.txt vendor/qusb2snes/README.md "$APP/LICENSES/"
cp vendor/qusb2snes/windows/QUsb2Snes/Readme.txt "$APP/LEIA-ME-QUsb2Snes.txt"
mkdir -p dist/packages
(cd dist/windows && rm -f "../packages/sd2snes-link-ubuntu-${VERSION}-Windows-Portable.zip" && zip -q -r "../packages/sd2snes-link-ubuntu-${VERSION}-Windows-Portable.zip" sd2snes-link-ubuntu)
NSIS="${MAKENSIS:-}"
if [ -z "$NSIS" ] && [ -x /tmp/nsisroot/usr/bin/makensis ]; then
  NSIS=/tmp/nsisroot/usr/bin/makensis
  export NSISDIR=/tmp/nsisroot/usr/share/nsis
elif [ -z "$NSIS" ]; then
  NSIS="$(command -v makensis || true)"
fi
if [ -n "$NSIS" ] && [ -x "$NSIS" ]; then
  "$NSIS" -V2 -DSTAGE_DIR="$ROOT/$APP" -DOUTFILE="$ROOT/dist/packages/sd2snes-link-ubuntu-${VERSION}-Windows-Setup.exe" -DVERSION="$VERSION" packaging/windows/installer.nsi
else
  echo "makensis não encontrado; instalador NSIS não gerado" >&2
fi
ls -lh dist/packages/*Windows*
