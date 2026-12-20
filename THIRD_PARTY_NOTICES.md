# Avisos de terceiros

Este aplicativo inclui software de terceiros sem modificações:

- **QUsb2Snes v0.7.42** — Copyright Skarsnik e contribuidores.
  Licença GNU General Public License v3. Veja `LICENSES/QUsb2Snes-GPLv3.txt`.
  Código-fonte oficial: https://github.com/Skarsnik/QUsb2Snes
  Binários incluídos em `vendor/qusb2snes/` (Flatpak Linux, pasta Windows e
  QUsb2Snes.app macOS; o pacote Windows/macOS também traz o QFile2Snes).
  O pacote legado para Windows 7 inclui QUsb2Snes v0.7.23.3 (Qt 5.15) e o
  Visual C++ Runtime 2015-2019 app-local, além do pacote KB3118401 do Universal
  C Runtime.
- **rcheevos** — Copyright (c) 2018 RetroAchievements.org.
  Licença MIT. Veja `LICENSES/rcheevos-MIT.txt`.
  Código-fonte oficial: https://github.com/RetroAchievements/rcheevos
  As bibliotecas compiladas `build/librcheevos.so`, `build/librcheevos.dll` e
  `build/librcheevos.dylib` são usadas pelo módulo RetroAchievements.
- **Python** e bibliotecas padrão — PSF License; **Tcl/Tk** — Tcl/Tk License;
  **websockets** — BSD License. Empacotados apenas como dependências de execução
  nos binários gerados pelo PyInstaller / python-build-standalone.
