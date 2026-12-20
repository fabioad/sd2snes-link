#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
VERSION="0.27.0"
PBS_X86="${PBS_X86:-/tmp/pbsx/python}"
PBS_ARM="${PBS_ARM:-/tmp/pbsarm/python}"
PBS_TAG="${PBS_TAG:-20261215}"
PBS_REL="${PBS_REL:-cpython-3.12.16%2B20261215}"
WHEEL="${WEBSOCKETS_WHEEL:-/tmp/pipdl-mac/websockets-17.4-py3-none-any.whl}"
ensure_pbs() {
  local arch="$1" target="$2" tarfile="$3"
  if [ ! -x "$target/bin/python3.12" ]; then
    if [ ! -f "$tarfile" ]; then
      curl -fsSL -o "$tarfile" "https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/${PBS_REL}-${arch}-apple-darwin-install_only_stripped.tar.gz"
    fi
    rm -rf "$target"
    mkdir -p "$target"
    tar xzf "$tarfile" -C "$target" --strip-components=1
  fi
}
ensure_pbs x86_64 "$PBS_X86" /tmp/pbs-x86.tar.gz
ensure_pbs aarch64 "$PBS_ARM" /tmp/pbs-arm.tar.gz
if [ ! -f "$WHEEL" ]; then
  mkdir -p /tmp/pipdl-mac
  python3 -m pip download --no-deps --only-binary=:all: --platform universal2 \
    --python-version 3.12 --implementation cp --abi none websockets -d /tmp/pipdl-mac >/dev/null
  WHEEL="$(ls /tmp/pipdl-mac/websockets-*.whl | head -1)"
fi
[ -f build/librcheevos.dylib ] || { echo "build/librcheevos.dylib ausente" >&2; exit 1; }
[ -d vendor/qusb2snes/macos/QUsb2Snes.app ] || { echo "vendor/qusb2snes/macos/QUsb2Snes.app ausente" >&2; exit 1; }
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
APP="$STAGE/package/sd2snes-link-ubuntu.app"
RES="$APP/Contents/Resources"
mkdir -p "$APP/Contents/MacOS" "$RES/app/build" "$RES/app/site-packages" "$RES/app/certs" \
         "$RES/runtime-x86_64" "$RES/runtime-arm64" "$RES/qusb2snes"
cp packaging/macos/Info.plist "$APP/Contents/Info.plist"
cp packaging/macos/launcher.sh "$APP/Contents/MacOS/sd2snes-link-ubuntu"
chmod 755 "$APP/Contents/MacOS/sd2snes-link-ubuntu"
# Código Python do projeto
for f in *.py; do
  case "$f" in test_*.py) continue ;; esac
  cp "$f" "$RES/app/"
done
cp config.example.json packaging/config.release.json "$RES/app/"
mv "$RES/app/config.release.json" "$RES/app/config.json"
cp build/librcheevos.dylib "$RES/app/build/"
(cd "$STAGE" && unzip -q "$WHEEL" -d ws && mkdir -p "$APP/Contents/Resources/app/site-packages" && cp -a ws/websockets "$APP/Contents/Resources/app/site-packages/")
# Bundle de certificados para HTTPS no runtime standalone
CACERT="$PBS_X86/lib/python3.12/site-packages/pip/_vendor/certifi/cacert.pem"
if [ -f "$CACERT" ]; then cp "$CACERT" "$RES/app/certs/cacert.pem"; fi
# Runtimes Python portáteis (x86_64 e arm64), sem pip/includes/man para reduzir tamanho
for pair in "x86_64:$PBS_X86" "arm64:$PBS_ARM"; do
  arch="${pair%%:*}"; src="${pair#*:}"
  dst="$RES/runtime-$arch/python"
  cp -a "$src" "$dst"
  rm -rf "$dst/include" "$dst/share/man" "$dst/lib/python3.12/site-packages/pip" \
         "$dst/lib/python3.12/site-packages/pip-"* "$dst/bin/pip"* \
         "$dst/bin/idle3"* "$dst/bin/2to3"* "$dst/bin/pydoc3"* "$dst/bin/python3-config"*
done
cp -a vendor/qusb2snes/macos/QUsb2Snes.app "$RES/qusb2snes/QUsb2Snes.app"
cp MANUAL_INSTALACAO.md THIRD_PARTY_NOTICES.md "$STAGE/package/"
cp packaging/macos/Instalar.command "$STAGE/package/"
cp -a LICENSES "$STAGE/package/"
mkdir -p dist/macos
rm -rf dist/macos/sd2snes-link-ubuntu.app dist/macos/package
cp -a "$APP" dist/macos/sd2snes-link-ubuntu.app
cp -a "$STAGE/package" dist/macos/package
mkdir -p dist/packages
rm -f "dist/packages/sd2snes-link-ubuntu-${VERSION}-macOS.zip"
(cd dist/macos/package && zip -q -r -y "$ROOT/dist/packages/sd2snes-link-ubuntu-${VERSION}-macOS.zip" .)
ls -lh "dist/packages/sd2snes-link-ubuntu-${VERSION}-macOS.zip"
du -sh dist/macos/package
