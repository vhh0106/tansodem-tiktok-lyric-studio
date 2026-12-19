#!/usr/bin/env python3
"""
desktop/build_windows.py
------------------------
Đóng gói Tần Số Đêm — TikTok Chill Lyric Studio Pro thành ứng dụng Windows độc lập:
- Tạo `dist/TanSoDemStudio/TanSoDemStudio.exe` (PyInstaller --onedir --windowed, icon `assets/brand/logo.ico`).
- Đóng gói sẵn toàn bộ thư mục chạy thực tế: `web/`, `scripts/`, `config/`, `assets/brand/`,
  `assets/fonts/`, `remotion/` (không kèm `node_modules`/`build`), `.env.example`, `requirements.txt`,
  `run_auto.py`, `TAO_VIDEO.bat`, và `CAI_DAT_LAN_DAU.bat`.
- Tạo sẵn các thư mục làm việc trống (`input/`, `output/`, `processed/`, `jobs/`, `assets/ambience/`,
  `assets/bg_cache/`, `assets/bg_library/{rainy-night,warm-sunset,minimal-film}/`).
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DESKTOP_DIR = PROJECT_ROOT / "desktop"
DIST_ROOT = PROJECT_ROOT / "dist"
BUILD_ROOT = PROJECT_ROOT / "build"
APP_NAME = "TanSoDemStudio"
ICON_PATH = PROJECT_ROOT / "assets" / "brand" / "logo.ico"

# Các thư mục mã nguồn/tài nguyên sẽ chép ra cạnh TanSoDemStudio.exe
COPY_DIRS = [
    ("web", ["__pycache__"]),
    ("scripts", ["__pycache__"]),
    ("config", []),
    ("assets/brand", []),
    ("assets/fonts", []),
    ("remotion", ["node_modules", "build", "public/active", "public/media"]),
]

COPY_FILES = [
    ".env.example",
    "requirements.txt",
    "run_auto.py",
    "TAO_VIDEO.bat",
    "MO_GIAO_DIEN.bat",
    "README.md",
]

EMPTY_WORK_DIRS = [
    "input",
    "output",
    "processed",
    "jobs",
    "assets/ambience",
    "assets/bg_cache",
    "assets/bg_library/rainy-night",
    "assets/bg_library/warm-sunset",
    "assets/bg_library/minimal-film",
    "remotion/public/active",
]

FIRST_RUN_BAT = """@echo off
chcp 65001 >nul
title Tan So Dem Studio Pro - Cai dat lan dau
cd /d "%~dp0"

echo ========================================================
echo   TAN SO DEM - CAI DAT PHU TRO LAN DAU
echo ========================================================
echo.

where node >nul 2>&1
if errorlevel 1 goto :no_node

echo [OK] Da tim thay Node.js. Dang kiem tra thu vien Remotion...
if exist "remotion\\node_modules" goto :remotion_ok
echo Dang cai thu vien Remotion - vui long doi 1-2 phut...
pushd remotion
call npm install
popd
goto :check_ffmpeg

:remotion_ok
echo [OK] Thu vien remotion\\node_modules da co san.
goto :check_ffmpeg

:no_node
echo [CANH BAO] Chua tim thay Node.js tren may!
echo Vui long tai va cai Node.js LTS tai: https://nodejs.org
echo Sau khi cai Node.js xong, chay lai file nay de cai Remotion.

:check_ffmpeg
echo.
where ffmpeg >nul 2>&1
if errorlevel 1 goto :no_ffmpeg
echo [OK] Da tim thay FFmpeg.
goto :check_env

:no_ffmpeg
echo [CANH BAO] Chua tim thay FFmpeg trong PATH!
echo Cai nhanh bang lenh trong PowerShell: winget install Gyan.FFmpeg

:check_env
echo.
if exist ".env" goto :env_ok
if exist ".env.example" (
    copy /Y ".env.example" ".env" >nul
    echo [OK] Da tao file .env mau ngay trong thu muc nay.
)
goto :done

:env_ok
echo [OK] Da co san file .env.

:done
echo.
echo ========================================================
echo Hoan tat! Hay mo file TanSoDemStudio.exe de bat dau.
echo ========================================================
pause
"""


def _copy_tree_filtered(src: Path, dst: Path, ignore_rel_parts: list[str]) -> None:
    if not src.exists():
        return
    if dst.exists():
        shutil.rmtree(dst)

    ignore_set = {p.replace("\\", "/").strip("/") for p in ignore_rel_parts}

    def _ignore(cur_dir: str, names: list[str]) -> set[str]:
        rel_cur = Path(cur_dir).resolve().relative_to(src.resolve())
        ignored: set[str] = set()
        for name in names:
            if name in ("__pycache__", ".DS_Store", "Thumbs.db") or name.endswith(".pyc"):
                ignored.add(name)
                continue
            rel_item = (rel_cur / name).as_posix().lstrip("./")
            if rel_item in ignore_set or name in ignore_set:
                ignored.add(name)
        return ignored

    shutil.copytree(src, dst, ignore=_ignore)


def ensure_icon() -> Path:
    if ICON_PATH.exists():
        return ICON_PATH
    png_path = PROJECT_ROOT / "assets" / "brand" / "logo.png"
    if not png_path.exists():
        raise FileNotFoundError(f"Không tìm thấy {png_path} để tạo logo.ico")
    from PIL import Image

    img = Image.open(png_path).convert("RGBA")
    img.save(ICON_PATH, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"[build] Đã tạo icon: {ICON_PATH}")
    return ICON_PATH


def run_pyinstaller(clean: bool = True) -> Path:
    icon = ensure_icon()
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onedir",
        "--windowed",
        "--name",
        APP_NAME,
        "--distpath",
        str(DIST_ROOT),
        "--workpath",
        str(BUILD_ROOT / "pyinstaller"),
        "--specpath",
        str(BUILD_ROOT),
        "--icon",
        str(icon),
        # Luôn nạp web/server.py và scripts/*.py từ đĩa cạnh file .exe để giữ đúng PROJECT_ROOT
        "--exclude-module",
        "server",
        "--exclude-module",
        "queue_manager",
        "--exclude-module",
        "prepare",
        # Đóng gói đầy đủ hidden imports cho FastAPI/Uvicorn/PyWebView/Pipeline
        "--collect-all",
        "webview",
        "--collect-submodules",
        "uvicorn",
        "--collect-submodules",
        "fastapi",
        "--collect-submodules",
        "starlette",
        "--collect-submodules",
        "pydantic",
        "--collect-submodules",
        "yt_dlp",
        "--collect-all",
        "faster_whisper",
        "--collect-all",
        "stable_whisper",
        "--hidden-import",
        "multipart",
        "--hidden-import",
        "python_multipart",
        "--hidden-import",
        "dotenv",
        "--hidden-import",
        "requests",
        "--hidden-import",
        "psutil",
        "--hidden-import",
        "PIL",
        "--hidden-import",
        "PIL.Image",
        "--hidden-import",
        "google.genai",
        "--hidden-import",
        "numpy",
        "--hidden-import",
        "av",
        str(DESKTOP_DIR / "app.py"),
    ]
    if clean:
        cmd.insert(3, "--clean")

    print("[build] Đang chạy PyInstaller:")
    print(" ", " ".join(cmd))
    subprocess.run(cmd, cwd=str(PROJECT_ROOT), check=True)
    return DIST_ROOT / APP_NAME


def stage_runtime_files(app_dir: Path) -> None:
    print(f"[build] Đang đồng bộ tài nguyên runtime vào {app_dir} ...")
    for rel_dir, ignores in COPY_DIRS:
        src = PROJECT_ROOT / rel_dir
        dst = app_dir / rel_dir
        _copy_tree_filtered(src, dst, ignores)

    for rel_file in COPY_FILES:
        src = PROJECT_ROOT / rel_file
        if src.exists():
            shutil.copy2(src, app_dir / rel_file)

    for rel_empty in EMPTY_WORK_DIRS:
        (app_dir / rel_empty).mkdir(parents=True, exist_ok=True)

    # Không sao chép current_job.json cũ nếu có
    cur_job = app_dir / "remotion" / "src" / "data" / "current_job.json"
    if cur_job.exists():
        cur_job.unlink()

    # Ghi script cài đặt phụ trợ lần đầu cho máy Windows mới (chuẩn CRLF cho cmd.exe)
    first_run_path = app_dir / "CAI_DAT_LAN_DAU.bat"
    first_run_path.write_text(FIRST_RUN_BAT, encoding="utf-8", newline="\r\n")

    # Đảm bảo tuyệt đối không có .env lọt vào bản phát hành
    leaked_env = app_dir / ".env"
    if leaked_env.exists():
        leaked_env.unlink()

    print(f"[build] Đóng gói hoàn tất tại: {app_dir}")


def make_portable_zip(app_dir: Path) -> Path:
    zip_base = DIST_ROOT / f"{APP_NAME}-Windows-Portable"
    zip_path = shutil.make_archive(str(zip_base), "zip", root_dir=str(DIST_ROOT), base_dir=app_dir.name)
    print(f"[build] Đã nén bản Portable ZIP: {zip_path}")
    return Path(zip_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Đóng gói Tần Số Đêm Studio Pro cho Windows")
    parser.add_argument("--no-clean", action="store_true", help="Không xóa cache build PyInstaller cũ")
    parser.add_argument("--zip", action="store_true", help="Tự động nén thêm bản Portable .zip sau khi build")
    args = parser.parse_args()

    if not platform.system().lower().startswith("win"):
        print(
            "[build] Cảnh báo: Bạn đang chạy trên hệ điều hành không phải Windows "
            f"({platform.system()}). PyInstaller sẽ tạo binary theo HĐH hiện tại.\n"
            "Để tạo file .exe cho Windows, hãy chạy script này trên máy Windows (BUILD_WINDOWS.bat) "
            "hoặc dùng GitHub Actions workflow `.github/workflows/build-windows.yml`."
        )

    app_dir = run_pyinstaller(clean=not args.no_clean)
    stage_runtime_files(app_dir)
    if args.zip:
        make_portable_zip(app_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
