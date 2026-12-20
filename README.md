# sd2snes+ Link Bridge — substituto do Link no computador

Aplicativo de desktop para **Linux (.deb/.rpm), Windows e macOS** que substitui o
dongle ESP32-S3 nas funções online do SD2SNES/FXPAK Pro. O QUsb2Snes v0.7.42 é
obrigatório e está incluído em `vendor/qusb2snes/` e nos pacotes; o QFile2Snes
continua opcional para transferências manuais. Veja o guia completo em
[`MANUAL_INSTALACAO.md`](MANUAL_INSTALACAO.md).

**Estado atual:** rede virtual no menu, consulta/instalação de firmware pelo GitHub,
RetroAchievements, Satellaview/GamesDB, conta/nuvem (pareamento, CLOUDIDX, backup,
restauração e exclusão) e patches de nuvem estão implementados e cobertos por testes
unitários. A cópia local de transmissão Satellaview no cartão
SD continua desligada; os demais recursos de downloads e firmware estão ativos.
O usuário validou o funcionamento em hardware/TV; pareamento real da nuvem com
conta, restauração, patches e instalação de firmware devem ser testados com backup
completo do cartão. Gravações no cartão SD real fazem backup automático local dos
arquivos que serão sobrescritos; ainda assim, recomenda-se fazer o backup do cartão
antes da primeira gravação. Pacotes gerados em `dist/packages/`:

- `sd2snes-link_0.27.0_amd64.deb`
- `sd2snes-link-0.27.0-1.x86_64.rpm`
- `sd2snes-link-0.27.0-Windows-Setup.exe`
- `sd2snes-link-0.27.0-Windows-Portable.zip`
- `sd2snes-link-0.27.0-Windows7-Setup.exe`
- `sd2snes-link-0.27.0-Windows7-Portable.zip`
- `sd2snes-link-0.27.0-macOS.zip`
- `sd2snes-link-0.27.0-Android.apk`
- `SHA256SUMS`

**Validação já relatada pelo usuário na TV:** a rede virtual apareceu no menu Wi-Fi. A tela de atualizações mostrou
`sd2snes 3.0.1 (atualizado)` e `Link v0.1 (não foi possível verificar)` com a
versão anterior do host; a resposta atual usa `0.27.0` para que o menu reconheça
os recursos de lista RetroAchievements (requisito 0.20+), LED, nuvem e QR code.
O aviso de versão do Link na tela de atualização continua sendo consequência de
não existir um atualizador de ESP32 neste aplicativo. Uma versão futura
disponível, instalação, persistência durante jogos e transferências simultâneas
com QFile2Snes ainda não foram validadas.

**Objetivo final:** substituto do sd2snes+ Link no computador, com os serviços
online correspondentes no protocolo USB. Isto não é uma placa Wi-Fi emulada nem
NAT do Ubuntu: o cartucho não expõe uma interface de rede IP. Cada recurso precisa
de código do lado do computador e de integração com o protocolo e os serviços do
projeto. O firmware do cartucho publicado em `ludufre/sd2snes` contém
`src/netblk.h`, `src/link_abi.h`, `snes/ralistm.a65` e `snes/ralist_core.i65`,
usados como referência de ABI; o firmware completo do ESP32-S3 do Link não está
publicado.

Esta versão usa o QUsb2Snes já em execução em `ws://127.0.0.1:23074` e **não abre**
`/dev/ttyACM0`. O QFile2Snes continua funcionando como antes. `linkprobe.py` lê apenas
os 512 bytes de NETBLK do cartucho sd2snes+ 3.0.1; não transfere arquivos, não altera
o cartão e não instala firmware.

## Preparação sem mexer no console

### Aplicativo gráfico (Linux, Windows e macOS)

Abra pelo menu de aplicativos **sd2snes+ Link (Ubuntu)** no Linux, pelo atalho do
instalador no Windows ou por `sd2snes-link.app` no macOS. No código-fonte
também é possível executar `python3 app.py`. Abrir a janela **não conecta nem grava**
no cartucho; o aplicativo tenta abrir o QUsb2Snes incluído se ele ainda não estiver
ativo. O botão *Iniciar teste da ponte* exige confirmação, opera apenas com o SNES
no menu e mostra os eventos. *Parar* ou fechar a janela termina a ponte; o QUsb2Snes
e o QFile2Snes continuam independentes. Não compartilha internet IP geral com o
SNES: os serviços online são executados pelo computador usando a internet do
notebook. Configuração e backups ficam no diretório de dados do usuário
(`~/.config/sd2snes-link` no Linux,
`%APPDATA%\sd2snes-link` no Windows e
`~/Library/Application Support/sd2snes-link` no macOS).

`config.json` prepara somente o lado do computador. Mantém o QUsb2Snes e o
QFile2Snes como estão, sem iniciar processo em segundo plano. Todos os cinco
recursos de `online_features` estão ligados; `config.example.json` mantém
`write_to_cartridge` como `false` para exigir opt-in explícito, enquanto os pacotes
gerados incluem `config.json` com `write_to_cartridge: true` (gravações sempre
precedidas de backup local dos arquivos existentes). `start_automatically`
continua `false`. `ubuntu_setup.py` valida a configuração sem conectar ao cartucho.

### Windows 7 SP1

O pacote `Windows7` usa Python 3.8.10, PyInstaller 5.13.2 e QUsb2Snes 0.7.23.3
(Qt 5.15), com suporte ao Windows 7 SP1 64 bits. Ele inclui o Universal C Runtime
(`ucrtbase.dll` e `api-ms-win-crt-*.dll`) e as DLLs do Visual C++ Runtime app-local,
além do pacote Microsoft KB3118401 em `PREREQUISITOS/` como alternativa de
instalação caso o sistema ainda não tenha o UCRT. Gere com
`bash packaging/build_windows7.sh` (requer Python 3.8 no Wine com PyInstaller
5.13.2 e websockets 12.0).

### Empacotamento e repositório Git

Os scripts em `packaging/` geram os pacotes para os três sistemas:

```bash
bash packaging/build_linux.sh
bash packaging/make_linux_packages.sh
bash packaging/build_windows.sh   # requer Wine com Python/PyInstaller
bash packaging/build_macos.sh     # bundle universal x86_64/arm64 com QUsb2Snes
```

O diretório pronto para envio ao Git é `../sd2snes-link-git/`, com código,
testes, scripts, manual, bibliotecas `librcheevos` e QUsb2Snes incluído em
`vendor/qusb2snes/` (Flatpak Linux, pasta Windows e app macOS).

### Rede virtual no menu Wi-Fi (opt-in, **sem internet IP geral**)

O menu Wi-Fi é uma interface para o host USB, não um rádio do cartucho. O script
`virtual_wifi.py` responde a STATUS, SCAN, CONNECT e FORGET via QUsb2Snes: a rede
aberta com o nome escolhido pelo usuário (`sd2snes-link` por padrão) aparece no
menu e a seleção pode mostrar um IP
**meramente ilustrativo**. O SNES não recebe interface IP, DNS, roteamento ou
conexão direta à internet. O script não configura hotspot ou NAT no NetworkManager.
As gravações são voláteis e limitadas aos blocos pertencentes ao host
(WIFI_BLK, área do host no NETBLK, RALIST/RALOOK e RA_SFX); nenhum arquivo do
cartão SD é alterado.

Inicie manualmente somente com o SNES no menu, nunca durante um jogo, com o
QUsb2Snes já em execução e após verificar o backup:

```bash
cd ~/sd2snes-link
python3 virtual_wifi.py --enable-experimental-ui
```

O nome da rede vem de `network_name` no `config.json` (padrão `sd2snes-link`, até
32 caracteres ASCII) e também pode ser alterado no campo **Nome da rede virtual** da
janela ou por `--ssid "Meu Nome"` na linha de comando. No SNES, abra *Menu principal ›
Link › Wi-Fi › Procurar redes* e selecione a rede exibida. Pare com Ctrl-C. Não há autostart; se não quiser tocar
no console agora, **não rode esse comando**. Ao sair, o firmware remove o estado
temporário do host após ficar sem comandos USB por um tempo; o QUsb2Snes continua
pronto para o QFile2Snes. Se outro Link estiver presente, o script recusa o teste.

### Android (USB OTG)

O APK `sd2snes-link-0.27.0-Android.apk` embute Python 3.12 (Chaquopy) e um servidor
WebSocket compatível com o QUsb2Snes em `127.0.0.1:23074`. O acesso ao cartucho é
feito diretamente pelo USB OTG do Android (CDC ACM), usando as mesmas operações
`DeviceList`, `Attach`, `GetAddress`, `PutAddress`, `GetFile`, `PutFile`, `List`,
`MakeDir` e `Remove` do QUsb2Snes — não é necessário instalar o QUsb2Snes no
telefone. O nome da rede virtual é configurável na tela inicial (padrão
`sd2snes-link`). O APK é gerado com `bash packaging/build_android.sh` e é assinado
com a chave de depuração; no Android é preciso autorizar o acesso USB ao SD2SNES.
O APK inclui `librcheevos.so` compilada para Android (`arm64-v8a` e `x86_64`),
usada pela avaliação de conquistas RetroAchievements durante os jogos.

### Firmware

*Link › Atualizações de firmware* gera `WIFI_OP_FW_STATUS`. O programa consulta a
versão estável mais recente pela API oficial HTTPS do GitHub no Ubuntu, verifica a
versão do cartucho (`normalize_cart_version`) e apresenta `AVAILABLE`/`IDLE` em
`WIFI_BLK`. O host/Link continua sem atualizador próprio (o programa Ubuntu não tem
imagem de ESP32).

`WIFI_OP_FW_INSTALL` com `WQ_FW_CART` baixa o zip oficial
`sd2snes_firmware_vX.Y.Z.zip`, confere o SHA-256, valida os caminhos internos,
extrai os arquivos de `sd2snes/` e os grava no cartão via QUsb2Snes `PutFile`,
respondendo `BUSY` com estado/porcentagem/tick/arquivo e depois `OK` ou `FAIL` com
o código de erro. Antes de gravar, cada arquivo existente que será substituído é
copiado para `backups/fw-<data>/` com `manifest.json`; `firmware.img` é gravado por
último. O cartão precisa estar com `write_to_cartridge: true` no `config.json`.
`WQ_FW_HOST` e `FW_CHAN` ainda não têm imagem/host próprios e respondem FAIL; o
canal estável do GitHub é usado. A instalação de firmware ainda não foi validada
no hardware.

### RetroAchievements

A configuração `online_features.retroachievements` liga o módulo. *Link ›
RetroAchievements › Conta* usa `RA_STATUS`, `RA_LOGIN` e `RA_LOGOUT`:

- `RA_STATUS` e `RA_LOGOUT` respondem OK imediatamente; o estado e o nome da conta
  são publicados nos campos `'R'` do WIFI_BLK. `RA_LOGIN` responde BUSY primeiro,
  apaga a senha do bloco WIFI_BLK antes de marcar o estado e depois responde OK,
  RA_DENIED, RA_OFF, RA_NET, HOSTBUSY ou FAIL conforme o resultado.
- O login usa HTTPS `dorequest.php?r=login2` da RetroAchievements com
  User-Agent identificável. Usuário, nome de exibição e token ficam somente no
  notebook em `ra_account.json` (permissão 600); a senha não é gravada. Um cache
  local `ra_cache.json` guarda hashes/jogos/conjuntos já consultados.
- A resposta ao menu segue o ABI `netblk.h`: `+52 'R'`, estado em `+53`, nome em
  `+54[33]`, modo em `+87`; a área do host marca `NB_HS_F_RA` apenas quando a
  conta está conectada de fato (e `NB_HS_F_HC` em modo hardcore). A flag
  `NB_HS_F_INET` não é marcada para não fingir estação IP no cartucho.

Na tela de informações do jogo, `WIFI_OP_RA_GAME` responde BUSY com ticks e depois
OK ou NONE, com a linha `RA x/y  p/t` (ou `Start: ...` quando a lista é publicada)
e as 8 letras do CRC. O host lê `GIFILE` para obter o caminho da ROM quando o CRC
confere, calcula o hash MD5 SNES pela regra do `rcheevos` (sem o cabeçalho de
copiador de 512 bytes quando presente), consulta o jogo no GameDB/RetroAchievements
e escreve `RALOOK` (`$EE0000`, fonte 2, chave CRC32) antes da resposta final, com
o magic `'RL'` zerado primeiro e gravado por último. Sem conta conectada, rede ou
conjunto, a linha não é exibida e o cabeçalho de `RALOOK` leva o status adequado.

Durante um jogo (`NETBLK` em modo game, com `NB_GF_HC`/`NB_GF_RA_OFF`/capacidades
respeitados), o host lê a ROM pelo QUsb2Snes (`GetFile`), inicia uma sessão RA
(`startsession`, com fallback para `unlocks`), carrega as definições no runtime
compilado `build/librcheevos.so`, lê a memória do SNES por `GetAddress` e avalia
os frames. Desbloqueios são enviados por `awardachievement`, publicados em
`RALIST` (`$DE0000`, fonte 1, com estado, pontos, progresso medido e título), e
pedem o som em `RA_SFX` (`$FF43F8`) quando a firmware anuncia `NB_CAP_RA_SFX`.
A lista também é reescrita quando o menu interno incrementa `RL_REQ`. O modo
hardcore é decidido pela firmware (`NB_GF_HARDCORE`, configurável também com
`--hardcore` na linha de comando); o padrão é softcore.

**Importante:** o login real, a avaliação em jogos e o desbloqueio no servidor
ainda não foram validados com uma conta real na TV. Os testes unitários usam um
cartucho simulado, um servidor HTTP simulado e o runtime local `librcheevos.so`.
Se o menu mostrar “Link antigo” ou não mostrar a linha/lista, verifique primeiro
se a versão do host na área do NETBLK é `0.27.0` (o menu exige 0.20+ para listas
de RetroAchievements).

### Satellaview e GamesDB

O módulo `bsx_backend.py` usa a API pública da GamesDB em
`https://sd2snes.ludufre.com/api/bsx/` e responde às operações do menu descritas
em `netblk.h` (host 0.18.0+):

- `WIFI_OP_BSX_STATUS`: lista as transmissões públicas atuais
  (`/api/bsx/transmissions`), com no máximo 8 entradas, marca a transmissão
  padrão e as que estão no ar, mantém a escolha persistida em `bsx_state.json` e
  atualiza a lista no máximo uma vez a cada 30 s. Também escreve o texto da linha
  de velocidade em `LINKTXT` (`0xFF4580`) antes da resposta.
- `WIFI_OP_BSX_SET`: aceita a escolha de fonte (índice da lista ou o cartão
  `/sd2snes/bsx/`), valida a geração da lista (respondendo `WIFI_ST_BSX_STALE` se
  ela mudou), e guarda a velocidade `Fast`/`Original`. A cópia local no cartão SD
  ainda não é feita (exige backup do SD antes de qualquer gravação); pedir
  `WQ_BSX_SET_KEEP=1` responde `FAIL` e mantém a cópia desligada.
- `WIFI_OP_BSX_SCHED`: busca a agenda de hoje da transmissão escolhida em
  `/api/bsx/<slug>/schedule`, achata as pastas e programas, ordena por horário,
  converte os horários para BCD no fuso local do notebook, marca `ONAIR`/`ALLDAY`
  e pagina de 4 em 4 (até 32 entradas). A primeira página (`FETCH=1`) responde
  `BUSY` e depois `OK`; as demais usam a cópia em cache.
- A área do host marca `NB_HS_F_BSX` somente quando a fonte escolhida está
  realmente no ar. Quando a firmware avisa `NB_EV_BSX_LOAD`, o host reconhece a
  carga e grava o ack em `NETBLK+448+63`; se o bloco da transmissão anunciar uma
  URL de páginas, ele tenta baixá-las e gravá-las em `0x900000` antes do ack,
  dentro do limite de tempo da firmware. A distribuição real das páginas do
  Satellaview+ depende do formato publicado pela GamesDB quando houver transmissão
  no ar; sem dados de página, o `bsxpage.bin`/janela existente não é sobrescrito.
- A fonte “cartão” (`/sd2snes/bsx/`) é aceita como escolha offline; o firmware
  continua usando os arquivos do cartão. Não há gravação no cartão SD pelo host.

A GamesDB também é consultada pelo `WIFI_OP_RA_GAME` quando não há hash de ROM em
cache/GIFILE, apenas para diferenciar ROM desconhecida de falta de rede; a linha e
a lista de RetroAchievements vêm da API da RetroAchievements.

### Cloud account, cloud saves e patches

`cloud_backend.py` usa a API pública `https://sd2snes.ludufre.com/api/link-cloud/v1`:

- **Pareamento** (`WIFI_OP_PAIR` / `WIFI_OP_UNPAIR`): registra o dispositivo anônimo
  em `/device/register` (12 dígitos hex + `hw`), pede código em `/pair/start`,
  consulta `/pair/poll?poll_token=...` a cada ~2 s e guarda o token pareado e o nome
  da conta em `cloud_account.json` (modo 600). O código aparece no menu via
  `WQ_A_CLOUD_CODE`; a área do host marca `NB_HS_F_PAIRED` e o nome em
  `NB_HS_USER`.
- **CLOUDIDX** (`0xEC0000`): publica o índice de `/sd2snes/saves/` e
  `/sd2snes/states/` com FNV-1a dos caminhos (vetores do `netblk.h`), tamanho e
  data/hora FAT, magic `'CI'` gravado por último. Sem conta pareada o magic é
  zerado; pareado sem lista usa `CI_F_PARTIAL|CI_F_UNAVAIL`.
- **Backup** (`WIFI_OP_BACKUP` / eventos `save_written`): percorre saves, estados,
  cheats, patches e `config.yml` pelo `List`/`GetFile` do QUsb2Snes, envia arquivos
  novos/alterados com `PUT /backup/file?path=...` (com fallbacks de rota) e mantém
  um manifesto local de hashes em `cloud_sync.json`. O evento de save no jogo
  também dispara o envio do arquivo indicado em `NB_LASTSAVE`.
- **Restauração/versões** (`WIFI_OP_CLOUD_VERS`, `WIFI_OP_CLOUD_GET`,
  `WIFI_OP_CLOUD_VDEL`, `WIFI_OP_CLOUD_GDEL`): derivam os quatro caminhos de slot
  (`.srm`/`.01.srm`… ou `01.state`…`04.state`), montam `CLOUDVER` em `0xECA000`,
  baixam a cópia, comparam/com `SAME`, gravam o slot de destino via `PutFile` com
  backup local e marcam o arquivo como “restaurado, não reenviar” até ele mudar.
- **Patches de nuvem** (`WIFI_OP_PATCH_LIST`, `PATCH_PIC`, `PATCH_GET`): usam
  `/patches?crc=`, `/patches/image` (`fmt=cov`) e `/patches/download` +
  `/patches/file`; montam `PATCHLIST` em `0xED0000` (256 B por registro, até 255),
  `PATCHPIC` em `0xEC8000`, baixam cada arquivo IPS/BPS, conferem SHA-256 e gravam
  como `<pasta da ROM>/<nome sem extensão><sufixo>.<ips|bps>` com backup do antigo,
  verificando por leitura de volta. O token anônimo obtido em `/device/register`
  permite listar/imagens; patches ainda não preparados pela nuvem exigem conta
  pareada (o código mostra `WQ_PXF_R_PAIR`/pede pareamento).
- **LROOM** (`0xFF4640`): publica magic `'LR'`, versão, flags de pareamento e
  `LR_HCAPS` com `LR_HC_PATCHES|LR_HC_CLOUDVER|LR_HC_CLOUDDEL` para o menu oferecer
  as telas de patches e restauração.

Esses fluxos foram validados contra a API pública para listagem de patches, imagem
e download de manifesto/arquivo e para transmissões Satellaview; o pareamento real,
as rotas de backup/restauração com uma conta pareada e a gravação no cartão SD ainda
precisam ser testados na TV. Cancelamento de `PATCH_GET`/`CLOUD_GET` durante um
trabalho síncrono em andamento não interrompe o trabalho no meio (a implementação
atual processa o pedido até o fim).

### Backend HTTPS isolado (somente no Ubuntu)

`python3 internet_backend.py --check` consulta **apenas** os metadados da última
versão do sd2snes+ no GitHub via HTTPS. Não acessa o cartucho, não baixa firmware e
não o instala. É uma prova isolada de que o notebook alcança um serviço online;
**não demonstra** internet geral no SNES.

```bash
cd ~/sd2snes-link
python3 ubuntu_setup.py
python3 -m unittest -v
```

Nenhum serviço foi instalado ou ativado no login, nenhuma regra udev foi alterada,
nenhuma porta foi aberta e nenhum ajuste foi feito no compartilhamento de internet
do Ubuntu. `linkprobe.py`, ao contrário, lê o cartucho; **não o execute** se quiser
evitar até mesmo leituras durante uma partida.

## Próximos passos

1. Testar os pacotes `.deb`/`.rpm`, Windows e macOS em máquinas reais (os
   binários foram gerados e testados somente em Linux/Xvfb e Wine; o app macOS
   foi montado com runtimes oficiais x86_64/arm64 e `librcheevos.dylib` universal,
   mas não pôde ser executado neste Linux).
2. Validar na TV com uma conta real: login/logout, linha e lista RA, sessão em
   jogo, desbloqueio e som; Satellaview/GamesDB; pareamento da nuvem e rotas de
   backup/restauração com token pareado.
3. Testar cloud patches e instalação de firmware no cartão; conferir os backups
   locais em `backups/`.
4. Fazer o backup completo do cartão SD real antes de uso intensivo e implementar
   futuramente a cópia local Satellaview no SD.
