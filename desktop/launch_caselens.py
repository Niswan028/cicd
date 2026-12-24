"""
CaseLens Native Offline Desktop Launcher (FR-14.1, FR-14.2, FR-14.3).
Starts local PostgreSQL (pgserver), FastAPI strictly on 127.0.0.1:8765,
and opens a native desktop window via pywebview (with browser fallback if WebView2 absent).
"""

from __future__ import annotations

import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx
import uvicorn

from backend.config import API_HOST, API_PORT


def _run_server() -> None:
    uvicorn.run(
        "backend.main:app",
        host=API_HOST,
        port=API_PORT,
        log_level="warning",  # Keep logs clean — no case data printed outside DB (Section 16)
        access_log=False,
    )


def _wait_ready(url: str, timeout_s: float = 45.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            r = httpx.get(f"{url}/api/health", timeout=1.5)
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def main() -> None:
    url = f"http://{API_HOST}:{API_PORT}"
    t = threading.Thread(target=_run_server, daemon=True)
    t.start()

    print(f"[CaseLens] Starting local PostgreSQL & loopback API at {url} ...")
    if not _wait_ready(url):
        print("[CaseLens] ERROR: Backend did not become ready within timeout.")
        sys.exit(1)
    print("[CaseLens] Ready (100% offline loopback).")

    try:
        import webview

        webview.create_window(
            "CaseLens — Offline Cybercrime Investigation Workspace",
            url=url,
            width=1440,
            height=900,
            min_size=(1100, 680),
        )
        webview.start()
    except Exception as e:
        print(f"[CaseLens] Native WebView unavailable ({e}); opening default local browser at {url}")
        webbrowser.open(url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
