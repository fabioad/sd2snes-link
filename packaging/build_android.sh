#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
VERSION="0.27.0"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/Sdk}"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
STAGE="${ANDROID_BUILD_DIR:-/tmp/sd2snes-android-build}"
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -a packaging/android/. "$STAGE/"
PY="$STAGE/app/src/main/python"
mkdir -p "$PY" "$STAGE/app/src/main/assets"
for f in *.py; do
  case "$f" in test_*.py) continue ;; esac
  cp "$f" "$PY/"
done
cp config.example.json "$PY/"
cp packaging/config.release.json "$PY/config.json"
CACERT="/tmp/pbsx/lib/python3.12/site-packages/pip/_vendor/certifi/cacert.pem"
[ -f "$CACERT" ] || CACERT="/etc/ssl/certs/ca-certificates.crt"
cp "$CACERT" "$STAGE/app/src/main/assets/cacert.pem"
cd "$STAGE"
gradle --no-daemon assembleDebug
mkdir -p "$ROOT/dist/packages"
OUT="$ROOT/dist/packages/sd2snes-link-${VERSION}-Android.apk"
cp "$STAGE/app/build/outputs/apk/debug/app-debug.apk" "$OUT"
ls -lh "$OUT"
