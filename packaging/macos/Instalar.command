#!/bin/bash
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HERE/sd2snes-link-ubuntu.app"
DEST="/Applications/sd2snes-link-ubuntu.app"
if [ ! -d "$APP" ]; then
  echo "sd2snes-link-ubuntu.app nao encontrado nesta pasta."
  read -r -p "Pressione Enter para fechar..."
  exit 1
fi
rm -rf "$DEST"
cp -R "$APP" "$DEST"
xattr -dr com.apple.quarantine "$DEST" 2>/dev/null || true
open "$DEST"
