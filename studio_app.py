"""
Native Windows Desktop Application Entrypoint (`studio_app.py`).

Launches Documentary Studio in its own native Windows desktop window via `pywebview` (Edge WebView2),
backed by the local `aiohttp` pipeline engine in a background daemon thread—zero web browser tabs,
zero black terminal boxes when launched via `pythonw.exe` / `Launch_Studio.bat`, and clean shutdown on close.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import socket
import sys
import threading
import time
from pathlib import Path

from aiohttp import web

from pipeline.config import CREDENTIALS_DIR
from studio.server import build_web_app
from studio.supervisor import SUPERVISOR


def _ensure_gui_streams() -> None:
    """Redirect stdout/stderr to a log file when launched windowless under `pythonw.exe`."""
    if sys.stdout is None or sys.stderr is None:
        CREDENTIALS_DIR.mkdir(parents=True, exist_ok=True)
        log_f = open(CREDENTIALS_DIR / "desktop_app.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_f
        if sys.stderr is None:
            sys.stderr = log_f


def _is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.35)
        return sock.connect_ex((host, port)) == 0


def _run_server_in_thread(host: str, port: int) -> None:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    app = build_web_app()
    runner = web.AppRunner(app)
    loop.run_until_complete(runner.setup())
    site = web.TCPSite(runner, host, port)
    loop.run_until_complete(site.start())
    loop.run_forever()


def main() -> int:
    _ensure_gui_streams()

    parser = argparse.ArgumentParser(description="Documentary Studio — Native Windows Desktop App")
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--headless", action="store_true", help="Run local API backend only (for automated tests)")
    args = parser.parse_args()

    url = f"http://{args.host}:{args.port}"

    if args.headless:
        web.run_app(build_web_app(), host=args.host, port=args.port, print=None)
        return 0

    owns_server = False
    if not _is_port_open(args.host, args.port):
        owns_server = True
        srv_thread = threading.Thread(
            target=_run_server_in_thread,
            args=(args.host, args.port),
            daemon=True,
        )
        srv_thread.start()
        for _ in range(30):
            if _is_port_open(args.host, args.port):
                break
            time.sleep(0.1)

    import webview

    window = webview.create_window(
        title="Documentary Studio",
        url=url,
        width=1220,
        height=840,
        min_size=(840, 600),
        background_color="#0b0c10",
        text_select=True,
    )

    def _on_closed() -> None:
        if owns_server and SUPERVISOR.is_worker_running():
            SUPERVISOR.cancel_now()
        if owns_server:
            os._exit(0)

    window.events.closed += _on_closed
    webview.start(gui="edgechromium")
    return 0


if __name__ == "__main__":
    sys.exit(main())
