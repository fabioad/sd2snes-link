# Manual de instalação — sd2snes+ Link Bridge 0.27.0

Aplicativo de desktop para Linux (pacotes `.deb`/`.rpm`), Windows e macOS que
substitui o dongle ESP32-S3 nas funções online do SD2SNES/FXPAK Pro (sd2snes+
3.0.1): rede virtual no menu, RetroAchievements, Satellaview/GamesDB, nuvem de
saves, patches e instalação de firmware.

O aplicativo **não** é um acesso à internet IP genérico para o cartucho e **não**
altera rede, NAT, autostart, udev ou portas do seu sistema. Ele usa a internet do
computador para responder ao protocolo do menu e fala com o cartucho somente
através da API local do QUsb2Snes em `ws://127.0.0.1:23074`.

## 1. Preciso do QUsb2Snes? E do QFile2Snes?

**Sim, o QUsb2Snes é obrigatório.** Ele é o único programa que pode abrir a
porta USB/serial do cartucho (`/dev/ttyACM0` no Linux, porta COM no Windows e
dispositivo USB serial no macOS) e expor a API local usada por este aplicativo.

- **QUsb2Snes** — obrigatório. Deve estar aberto, com o dispositivo **SD2Snes**
  habilitado no assistente/configuração dele. O aplicativo empacotado tenta
  abrir automaticamente o QUsb2Snes incluído ao iniciar; se ele já estiver
  rodando na porta `23074`, nada é reiniciado.
- **QFile2Snes** — opcional. Continua sendo o gerenciador de arquivos para
  transferências manuais pelo USB. O QUsb2Snes incluído no Windows e no macOS já
  traz o QFile2Snes junto; no Linux ele pode ser instalado separadamente se você
  quiser continuar usando as transferências manuais.
- Não execute o antigo `usb2snes.exe` junto com o QUsb2Snes, e não abra
  `/dev/ttyACM0` em outro programa enquanto a ponte estiver ativa.

O QUsb2Snes oficial **v0.7.42** está incluído nos pacotes e no diretório
`vendor/qusb2snes/` do repositório Git:

- Linux: `QUsb2Snes-v0.7.42-x86_64.flatpak`
- Windows: pasta `QUsb2Snes/` com `QUsb2Snes.exe`
- macOS: `QUsb2Snes.app`

O QUsb2Snes é software GPLv3 de Skarsnik (https://github.com/Skarsnik/QUsb2Snes)
e foi incluído sem modificações.

## 2. Antes de instalar (importante para o cartão SD)

1. Faça uma cópia de segurança do cartão SD do SD2SNES/FXPAK Pro. O aplicativo
   faz backup automático local dos arquivos que sobrescreve em
   `backups/sd-*` ou `backups/fw-*` dentro do diretório de dados do usuário,
   mas isso não substitui um backup completo do cartão.
2. Use o firmware de cartucho **sd2snes+ 3.0.1** (https://sd2snes.ludufre.com/).
3. Os pacotes vêm com `write_to_cartridge: true` para que nuvem, patches,
   restauração e instalação de firmware funcionem. Se quiser bloquear qualquer
   gravação no cartão, edite o `config.json` do usuário e mude para `false`.
   O projeto no Git mantém `config.example.json` com `false` como opt-in.

## 3. Linux — `.deb` (Ubuntu/Debian/Mint) e `.rpm` (Fedora/RHEL/openSUSE)

Pacotes gerados:

- `sd2snes-link_0.27.0_amd64.deb`
- `sd2snes-link-0.27.0-1.x86_64.rpm`

Instalação do `.deb`:

```bash
sudo apt install ./sd2snes-link_0.27.0_amd64.deb
```

Instalação do `.rpm`:

```bash
sudo dnf install ./sd2snes-link-0.27.0-1.x86_64.rpm
# ou: sudo rpm -Uvh ./sd2snes-link-0.27.0-1.x86_64.rpm
```

O que é instalado:

- `/usr/bin/sd2snes-link` — atalho de linha de comando/menu
- `/usr/lib/sd2snes-link/` — aplicativo autocontido (Python + Tcl/Tk +
  `librcheevos.so`)
- `/usr/share/applications/sd2snes-link.desktop` — entrada no menu
- `/usr/share/sd2snes-link/qusb2snes/QUsb2Snes-v0.7.42-x86_64.flatpak`
- `/usr/share/doc/sd2snes-link/` — este manual e avisos de terceiros

### QUsb2Snes no Linux

Se você já tem o QUsb2Snes instalado (`flatpak info fr.nyo.QUsb2Snes`), o
aplicativo o inicia automaticamente. Em uma instalação nova, instale o Flatpak
incluído (é necessário ter o Flatpak e o runtime KDE indicado pelo próprio
Flatpak, baixado do Flathub):

```bash
flatpak install --user /usr/share/sd2snes-link/qusb2snes/QUsb2Snes-v0.7.42-x86_64.flatpak
flatpak run fr.nyo.QUsb2Snes
```

No primeiro uso do QUsb2Snes, conclua o assistente escolhendo o dispositivo
**SD2Snes**. Se o seu usuário ainda não tem permissão na porta serial, adicione-o
ao grupo `dialout` (o aplicativo não altera grupos/udev automaticamente):

```bash
sudo usermod -aG dialout "$USER"
# saia da sessão e entre novamente para valer
```

### Executar no Linux

Abra **sd2snes+ Link (Ubuntu)** no menu de aplicativos ou rode:

```bash
sd2snes-link
```

Na janela, clique em **Iniciar teste da ponte** e confirme o aviso. Se o
QUsb2Snes ainda não estiver ativo, o aplicativo tenta abri-lo e mostra o estado
no log. Se aparecer erro de conexão, verifique se o QUsb2Snes está conectado ao
cartucho e se `ws://127.0.0.1:23074` está ativo.

Diretório de dados no Linux:

- Configuração: `~/.config/sd2snes-link/config.json`
- Backups locais: `~/.config/sd2snes-link/backups/`
- Conta nuvem: `~/.config/sd2snes-link/cloud_account.json` (modo 600)
- Conta RetroAchievements: `~/.config/sd2snes-link/ra_account.json`
- Estado Satellaview: `~/.config/sd2snes-link/bsx_state.json`
- Sincronização nuvem: `~/.config/sd2snes-link/cloud_sync.json`

## 4. Windows (10/11 64-bit)

Pacotes gerados:

- `sd2snes-link-0.27.0-Windows-Setup.exe` — instalador gráfico
- `sd2snes-link-0.27.0-Windows-Portable.zip` — versão portátil
- `sd2snes-link-0.27.0-Windows7-Setup.exe` — instalador para Windows 7 SP1 64 bits
- `sd2snes-link-0.27.0-Windows7-Portable.zip` — portátil para Windows 7 SP1 64 bits

Instalação:

1. Execute `sd2snes-link-0.27.0-Windows-Setup.exe` (instala em
   `%LOCALAPPDATA%\Programs\sd2snes-link`, sem exigir administrador) e
   abra o atalho criado no Menu Iniciar/Área de Trabalho.
   Como o executável não é assinado digitalmente, o SmartScreen pode mostrar um
   aviso: clique em **Mais informações → Executar assim mesmo**.
2. Na versão portátil, extraia o `.zip` e execute
   `sd2snes-link.exe`. Mantenha a pasta `QUsb2Snes` ao lado do
   executável; o aplicativo inicia `QUsb2Snes\QUsb2Snes.exe` automaticamente se
   ele ainda não estiver rodando.
3. No primeiro uso do QUsb2Snes, conclua o assistente escolhendo **SD2Snes**.
   Se o Windows não reconhecer o cartucho, verifique o Gerenciador de
   Dispositivos/porta COM e as instruções de driver do projeto QUsb2Snes. O
   QUsb2Snes precisa estar conectado ao cartucho antes de iniciar a ponte.
4. Opcionalmente execute `QUsb2Snes\apps\QFile2Snes\QFile2Snes.exe` para
   transferências manuais de arquivos.

Diretório de dados no Windows:

- Configuração e backups: `%APPDATA%\sd2snes-link\`
  (normalmente `C:\Users\<Usuário>\AppData\Roaming\sd2snes-link\`)
- Inclui `config.json`, `backups\`, `cloud_account.json`, `ra_account.json`,
  `bsx_state.json` e `cloud_sync.json`.

## 4.1 Windows 7 SP1 (64 bits)

Pacotes gerados:

- `sd2snes-link-0.27.0-Windows7-Setup.exe` — instalador gráfico
- `sd2snes-link-0.27.0-Windows7-Portable.zip` — versão portátil

Esta variante é compilada com Python 3.8.10, PyInstaller 5.13.2 e
QUsb2Snes 0.7.23.3 (Qt 5.15). Requer Windows 7 SP1 de 64 bits e o Universal
C Runtime (KB2999226). O pacote já inclui o `ucrtbase.dll`, os
`api-ms-win-crt-*.dll` e as DLLs do Visual C++ Runtime app-local; se mesmo assim
faltar `api-ms-win-crt-runtime-l1-1-0.dll`, execute como administrador o pacote
incluído em `PREREQUISITOS\Windows6.1-KB3118401-x64.msu`.
Use somente com o SNES no menu e faça backup do cartão SD antes de gravar.

## 5. macOS (Intel e Apple Silicon, macOS 11+)

Pacote gerado:

- `sd2snes-link-0.27.0-macOS.zip`

O `.zip` contém `sd2snes-link.app`, `Instalar.command` e o QUsb2Snes
incluído dentro do app (também disponível em `vendor/qusb2snes/macos/`).

Instalação:

1. Extraia o `.zip` (duplo clique no Finder).
2. Dê duplo clique em `Instalar.command`. Ele copia o aplicativo para
   `/Applications`, remove o atributo de quarentena e abre o app. Se preferir,
   arraste `sd2snes-link.app` para **Aplicativos** manualmente.
   Como o app não é assinado/notarizado, na primeira abertura use
   **clique com o botão direito → Abrir** (ou execute
   `xattr -dr com.apple.quarantine /Applications/sd2snes-link.app`).
3. O aplicativo abre o `QUsb2Snes.app` incluído automaticamente (ou o que
   estiver em `/Applications`). No primeiro uso do QUsb2Snes, conclua o
   assistente escolhendo **SD2Snes** e permita o acesso ao dispositivo USB/serial
   se o macOS solicitar.
4. Opcionalmente use o `QFile2Snes` que vem dentro do `QUsb2Snes.app`
   (`Contents/MacOS/QFile2Snes`) para transferências manuais.

O pacote é universal: contém runtime Python x86_64 e arm64, e a biblioteca
`librcheevos.dylib` universal (x86_64 + arm64). O macOS pode pedir permissão de
rede local na primeira execução — permita para o aplicativo e para o QUsb2Snes.

Diretório de dados no macOS:

- Configuração e backups: `~/Library/Application Support/sd2snes-link/`
- Inclui `config.json`, `backups/`, `cloud_account.json`, `ra_account.json`,
  `bsx_state.json` e `cloud_sync.json`.

## 5.1 Android (USB OTG)

Pacote gerado:

- `sd2snes-link-0.27.0-Android.apk`

Instale o APK (Android 7.0+ com suporte a USB OTG) e conecte o SD2SNES/FXPAK Pro
por um cabo USB OTG. Ao tocar em **Iniciar ponte**, autorize o acesso ao
dispositivo USB. O aplicativo inicia internamente um servidor local compatível
com o QUsb2Snes sobre a porta serial do cartucho, portanto não é preciso instalar
o QUsb2Snes no telefone. Use somente com o SNES no menu e com backup do cartão
SD antes de qualquer gravação. O campo **Nome da rede** define a rede virtual
exibida no menu Wi-Fi.

## 6. Primeiro uso e recursos

Com o cartucho no menu do SD2SNES/FXPAK Pro (não durante uma partida):

1. Abra o QUsb2Snes e confirme que o dispositivo SD2Snes aparece conectado.
2. Abra o `sd2snes-link` e clique em **Iniciar teste da ponte**.
3. No menu do cartucho, use as telas normalmente:
   - **Wi-Fi**: rede virtual com nome definido em `network_name` no `config.json`
     (padrão `sd2snes-link`, até 32 caracteres ASCII) ou no campo **Nome da rede
     virtual** da janela (não é internet IP real; o cartucho continua sem IP geral).
   - **RetroAchievements**: login/logout, placar, jogo atual, lista e conquistas
     em jogo (`librcheevos` avalia os frames; login fica no computador).
   - **Satellaview**: transmissões e agenda da GamesDB; escolha de fonte e
     velocidade; cópia local no cartão permanece desligada.
   - **Nuvem**: pareamento por código na página de dispositivos da conta,
     backup/restauração/exclusão de saves e estados, índice `CLOUDIDX`.
   - **Patches**: lista, imagem e instalação adjacente à ROM com verificação
     SHA-256 e backup do arquivo antigo.
   - **Atualizações de firmware**: consulta/instala o zip oficial estável do
     GitHub com verificação SHA-256, backup em `backups/fw-*` e
     `firmware.img` gravado por último.

O `config.json` empacotado já vem com todos os recursos ligados e
`write_to_cartridge: true`. Se algo precisar ser desligado, edite o arquivo no
diretório de dados do seu sistema. O campo `start_automatically` permanece
sempre `false`; o aplicativo nunca se registra para iniciar sozinho.

### Validações e limites conhecidos

- A rede virtual aparece no menu, mas não fornece acesso IP genérico ao
  cartucho nem altera a rede do computador.
- Pareamento real da nuvem, rotas `/backup*` e restauração/upload de saves só
  podem ser confirmados com uma conta pareada; a listagem de patches, imagens e
  downloads e as transmissões Satellaview foram verificadas contra a API
  pública.
- Instalação de firmware, restauração de save e instalação de patches gravam no
  cartão SD e devem ser testadas com backup completo do cartão.
- Cancelar `PATCH_GET`/`CLOUD_GET` durante um trabalho síncrono em andamento não
  interrompe o meio da operação.
- A cópia local de transmissão Satellaview em `/sd2snes/bsx/` está desligada.
- Os binários do Windows/macOS/Linux não são assinados digitalmente.

## 7. Solução de problemas

- **“QUsb2Snes não está ativo” / falha ao conectar**: abra o QUsb2Snes
  manualmente, conclua o assistente escolhendo SD2Snes, confirme o dispositivo
  conectado e tente novamente. No Linux verifique `flatpak run fr.nyo.QUsb2Snes`
  e o grupo `dialout`; no Windows veja a porta COM no Gerenciador de
  Dispositivos; no macOS permita o acessório USB/serial.
- **Menu mostra “Link antigo”**: confirme o firmware 3.0.1 e que a ponte está
  ativa com versão de host 0.27.0.
- **Gravações no cartão SD recusadas**: confirme `write_to_cartridge: true` em
  `config.json` e reinicie a ponte.
- **Antes de qualquer gravação**: faça backup do cartão SD. Os backups
  automáticos ficam em `backups/` no diretório de dados do usuário.

## 8. Repositório Git e compilação

O diretório `sd2snes-link-git/` contém o código-fonte, testes, scripts de
empacotamento, manual, bibliotecas `librcheevos` pré-compiladas e o QUsb2Snes
incluído em `vendor/qusb2snes/`. Para enviar ao GitHub/GitLab:

```bash
cd sd2snes-link-git
git init -b main
git add .
git commit -m "sd2snes+ Link Bridge 0.27.0"
git remote add origin <URL-DO-SEU-REPOSITORIO>
git push -u origin main
```

Scripts de build (a partir da raiz do projeto/repositório):

```bash
# Linux: gera dist/linux + .deb e .rpm em dist/packages/
bash packaging/build_linux.sh
bash packaging/make_linux_packages.sh

# Windows (via Wine com Python/PyInstaller instalado no Wine)
bash packaging/build_windows.sh

# macOS (bundle universal com runtimes Python x86_64/arm64 e QUsb2Snes)
bash packaging/build_macos.sh
```
