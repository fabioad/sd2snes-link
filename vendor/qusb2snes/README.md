# QUsb2Snes incluído

Versão oficial: **v0.7.42** — https://github.com/Skarsnik/QUsb2Snes/releases/tag/v0.7.42

O QUsb2Snes é obrigatório: ele é o único processo que abre a porta USB/serial do
cartucho e expõe a API local `ws://127.0.0.1:23074` usada por este aplicativo.
O QFile2Snes continua opcional para transferências manuais.

- `linux/QUsb2Snes-v0.7.42-x86_64.flatpak` — instale com
  `flatpak install --user ./QUsb2Snes-v0.7.42-x86_64.flatpak` (requer o runtime
  Flatpak do KDE indicado pelo próprio Flatpak) e execute com
  `flatpak run fr.nyo.QUsb2Snes`.
- `windows/QUsb2Snes/QUsb2Snes.exe` — execute `QUsb2Snes.exe`; a pasta também
  inclui o `apps/QFile2Snes/QFile2Snes.exe` opcional.
- `macos/QUsb2Snes.app` — arraste para Aplicativos e abra; inclui o QFile2Snes
  opcional em `Contents/MacOS/QFile2Snes`.

Licença do QUsb2Snes: GPLv3 (veja `LICENSE-GPLv3.txt`). Os binários não foram
modificados.
