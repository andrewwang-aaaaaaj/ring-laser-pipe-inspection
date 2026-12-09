# -*- coding: utf-8 -*-
"""3D scaner desktop launcher.

Starts the local Dash/Waitress server, then opens it as a chromeless Edge
window. If Edge is unavailable, falls back to the system browser.
"""
from __future__ import annotations

import argparse
import logging
import os
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path

# Works both as `python src/engineering/desktop.py` and as a PyInstaller
# entry point: put the repository root on sys.path, then import the package.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.engineering.replay_app import app  # noqa: E402
from waitress import serve  # noqa: E402

APP_NAME = "3D scaner"
LOG_DIR = Path(tempfile.gettempdir()) / "3DScaner"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "3d_scaner.log"

logging.basicConfig(
    filename=str(LOG_FILE),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger(APP_NAME)


def _say(message: str) -> None:
    if sys.stdout:
        print(message, flush=True)
    log.info(message)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_port(port: int, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.3)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.15)
    return False


def _edge_path() -> str | None:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Microsoft/Edge/Application/msedge.exe",
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    return None


def _open_window(url: str) -> subprocess.Popen | None:
    edge = _edge_path()
    if edge:
        profile = LOG_DIR / "edge-profile"
        profile.mkdir(parents=True, exist_ok=True)
        cmd = [
            edge,
            f"--app={url}",
            "--window-size=1500,960",
            "--no-first-run",
            "--disable-features=msEdgeSidebarV2",
            f"--user-data-dir={profile}",
        ]
        try:
            log.info("opening Edge app window: %s", cmd)
            return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            log.exception("Edge failed, falling back to browser")
    webbrowser.open(url)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--port", type=int, default=0, help="fixed port (0 = random)")
    parser.add_argument("--no-browser", action="store_true", help="serve only, for testing")
    args = parser.parse_args()

    port = args.port or _free_port()
    url = f"http://127.0.0.1:{port}/"
    log.info("starting %s on %s", APP_NAME, url)

    server = __import__("threading").Thread(
        target=lambda: serve(app.server, host="127.0.0.1", port=port, threads=4),
        daemon=True,
    )
    server.start()

    if not _wait_port(port):
        log.error("server did not start")
        return 2

    _say(f"{APP_NAME} started: {url}")
    if args.no_browser:
        while True:
            time.sleep(1)

    proc = _open_window(url)
    if proc is not None:
        started = time.time()
        proc.wait()
        # If Edge reused an existing process and returned immediately, keep the
        # server alive; otherwise the app window is gone and we can exit.
        if time.time() - started > 3.0:
            log.info("Edge window closed, exiting")
            return 0
        log.info("Edge returned immediately; keeping server alive")

    while True:
        time.sleep(1)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        log.exception("fatal")
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, f"3D scaner failed to start.\nSee:\n{LOG_FILE}", APP_NAME, 0x10)
        except Exception:
            pass
        raise
