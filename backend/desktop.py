"""Masaüstü başlatıcı: FastAPI sunucusunu arka planda çalıştırır ve pywebview
penceresinde derlenmiş frontend'i açar.

Kullanım:  python desktop.py
"""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
from pathlib import Path

import uvicorn
import webview

from main import FRONTEND_DIST, app

HOST = "127.0.0.1"
PREFERRED_PORT = int(os.getenv("NOTES_PORT", "8765"))


def _storage_path() -> Path:
    """Tarayıcı deposu (localStorage) için platforma uygun kalıcı klasör."""
    if sys.platform == "win32":
        base = Path(os.getenv("LOCALAPPDATA", "~/AppData/Local")).expanduser()
    elif sys.platform == "darwin":
        base = Path("~/Library/Application Support").expanduser()
    else:
        base = Path(os.getenv("XDG_DATA_HOME", "~/.local/share")).expanduser()
    return base / "notepad-localai"


STORAGE_PATH = _storage_path()


def find_free_port(preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((HOST, preferred))
            return preferred
        except OSError:
            sock.bind((HOST, 0))
            return sock.getsockname()[1]


class DesktopApi:
    """Frontend'den `window.pywebview.api.*` ile çağrılan fonksiyonlar."""

    def select_folder(self) -> str | None:
        if not webview.windows:
            return None
        window = webview.windows[0]
        file_dialog = getattr(webview, "FileDialog", None)  # pywebview >= 5
        dialog_type = file_dialog.FOLDER if file_dialog else webview.FOLDER_DIALOG
        result = window.create_file_dialog(dialog_type)
        if not result:
            return None
        if isinstance(result, (list, tuple)):
            return str(result[0])
        return str(result)


def start_server(port: int) -> uvicorn.Server:
    config = uvicorn.Config(app, host=HOST, port=port, log_level="info")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.monotonic() + 15
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            sys.exit("Sunucu başlatılamadı.")
        time.sleep(0.05)
    return server


def main() -> None:
    if not FRONTEND_DIST.is_dir():
        sys.exit(
            "Frontend derlenmemiş: önce `cd frontend && npm install && npm run build` çalıştırın."
        )

    port = find_free_port(PREFERRED_PORT)
    server = start_server(port)

    webview.create_window(
        "Yerel AI Not Düzenleyici",
        f"http://{HOST}:{port}/",
        js_api=DesktopApi(),
        width=1280,
        height=820,
        min_size=(900, 600),
    )
    try:
        # private_mode=False: localStorage kalıcı olsun (son klasör, model, eşik).
        webview.start(
            gui=os.getenv("PYWEBVIEW_GUI") or None,
            private_mode=False,
            storage_path=str(STORAGE_PATH),
        )
    finally:
        server.should_exit = True


if __name__ == "__main__":
    main()
