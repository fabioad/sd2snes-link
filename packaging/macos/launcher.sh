#!/bin/bash
set -u
CONTENTS="$(cd "$(dirname "$0")/.." && pwd)"
RES="$CONTENTS/Resources"
case "$(uname -m)" in
  arm64) RUNTIME="$RES/runtime-arm64" ;;
  *)     RUNTIME="$RES/runtime-x86_64" ;;
esac
PY="$RUNTIME/python/bin/python3"
if [ ! -x "$PY" ]; then
  echo "Runtime Python ausente: $PY" >&2
  exit 1
fi
export PYTHONPATH="$RES/app/site-packages${PYTHONPATH:+:$PYTHONPATH}"
export SSL_CERT_FILE="$RES/app/certs/cacert.pem"
export TCL_LIBRARY="$RUNTIME/python/lib/tcl9.0"
export TK_LIBRARY="$RUNTIME/python/lib/tk9.0"
if ! /usr/bin/nc -z 127.0.0.1 23074 >/dev/null 2>&1; then
  if [ -d "$RES/qusb2snes/QUsb2Snes.app" ]; then
    /usr/bin/open "$RES/qusb2snes/QUsb2Snes.app" >/dev/null 2>&1 || true
    sleep 2
  elif [ -d "/Applications/QUsb2Snes.app" ]; then
    /usr/bin/open "/Applications/QUsb2Snes.app" >/dev/null 2>&1 || true
    sleep 2
  fi
fi
exec "$PY" "$RES/app/app.py" "$@"
