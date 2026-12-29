import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Optional

import pystray
import uvicorn
from PIL import Image

from douyin_engine import douyin_service
from server import DATA_DIR, RESOURCE_DIR, app, load_config

APP_NAME = "ClipVault"
LOCK_FILE = DATA_DIR / "runtime.json"


def set_app_user_model_id() -> None:
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CHM585.ClipVault.Desktop")
        except Exception:
            pass


def find_free_port(preferred: int = 8765) -> int:
    for port in [preferred] + list(range(preferred + 1, preferred + 50)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def check_existing_instance() -> Optional[str]:
    if not LOCK_FILE.exists():
        return None
    try:
        info = json.loads(LOCK_FILE.read_text(encoding="utf-8"))
        port = int(info.get("port", 0))
        if port <= 0:
            return None
        url = f"http://127.0.0.1:{port}/api/health"
        with urllib.request.urlopen(url, timeout=1.2) as r:
            if r.status == 200:
                return f"http://127.0.0.1:{port}"
    except Exception:
        pass
    return None


def find_chromium_browser() -> Optional[str]:
    candidates = [
        shutil.which("msedge"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("chrome"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path.home() / r"AppData\Local\Google\Chrome\Application\chrome.exe"),
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


def open_app_window(url: str) -> None:
    browser = find_chromium_browser()
    if browser:
        profile_dir = DATA_DIR / "app_window_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            browser,
            f"--app={url}",
            "--window-size=1180,820",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            subprocess.Popen(cmd, creationflags=creationflags)
            return
        except Exception:
            pass
    webbrowser.open(url)


def wait_until_ready(url: str, timeout: float = 12.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=0.8) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


def load_tray_image() -> Image.Image:
    for candidate in [
        RESOURCE_DIR / "assets" / "icon.png",
        Path(__file__).resolve().parent / "assets" / "icon.png",
    ]:
        if candidate.exists():
            return Image.open(candidate).convert("RGBA")
    return Image.new("RGBA", (64, 64), (99, 102, 241, 255))


def main() -> None:
    set_app_user_model_id()

    # If already running, simply open the UI window and exit
    existing_url = check_existing_instance()
    if existing_url:
        open_app_window(existing_url)
        return

    port = find_free_port(8765)
    url = f"http://127.0.0.1:{port}"

    try:
        LOCK_FILE.write_text(
            json.dumps({"port": port, "pid": os.getpid()}, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass

    # Disable uvicorn default tty logging so --noconsole exe never crashes on None stdout
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        log_config=None,
        access_log=False,
    )
    server = uvicorn.Server(config)

    server_thread = threading.Thread(target=server.run, name="ClipVaultServer", daemon=True)
    server_thread.start()

    if wait_until_ready(url, timeout=15.0):
        open_app_window(url)

    def on_open_window(icon, item):
        open_app_window(url)

    def on_open_browser(icon, item):
        webbrowser.open(url)

    def on_open_downloads(icon, item):
        cfg = load_config()
        folder = Path(cfg["download_dir"])
        folder.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            subprocess.Popen(["explorer", str(folder)])

    def on_quit(icon, item):
        server.should_exit = True
        try:
            douyin_service._close_browser()
        except Exception:
            pass
        try:
            LOCK_FILE.unlink(missing_ok=True)
        except Exception:
            pass
        icon.stop()

    tray = pystray.Icon(
        APP_NAME,
        load_tray_image(),
        f"{APP_NAME} — 全网视频极速保存工坊",
        menu=pystray.Menu(
            pystray.MenuItem("打开 ClipVault 窗口", on_open_window, default=True),
            pystray.MenuItem("在默认浏览器中打开", on_open_browser),
            pystray.MenuItem("打开视频保存目录", on_open_downloads),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出 ClipVault", on_quit),
        ),
    )

    try:
        tray.run()
    finally:
        server.should_exit = True
        try:
            LOCK_FILE.unlink(missing_ok=True)
        except Exception:
            pass


if __name__ == "__main__":
    main()
