from __future__ import annotations

import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


# Keep SQLite database next to the .exe so matches persist across restarts
os.environ.setdefault("SFB_DB_PATH", str(_app_dir() / "sfb_matches.db"))

import uvicorn  # noqa: E402
from server.main import app  # noqa: E402


def _get_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _open_browser_soon(url: str) -> None:
    time.sleep(1.2)
    try:
        webbrowser.open(url)
    except Exception:
        pass


def main() -> None:
    port = int(os.getenv("PORT", "8000"))
    lan_ip = _get_lan_ip()
    local_url = f"http://localhost:{port}"

    print("=" * 56)
    print("  Star Fleet Battles Engine — Standalone Server")
    print("=" * 56)
    print(f"  This computer : {local_url}")
    print(f"  Home Wi-Fi    : http://{lan_ip}:{port}")
    print(f"  Database      : {os.environ['SFB_DB_PATH']}")
    print(f"  Internet play : cloudflared tunnel --url {local_url}")
    print("=" * 56)
    print("  Close this window or press Ctrl+C to stop.\n")

    threading.Thread(target=_open_browser_soon, args=(local_url,), daemon=True).start()

    try:
        uvicorn.run(
            app,
            host="0.0.0.0",
            port=port,
            proxy_headers=True,
            forwarded_allow_ips="*",
        )
    except Exception as exc:
        print(f"\nServer failed to start: {exc}")
        input("Press Enter to close...")


if __name__ == "__main__":
    main()