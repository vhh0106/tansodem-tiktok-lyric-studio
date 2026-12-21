#!/usr/bin/env python3
"""
scripts/hw_profile.py
---------------------
Dò cấu hình phần cứng GPU/CPU & RAM (dùng `psutil`), tính số luồng render tối ưu,
chạy Smoke Test 1 khung hình an toàn (tự động hạ về `swangle` + `disable` nếu driver GPU lỗi),
và lưu cache vào `.hw_profile.json` (UTF-8).
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

import psutil

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REMOTION_DIR = PROJECT_ROOT / "remotion"
HW_PROFILE_PATH = PROJECT_ROOT / ".hw_profile.json"


def _npx_executable() -> str:
    if platform.system().lower().startswith("win"):
        return shutil.which("npx.cmd") or shutil.which("npx") or "npx.cmd"
    return shutil.which("npx") or "npx"


def _detect_nvidia_gpu() -> str:
    candidates = [shutil.which("nvidia-smi")]
    if platform.system().lower().startswith("win"):
        candidates.extend([
            r"C:\Windows\System32\nvidia-smi.exe",
            r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe",
        ])
    smi_exe = next((c for c in candidates if c and Path(c).exists()), None)
    if not smi_exe:
        return ""
    try:
        proc = subprocess.run(
            [smi_exe, "--query-gpu=name", "--format=csv,noheader"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            line = proc.stdout.decode("utf-8", errors="replace").strip().splitlines()
            if line and line[0].strip():
                return line[0].strip()
    except Exception:
        pass
    return ""


def _detect_ffmpeg_hw_encoders() -> List[str]:
    found: List[str] = []
    if shutil.which("ffmpeg") is None:
        return found
    try:
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=5,
            check=False,
        )
        out = proc.stdout.decode("utf-8", errors="replace")
        for enc in ("h264_nvenc", "h264_videotoolbox", "h264_qsv", "h264_vaapi", "h264_amf"):
            if enc in out:
                found.append(enc)
    except Exception:
        pass
    return found


def _ensure_stub_job_for_smoke() -> None:
    """Đảm bảo remotion/src/data/current_job.json tồn tại trước khi chạy GPU smoke test."""
    cur_job = REMOTION_DIR / "src" / "data" / "current_job.json"
    if cur_job.exists():
        return
    cur_job.parent.mkdir(parents=True, exist_ok=True)
    stub = {
        "outputStem": "smoke",
        "songTitle": "Tần Số Đêm",
        "artist": "@tansodem.fm",
        "durationSec": 5,
        "fps": 30,
        "width": 1080,
        "height": 1920,
        "preset": "rainy-night",
        "bg_type": "gradient",
        "bgPublicPath": "",
        "coverBgPublicPath": "",
        "audioPublicPath": "",
        "ken_burns": "zoom-in",
        "ambient_fx": "rain",
        "show_visualizer": False,
        "lyric_mode": "word-glow",
        "offset": -0.18,
        "lyrics": [],
    }
    cur_job.write_text(json.dumps(stub, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _run_smoke_test(gl_mode: str, hw_accel: str) -> bool:
    """Chạy thử render 1 khung hình (TikTokCover) để xác minh driver GL/HW hoạt động ổn định."""
    if not (REMOTION_DIR / "node_modules").exists():
        return True
    _ensure_stub_job_for_smoke()
    npx = _npx_executable()
    with tempfile.TemporaryDirectory(prefix="hw_smoke_") as td:
        out_jpg = Path(td) / "smoke.jpg"
        cmd = [
            npx,
            "remotion",
            "still",
            "src/index.ts",
            "TikTokCover",
            str(out_jpg),
            f"--gl={gl_mode}",
            "--image-format=jpeg",
            "--jpeg-quality=75",
            "--scale=0.5",
        ]
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(REMOTION_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=90,
                check=False,
            )
            return proc.returncode == 0 and out_jpg.exists() and out_jpg.stat().st_size > 1000
        except Exception:
            return False


def detect_hardware_profile(force: bool = False, run_smoke_test: bool = True) -> Dict[str, Any]:
    """Đọc cache `.hw_profile.json` hoặc dò mới phần cứng + smoke test 1 frame."""
    if not force and HW_PROFILE_PATH.exists():
        try:
            cached = json.loads(HW_PROFILE_PATH.read_text(encoding="utf-8"))
            # Tự động dò lại nếu cache cũ bị dính lỗi smoke test fail (do thiếu current_job.json ở bản trước)
            if (
                isinstance(cached, dict)
                and cached.get("recommended_concurrency")
                and cached.get("smoke_test_passed", True)
                and cached.get("profile_version", 1) >= 2
            ):
                return cached
        except Exception:
            pass

    cpu_cores = os.cpu_count() or psutil.cpu_count(logical=True) or 4
    vm = psutil.virtual_memory()
    total_ram_gb = round(vm.total / (1024 ** 3), 2)
    available_ram_gb = round(vm.available / (1024 ** 3), 2)

    sys_name = platform.system().lower()
    machine = platform.machine().lower()
    nvidia_gpu = _detect_nvidia_gpu()
    is_apple_silicon = sys_name == "darwin" and ("arm64" in machine or "aarch64" in machine)
    hw_encoders = _detect_ffmpeg_hw_encoders()

    has_gpu = bool(nvidia_gpu or is_apple_silicon)
    gpu_name = nvidia_gpu or ("Apple Silicon GPU" if is_apple_silicon else "CPU (Software GL)")

    # Giới hạn concurrency hợp lý (tối đa 4 khi có GPU để giữ CPU mát ~40-60%, không nghẽn 95-100% CPU & RAM)
    max_cap = 4 if has_gpu else 4
    recommended_concurrency = max(2, min(int(cpu_cores * 0.45), int(max(2.0, available_ram_gb) // 2.0), max_cap))
    eco_concurrency = max(1, min(2, recommended_concurrency // 2))

    if is_apple_silicon:
        gl_mode = "angle"
        hw_accel = "if-possible"
    elif nvidia_gpu:
        gl_mode = "egl" if sys_name == "linux" else "angle"
        hw_accel = "if-possible"
    else:
        gl_mode = "swangle"
        hw_accel = "disable"

    smoke_passed = True
    fallback_triggered = False

    if run_smoke_test and has_gpu:
        print(f"[hw_profile] Đang chạy Smoke Test 1 frame với GPU (--gl={gl_mode} --hardware-acceleration={hw_accel})...")
        if not _run_smoke_test(gl_mode, hw_accel):
            print("[hw_profile] Driver GPU không ổn định -> Hạ an toàn về --gl=swangle --hardware-acceleration=disable")
            gl_mode = "swangle"
            hw_accel = "disable"
            has_gpu = False
            fallback_triggered = True
            smoke_passed = _run_smoke_test(gl_mode, hw_accel)
    elif run_smoke_test:
        print(f"[hw_profile] Đang chạy Smoke Test 1 frame trên CPU (--gl={gl_mode})...")
        smoke_passed = _run_smoke_test(gl_mode, hw_accel)

    profile: Dict[str, Any] = {
        "profile_version": 2,
        "os": platform.system(),
        "arch": platform.machine(),
        "cpu_cores": cpu_cores,
        "total_ram_gb": total_ram_gb,
        "available_ram_gb": available_ram_gb,
        "has_gpu": has_gpu,
        "gpu_name": gpu_name,
        "ffmpeg_hw_encoders": hw_encoders,
        "gl": gl_mode,
        "hardware_acceleration": hw_accel,
        "use_cpu_encoding": not has_gpu,
        "recommended_concurrency": recommended_concurrency,
        "eco_concurrency": eco_concurrency,
        "smoke_test_passed": smoke_passed,
        "fallback_triggered": fallback_triggered,
        "detected_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }

    HW_PROFILE_PATH.write_text(
        json.dumps(profile, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"[hw_profile] Đã lưu .hw_profile.json: {gpu_name} | CPU={cpu_cores} cores | "
        f"RAM trống={available_ram_gb}GB | Concurrency={recommended_concurrency} (Eco={eco_concurrency}) | "
        f"GL={gl_mode} | HW={hw_accel}"
    )
    return profile


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Dò phần cứng GPU/CPU & Smoke Test Remotion")
    parser.add_argument("--force", action="store_true", help="Bỏ qua cache và dò lại phần cứng")
    parser.add_argument("--skip-smoke", action="store_true", help="Bỏ qua smoke test 1 frame")
    args = parser.parse_args()
    prof = detect_hardware_profile(force=args.force, run_smoke_test=not args.skip_smoke)
    print(json.dumps(prof, ensure_ascii=False, indent=2))
