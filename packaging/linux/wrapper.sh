#!/bin/sh
# Inicia o aplicativo empacotado. O próprio app tenta abrir o QUsb2Snes incluído.
exec /usr/lib/sd2snes-link/sd2snes-link "$@"
