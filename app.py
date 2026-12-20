"""Ubuntu desktop UI for the experimental USB Link bridge."""

from __future__ import annotations

import json
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk

from ubuntu_setup import network_name, validate
from virtual_wifi import SSID, run
from ra_backend import RAAccount
from bsx_backend import BSXBackend
from cloud_backend import CloudBackend
from paths import config_path, load_config
from qusb_manager import ensure_qusb2snes

ROOT = Path(__file__).resolve().parent


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("sd2snes+ Link — ponte USB")
        root.geometry("650x440")
        root.minsize(540, 360)
        self.events: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None
        self.state = tk.StringVar(value="Parado — nada foi enviado ao cartucho.")

        main = ttk.Frame(root, padding=16)
        main.pack(fill="both", expand=True)
        ttk.Label(main, text="Ponte sd2snes+ Link pelo USB", font=("Sans", 16, "bold")).pack(anchor="w")
        ttk.Label(main, text="Preserva o QUsb2Snes e o QFile2Snes; não abre /dev/ttyACM0.",
                  wraplength=600).pack(anchor="w", pady=(6, 8))
        ttk.Label(main, text="Recursos atuais: rede virtual no menu, consulta da versão estável "
                  "do firmware pelo GitHub, RetroAchievements (login, placar, lista e conquistas) e "
                  "Satellaview/GamesDB, nuvem (pareamento, backup e restauração), patches "
                  "e instalação de firmware usando a internet do notebook. Gravações no cartão "
                  "fazem backup local antes de sobrescrever e exigem write_to_cartridge=true. "
                  "Não é acesso IP geral no cartucho.",
                  wraplength=600, foreground="#a05200").pack(anchor="w", pady=(0, 12))
        try:
            initial_ssid = network_name(load_config())
        except (OSError, ValueError, TypeError):
            initial_ssid = SSID
        network_row = ttk.Frame(main)
        network_row.pack(fill="x", pady=(0, 10))
        ttk.Label(network_row, text="Nome da rede virtual:").pack(side="left")
        self.network_var = tk.StringVar(value=initial_ssid)
        ttk.Entry(network_row, textvariable=self.network_var, width=28).pack(side="left", padx=8)
        ttk.Label(network_row, text="até 32 caracteres ASCII", foreground="#666666").pack(side="left")
        ttk.Label(main, textvariable=self.state, wraplength=600).pack(anchor="w", pady=(0, 10))
        buttons = ttk.Frame(main)
        buttons.pack(fill="x")
        self.start_button = ttk.Button(buttons, text="Iniciar teste da ponte", command=self.start)
        self.start_button.pack(side="left", padx=(0, 8))
        self.stop_button = ttk.Button(buttons, text="Parar", command=self.stop, state="disabled")
        self.stop_button.pack(side="left")
        self.log = scrolledtext.ScrolledText(main, height=10, state="disabled", wrap="word")
        self.log.pack(fill="both", expand=True, pady=(14, 0))
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(100, self.drain)
        threading.Thread(
            target=lambda: self.events.put(("log", ensure_qusb2snes())), daemon=True
        ).start()

    def append(self, text: str):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def start(self):
        if self.worker is not None and self.worker.is_alive():
            return
        try:
            config = load_config()
            config["network_name"] = self.network_var.get()
            validate(config)
        except (OSError, ValueError, TypeError) as exc:
            messagebox.showerror("Configuração inválida", str(exc))
            return
        if not messagebox.askokcancel(
            "Ponte experimental",
            "Só inicie com o SNES no menu, não durante uma partida. Este programa grava "
            "respostas temporárias na RAM do cartucho e usa o acesso USB já aberto pelo "
            "QUsb2Snes. RetroAchievements, Satellaview, nuvem, patches e firmware usam a internet "
            "do notebook. Gravações no cartão SD fazem backup local dos arquivos sobrescritos "
            "quando write_to_cartridge=true. Continuar?",
        ):
            return
        self.stop_event = threading.Event()
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.state.set("Iniciando — serviços online executados pelo notebook, não pelo cartucho.")
        self.worker = threading.Thread(target=self._work, args=(config,), daemon=True)
        self.worker.start()

    def _work(self, config: dict):
        # Never redirect global stdout/stderr from a worker; only this UI uses the queue.
        try:
            features = config.get("online_features", {})
            account = RAAccount(bool(features.get("retroachievements", False)))
            bsx = BSXBackend(bool(features.get("satellaview", False)))
            cloud = CloudBackend(bool(features.get("cloud_saves", False)),
                                 bool(features.get("downloads", False)))
            run(config["qusb2snes_url"], None, network_name(config), 0.5, self.stop_event,
                log=lambda text: self.events.put(("log", text)),
                account=account, hardcore=False, bsx=bsx, cloud=cloud,
                write_to_cartridge=bool(config.get("write_to_cartridge", False)))
        except Exception as exc:
            self.events.put(("error", str(exc)))
        finally:
            self.events.put(("stopped", ""))

    def drain(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "log":
                    self.append(value)
                    if value.startswith("Ponte USB experimental ativa:"):
                        self.state.set("Ponte ativa — rede virtual, atualizações e RetroAchievements pelo notebook.")
                elif kind == "error":
                    self.append("Erro: " + value)
                    self.state.set("Falha: " + value)
                elif kind == "stopped":
                    self.start_button.configure(state="normal")
                    self.stop_button.configure(state="disabled")
                    if not self.state.get().startswith("Falha"):
                        self.state.set("Parado — conexão com o QUsb2Snes encerrada.")
        except queue.Empty:
            pass
        self.root.after(100, self.drain)

    def stop(self):
        self.stop_button.configure(state="disabled")
        self.state.set("Parando… aguarde a liberação da conexão.")
        self.stop_event.set()

    def close(self):
        if self.worker is not None and self.worker.is_alive():
            self.stop()
            self.root.after(100, self._close_when_stopped)
        else:
            self.root.destroy()

    def _close_when_stopped(self):
        if self.worker is not None and self.worker.is_alive():
            self.root.after(100, self._close_when_stopped)
        else:
            self.root.destroy()


def main():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"Sem ambiente gráfico: {exc}", file=sys.stderr)
        return 1
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
