#!/usr/bin/env python3
"""
desktop/app.py
--------------
Ứng dụng Desktop Windows cho kênh Tần Số Đêm (@tansodem.fm) — TikTok Chill Lyric Studio Pro.

Cơ chế hoạt động:
- Chạy mượt ở cả 2 dạng:
  1. File `.exe` độc lập đóng gói bằng PyInstaller (`TanSoDemStudio.exe`)
  2. Chạy trực tiếp bằng Python trong `.venv` (`python desktop/app.py`)
- Tự động khởi chạy FastAPI backend (`web/server.py`) trên cổng nội bộ rảnh (`8000..8020`)
  trong background thread (không hiện cửa sổ terminal đen trên Windows).
- Hiển thị cửa sổ Desktop Windows native dùng Microsoft Edge WebView2 (`pywebview`),
  kèm màn hình chào (Splash Screen) mượt mà trong lúc chờ server sẵn sàng.
- Nếu máy thiếu WebView2/pywebview, tự động fallback sang chế độ cửa sổ ứng dụng độc lập
  của Microsoft Edge / Google Chrome (`--app=http://127.0.0.1:<port>`).
- Khi đóng cửa sổ phần mềm, tự động dừng sạch server nội bộ.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Optional

def resolve_project_root() -> Path:
    """
    Xác định thư mục gốc dự án hoạt động cho cả:
    - Chạy từ file `.exe` đã đóng gói (PyInstaller onedir: `TanSoDemStudio.exe` nằm cạnh thư mục dữ liệu
      hoặc nằm trong `dist/TanSoDemStudio/`).
    - Chạy từ source (`desktop/app.py`).
    """
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        # Nếu `web/server.py` nằm ngay cạnh file .exe -> dùng luôn exe_dir
        if (exe_dir / "web" / "server.py").exists():
            return exe_dir
        # Nếu file .exe nằm trong `dist/TanSoDemStudio/` -> thử lùi lên gốc dự án
        for parent in (exe_dir.parent, exe_dir.parent.parent):
            if (parent / "web" / "server.py").exists():
                return parent
        return exe_dir
    return Path(__file__).resolve().parent.parent


PROJECT_ROOT = resolve_project_root()
os.chdir(PROJECT_ROOT)


def _ensure_safe_stdio() -> None:
    """
    Trong chế độ PyInstaller `--windowed` trên Windows (không có cửa sổ console),
    `sys.stdout` và `sys.stderr` có giá trị `None`, khiến Uvicorn/logging báo lỗi
    `AttributeError: 'NoneType' object has no attribute 'isatty'`.
    """
    if sys.stdout is None or sys.stderr is None:
        try:
            log_stream = open(PROJECT_ROOT / "desktop_app.log", "a", encoding="utf-8", errors="replace", buffering=1)
        except Exception:
            log_stream = open(os.devnull, "w", encoding="utf-8", errors="replace")
        if sys.stdout is None:
            sys.stdout = log_stream
        if sys.stderr is None:
            sys.stderr = log_stream
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


_ensure_safe_stdio()


def _suppress_windows_console_popups() -> None:
    """
    Trên Windows, khi chạy từ `.exe` không console (`--windowed`), mọi tiến trình con
    như `ffmpeg`, `ffprobe`, `npx.cmd`, `node`, `nvidia-smi`, `yt-dlp` đều làm nháy cửa sổ
    CMD đen nếu không truyền `CREATE_NO_WINDOW`. Vá toàn cục `subprocess.Popen` một lần duy nhất.
    """
    if os.name != "nt" or getattr(subprocess.Popen, "_tansodem_no_window_patched", False):
        return
    create_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    orig_init = subprocess.Popen.__init__

    def _patched_init(self, *args, **kwargs):
        flags = int(kwargs.get("creationflags", 0) or 0)
        kwargs["creationflags"] = flags | create_no_window
        return orig_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _patched_init  # type: ignore[method-assign]
    subprocess.Popen._tansodem_no_window_patched = True  # type: ignore[attr-defined]


_suppress_windows_console_popups()

for p in (str(PROJECT_ROOT / "web"), str(PROJECT_ROOT / "scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)


SPLASH_HTML = """<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      background: radial-gradient(circle at 50% 35%, #162238 0%, #090b10 72%);
      color: #e2e8f0;
      font-family: 'Segoe UI', Inter, system-ui, sans-serif;
      height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 18px;
      user-select: none;
    }
    .badge {
      width: 68px;
      height: 68px;
      border-radius: 18px;
      background: linear-gradient(135deg, #38bdf8, #6366f1);
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 24px;
      font-weight: 700;
      color: #fff;
      box-shadow: 0 12px 36px rgba(56, 189, 248, 0.32);
    }
    h1 { font-size: 20px; font-weight: 600; letter-spacing: 0.4px; color: #f8fafc; }
    .sub { font-size: 13px; color: #94a3b8; }
    .spinner {
      width: 28px;
      height: 28px;
      border: 3px solid rgba(148, 163, 184, 0.25);
      border-top-color: #38bdf8;
      border-radius: 50%;
      animation: spin 0.9s linear infinite;
      margin-top: 6px;
    }
    @keyframes spin { to { transform: rotate(360deg); } }
  </style>
</head>
<body>
  <div class="badge">FM</div>
  <h1>Tần Số Đêm — Studio Pro</h1>
  <div class="sub">@tansodem.fm · Đang khởi động động cơ âm thanh &amp; dựng video...</div>
  <div class="spinner"></div>
</body>
</html>
"""


def find_free_port(start: int = 8000, end: int = 8025) -> int:
    for port in range(start, end + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return 8000


def wait_for_server(url: str, timeout: float = 25.0) -> bool:
    deadline = time.time() + timeout
    health_url = f"{url}/api/health"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


class EmbeddedServer:
    """Chạy FastAPI Uvicorn trong background thread và cho phép tắt sạch khi đóng cửa sổ."""

    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self._server = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        import uvicorn
        import server as web_server

        config = uvicorn.Config(
            web_server.app,
            host=self.host,
            port=self.port,
            log_level="warning",
            log_config=None,
            use_colors=False,
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        # Tắt signal handler mặc định vì chạy trong luồng phụ
        self._server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)


def _open_fallback_app_window(url: str) -> None:
    """Fallback mở cửa sổ ứng dụng độc lập (Edge/Chrome --app mode) nếu máy chưa cài pywebview."""
    candidates = []
    if platform.system().lower().startswith("win"):
        program_files = [
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("LocalAppData", ""),
        ]
        for base in program_files:
            if not base:
                continue
            candidates.extend([
                Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe",
            ])
    else:
        for exe in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            found = shutil.which(exe)
            if found:
                candidates.append(Path(found))

    for browser in candidates:
        if browser.exists():
            subprocess.Popen([str(browser), f"--app={url}", "--window-size=1480,900"])
            return

    import webbrowser

    webbrowser.open(url)


def launch_desktop(host: str = "127.0.0.1", preferred_port: int = 8000, headless_check: bool = False) -> int:
    port = find_free_port(preferred_port, preferred_port + 25)
    url = f"http://{host}:{port}"

    srv = EmbeddedServer(host=host, port=port)
    srv.start()

    if headless_check:
        ok = wait_for_server(url, timeout=15.0)
        srv.stop()
        if ok:
            print(f"[desktop] Self-check OK: FastAPI booted cleanly on {url} (root={PROJECT_ROOT})")
            return 0
        print("[desktop] Self-check FAILED: FastAPI did not respond.", file=sys.stderr)
        return 1

    try:
        import webview  # pywebview (dùng Edge WebView2 trên Windows)
    except Exception:
        webview = None  # type: ignore[assignment]

    if webview is not None:
        window = webview.create_window(
            title="Tần Số Đêm — TikTok Lyric Studio Pro (@tansodem.fm)",
            html=SPLASH_HTML,
            width=1480,
            height=900,
            min_size=(1120, 700),
            background_color="#090b10",
            text_select=True,
        )

        def _on_ready() -> None:
            if wait_for_server(url, timeout=25.0):
                window.load_url(url)
            else:
                window.load_html(
                    "<body style='background:#090b10;color:#fca5a5;font-family:Segoe UI,sans-serif;padding:40px;'>"
                    "<h2>Không khởi động được máy chủ nội bộ</h2>"
                    "<p>Vui lòng kiểm tra Python (.venv), FFmpeg và thử mở lại phần mềm.</p></body>"
                )

        gui_backend = "edgechromium" if platform.system().lower().startswith("win") else None
        try:
            if gui_backend:
                webview.start(_on_ready, gui=gui_backend, debug=False)
            else:
                webview.start(_on_ready, debug=False)
        finally:
            srv.stop()
        return 0

    # Fallback nếu máy chưa có pywebview: chờ server rồi mở Edge/Chrome --app mode
    if not wait_for_server(url, timeout=25.0):
        print("[desktop] Lỗi: Máy chủ nội bộ không phản hồi.", file=sys.stderr)
        srv.stop()
        return 1

    print(f"[desktop] Đang mở cửa sổ ứng dụng tại {url} (nhấn Ctrl+C để thoát)...")
    _open_fallback_app_window(url)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        srv.stop()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Tần Số Đêm — Ứng dụng Desktop Windows")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--self-check", action="store_true", help="Kiểm tra khởi động server nội bộ rồi thoát")
    args = parser.parse_args()
    return launch_desktop(preferred_port=args.port, headless_check=args.self_check)


if __name__ == "__main__":
    raise SystemExit(main())
