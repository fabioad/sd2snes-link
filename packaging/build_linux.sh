#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PYINSTALLER="${PYINSTALLER:-}"
if [ -z "$PYINSTALLER" ]; then
  if [ -x /tmp/buildvenv/bin/pyinstaller ]; then
    PYINSTALLER=/tmp/buildvenv/bin/pyinstaller
  else
    VENV="${SD2SNES_BUILD_VENV:-/tmp/sd2snes-link-buildvenv}"
    python3 -m venv "$VENV"
    "$VENV/bin/pip" install -q pyinstaller websockets
    PYINSTALLER="$VENV/bin/pyinstaller"
  fi
fi
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
cp packaging/config.release.json "$STAGE/config.json"
rm -rf dist/linux
mkdir -p dist/linux
"$PYINSTALLER" --noconfirm --clean --onedir --name sd2snes-link-ubuntu \
  --add-data "$ROOT/build/librcheevos.so:build" \
  --add-data "$ROOT/config.example.json:." \
  --add-data "$STAGE/config.json:." \
  --hidden-import websockets --hidden-import websockets.sync.client \
  --distpath "$ROOT/dist/linux" --workpath "$STAGE/work" --specpath "$STAGE/spec" \
  "$ROOT/app.py"
ls -lh dist/linux/sd2snes-link-ubuntu/sd2snes-link-ubuntu
du -sh dist/linux/sd2snes-link-ubuntu
