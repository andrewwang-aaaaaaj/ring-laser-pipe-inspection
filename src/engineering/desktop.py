# -*- coding: utf-8 -*-
"""3D scaner desktop launcher.

Starts the local Dash/Waitress server, waits until the page really answers,
then opens it as a chromeless Edge window. If Edge is unavailable, falls back
to the system browser.

Design notes (v1.3):
- Data (log, Edge profile, instance lock) lives in %LOCALAPPDATA%\\3DScaner so
  nothing is written next to the exe (a read-only or Chinese path used to
  break Edge and leave a black window).
- A single instance is reused: pressing the launcher twice just opens another
  window on the running server instead of starting a second one.
- Each run uses a fresh Edge profile directory, so a stale SingletonLock can
  never make the window open blank.
- The window is opened only after an HTTP request for "/" returns 200 and the
  page body contains the app name.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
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


def _writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write-test"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _base_dir() -> Path:
    """Per-user data dir, with verified write access.

    Preference: %LOCALAPPDATA%\\3DScaner (ASCII path, always writable for a
    normal user). Fallbacks cover locked-down accounts and sandboxes, where a
    fresh AppData folder may inherit a read-only ACL.
    """
    candidates: list[Path] = []
    for env in ("LOCALAPPDATA", "APPDATA"):
        root = os.environ.get(env)
        if root:
            candidates.append(Path(root) / "3DScaner")
    candidates.append(Path.home() / "3DScaner")
    candidates.append(Path(sys.executable).resolve().parent / "3DScaner")
    for candidate in candidates:
        if _writable(candidate):
            return candidate
    # Last resort: the program folder, even if it is not ideal.
    fallback = Path(sys.executable).resolve().parent / "3DScaner"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


BASE_DIR = _base_dir()
LOG_FILE = BASE_DIR / "3d_scaner.log"
STATE_FILE = BASE_DIR / "instance.json"

try:
    logging.basicConfig(
        filename=str(LOG_FILE),
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
except OSError:
    logging.basicConfig(level=logging.INFO)
log = logging.getLogger(APP_NAME)


def _say(message: str) -> None:
    if sys.stdout:
        print(message, flush=True)
    log.info(message)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_ok(url: str, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            body = resp.read(8192)
        return resp.status == 200 and b"3D scaner" in body
    except Exception:
        return False


def _wait_http(url: str, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _http_ok(url):
            return True
        time.sleep(0.25)
    return False


def _layout_ok(url: str, timeout: float = 20.0) -> bool:
    """True when /_dash-layout really renders (catches layout-function errors)."""
    try:
        with urllib.request.urlopen(url + "_dash-layout", timeout=timeout) as resp:
            body = resp.read()
        return resp.status == 200 and b"BENCHMARK 50" in body
    except Exception:
        log.exception("layout check failed")
        return False


def _pid_alive(pid: int) -> bool:
    try:
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    except Exception:
        return False


def _existing_instance() -> str | None:
    """Return the URL of a running instance, if any."""
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        pid, port = int(data["pid"]), int(data["port"])
    except Exception:
        return None
    if pid == os.getpid() or not _pid_alive(pid):
        return None
    url = f"http://127.0.0.1:{port}/"
    return url if _http_ok(url) else None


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


def _window_titles() -> list[str]:
    """Visible top-level window titles (empty list if the listing fails)."""
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        titles: list[str] = []
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def callback(hwnd, _lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    if buf.value:
                        titles.append(buf.value)
            return True

        user32.EnumWindows(enum_proc(callback), 0)
        return titles
    except Exception:
        return []


def _app_window_titles() -> list[str]:
    """Titles of windows that belong to the app page (exact title match).

    The console window of the frozen exe is titled with its full path, so a
    substring test would always "find" the app even when the page is blank.
    """
    target = APP_NAME.casefold()
    return [t for t in _window_titles() if t.strip().casefold() == target]


def _wait_app_window(timeout: float = 8.0) -> bool:
    """Wait until the app page window exists (i.e. it really loaded)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _app_window_titles():
            return True
        time.sleep(0.4)
    return False


def _sweep_profiles() -> None:
    """Delete Edge profiles from earlier runs (a day old, best effort)."""
    cutoff = time.time() - 24 * 3600
    for path in BASE_DIR.glob("edge-profile-*"):
        try:
            if path.is_dir() and path.stat().st_mtime < cutoff:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass


def _kill_tree(pid: int) -> None:
    try:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
    except Exception:
        pass


def _open_window(url: str) -> subprocess.Popen | None:
    """Open the UI in an Edge app window; return the process, or None.

    Three attempts, each with a brand-new profile (no SingletonLock, no
    hand-off to an older Edge process):

    1. normal Edge app window
    2. same again (covers a cold-start race)
    3. app window with --no-sandbox: some locked-down Windows accounts block
       Chromium's sandbox and render a blank window. The content is our own
       localhost page, and this affects only this temporary Edge instance.

    If every attempt stays blank, the UI opens as a normal browser tab.
    """
    edge = _edge_path()
    if not edge:
        log.warning("Microsoft Edge not found")
    else:
        _sweep_profiles()
        attempts: list[tuple[int, list[str]]] = [
            (1, []),
            (2, []),
            (3, ["--no-sandbox"]),
        ]
        for number, extra in attempts:
            profile = BASE_DIR / f"edge-profile-{os.getpid()}-{number}"
            shutil.rmtree(profile, ignore_errors=True)
            profile.mkdir(parents=True, exist_ok=True)
            cmd = [
                edge,
                f"--app={url}",
                "--window-size=1500,960",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-session-crashed-bubble",
                "--disable-features=msEdgeSidebarV2",
                *extra,
                f"--user-data-dir={profile}",
            ]
            try:
                log.info("opening Edge app window (attempt %d): %s", number, cmd)
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
            except OSError:
                log.exception("Edge launch failed")
                break
            if _wait_app_window():
                log.info("3D scaner window ready (attempt %d)", number)
                proc._scaner_profile = profile  # type: ignore[attr-defined]
                return proc
            log.warning("no 3D scaner window after attempt %d; closing it", number)
            _kill_tree(proc.pid)
            shutil.rmtree(profile, ignore_errors=True)
        log.warning("Edge app window never appeared")
    log.info("falling back to the default browser")
    try:
        os.startfile(url)  # type: ignore[attr-defined]
    except OSError:
        log.exception("default browser launch failed")
        webbrowser.open(url)
    return None


def _write_state(port: int) -> None:
    try:
        STATE_FILE.write_text(
            json.dumps({"pid": os.getpid(), "port": port}), encoding="utf-8"
        )
    except OSError:
        log.warning("cannot write state file %s", STATE_FILE)


def _clear_state() -> None:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if int(data.get("pid", -1)) == os.getpid():
            STATE_FILE.unlink()
    except Exception:
        pass


def _fail(message: str) -> int:
    log.error(message)
    _say(message)
    try:
        ctypes.windll.user32.MessageBoxW(
            0, f"{message}\n\nLog:\n{LOG_FILE}", APP_NAME, 0x10
        )
    except Exception:
        pass
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--port", type=int, default=0, help="fixed port (0 = random)")
    parser.add_argument("--no-browser", action="store_true", help="serve only, for testing")
    args = parser.parse_args()

    # Already running? Just open another window on the same server.
    running = _existing_instance()
    if running and not args.no_browser:
        _say(f"already running at {running}; opening a window")
        proc = _open_window(running)
        if proc is not None:
            proc.wait()
        return 0

    port = args.port or _free_port()
    url = f"http://127.0.0.1:{port}/"
    log.info("starting %s on %s (base=%s)", APP_NAME, url, BASE_DIR)

    server = __import__("threading").Thread(
        target=lambda: serve(app.server, host="127.0.0.1", port=port, threads=8),
        daemon=True,
    )
    server.start()

    if not _wait_http(url):
        return _fail(f"3D scaner server did not answer on {url}")
    if not _layout_ok(url):
        return _fail("3D scaner page rendered no layout (/_dash-layout failed)")

    _write_state(port)
    _say(f"{APP_NAME} started: {url}")
    if args.no_browser:
        while True:
            time.sleep(1)

    proc = _open_window(url)
    if proc is not None:
        # Track the app window: when it disappears the user closed the app, so
        # the server can go too. A short grace period survives reloads.
        gone_since = None
        while True:
            alive = bool(_app_window_titles())
            if alive:
                gone_since = None
            else:
                gone_since = gone_since or time.time()
                if time.time() - gone_since > 4.0:
                    log.info("app window closed, exiting")
                    break
            time.sleep(1.0)
        profile = getattr(proc, "_scaner_profile", None)
        if profile is not None:
            shutil.rmtree(profile, ignore_errors=True)
        _clear_state()
        return 0

    try:
        while True:
            time.sleep(1)
    finally:
        _clear_state()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        log.exception("fatal")
        try:
            ctypes.windll.user32.MessageBoxW(
                0,
                f"3D scaner failed to start.\nSee:\n{LOG_FILE}",
                APP_NAME,
                0x10,
            )
        except Exception:
            pass
        raise
