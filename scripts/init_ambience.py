#!/usr/bin/env python3
"""
scripts/init_ambience.py
------------------------
Khởi tạo kho âm thanh không gian `assets/ambience/` (3 file vòng lặp mượt 30 giây):
- `rain.mp3`  (rainy-night): tiếng mưa rơi đều dịu tai
- `vinyl.mp3` (minimal-film): tiếng đĩa than ấm kèm crackle nhẹ
- `waves.mp3` (warm-sunset): tiếng sóng biển vỗ nhịp chậm êm ái

Luôn ưu tiên giữ nguyên file thật nếu người dùng đã chép vào `assets/ambience/`.
Đồng thời tạo sẵn ảnh nhiễu tĩnh `remotion/public/fx/grain.png` (256x256) bằng Pillow
để Remotion render film grain siêu nhanh thay cho SVG `<feTurbulence>`.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Dict

import numpy as np
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
AMBIENCE_DIR = PROJECT_ROOT / "assets" / "ambience"
GRAIN_PNG_PATH = PROJECT_ROOT / "remotion" / "public" / "fx" / "grain.png"


def _run_ffmpeg(args: list[str]) -> None:
    proc = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")[-800:]
        raise RuntimeError(f"FFmpeg tạo âm nền thất bại:\n{err}")


def ensure_grain_texture(force: bool = False) -> Path:
    """Tạo ảnh nhiễu film grain tĩnh 256x256 (grayscale + alpha) dùng 1 lần cho Remotion."""
    GRAIN_PNG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not force and GRAIN_PNG_PATH.exists() and GRAIN_PNG_PATH.stat().st_size > 1000:
        return GRAIN_PNG_PATH

    rng = np.random.default_rng(20261219)
    size = 256
    noise = rng.normal(loc=128.0, scale=46.0, size=(size, size)).clip(0, 255).astype(np.uint8)
    alpha = rng.integers(90, 210, size=(size, size), dtype=np.uint8)
    rgba = np.stack([noise, noise, noise, alpha], axis=-1)
    img = Image.fromarray(rgba, mode="RGBA")
    img.save(GRAIN_PNG_PATH, format="PNG", optimize=True)
    print(f"[init_ambience] Đã tạo texture film grain tĩnh -> {GRAIN_PNG_PATH}")
    return GRAIN_PNG_PATH


def ensure_ambience_files(force: bool = False) -> Dict[str, Path]:
    """
    Đảm bảo có đủ 3 file vòng lặp mượt 30 giây trong `assets/ambience/`.
    Nếu người dùng đã đặt sẵn file thật (> 10KB) và không ép `--force`, sẽ giữ nguyên.
    """
    AMBIENCE_DIR.mkdir(parents=True, exist_ok=True)
    results: Dict[str, Path] = {}

    specs = {
        # Tiếng mưa êm: pink noise lọc band-pass + biến thiên nhẹ
        "rain": [
            "-f", "lavfi", "-i", "anoisesrc=color=pink:sample_rate=48000:duration=30:amplitude=0.35",
            "-af",
            "highpass=f=220,lowpass=f=4800,tremolo=f=0.18:d=0.14,"
            "afade=t=in:st=0:d=1.2,afade=t=out:st=28.8:d=1.2,"
            "pan=stereo|c0=c0|c1=c0",
            "-ar", "48000", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "192k",
        ],
        # Tiếng đĩa than (vinyl): brown noise ấm + lớp crackle tần số cao gián đoạn
        "vinyl": [
            "-f", "lavfi", "-i", "anoisesrc=color=brown:sample_rate=48000:duration=30:amplitude=0.28",
            "-f", "lavfi", "-i", "anoisesrc=color=white:sample_rate=48000:duration=30:amplitude=0.06",
            "-filter_complex",
            "[0:a]highpass=f=120,lowpass=f=1800,volume=0.8[hum];"
            "[1:a]highpass=f=3200,lowpass=f=7500,tremolo=f=7.5:d=0.85,volume=0.35[crackle];"
            "[hum][crackle]amix=inputs=2:duration=first:normalize=0,"
            "afade=t=in:st=0:d=1.2,afade=t=out:st=28.8:d=1.2,"
            "pan=stereo|c0=c0|c1=c0[out]",
            "-map", "[out]",
            "-ar", "48000", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "192k",
        ],
        # Tiếng sóng biển: brown + pink noise nhịp tremolo chậm 0.14 Hz (~7s/con sóng)
        "waves": [
            "-f", "lavfi", "-i", "anoisesrc=color=brown:sample_rate=48000:duration=30:amplitude=0.45",
            "-f", "lavfi", "-i", "anoisesrc=color=pink:sample_rate=48000:duration=30:amplitude=0.20",
            "-filter_complex",
            "[0:a]highpass=f=90,lowpass=f=1200[low];"
            "[1:a]highpass=f=300,lowpass=f=3200[foam];"
            "[low][foam]amix=inputs=2:duration=first:normalize=0,"
            "tremolo=f=0.14:d=0.58,"
            "afade=t=in:st=0:d=1.5,afade=t=out:st=28.5:d=1.5,"
            "pan=stereo|c0=c0|c1=c0[out]",
            "-map", "[out]",
            "-ar", "48000", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "192k",
        ],
    }

    for name, ff_args in specs.items():
        dest = AMBIENCE_DIR / f"{name}.mp3"
        if not force and dest.exists() and dest.stat().st_size > 10_000:
            results[name] = dest
            continue
        print(f"[init_ambience] Đang tạo âm nền mẫu 30s -> assets/ambience/{name}.mp3 ...")
        _run_ffmpeg([*ff_args, str(dest)])
        results[name] = dest

    ensure_grain_texture(force=force)
    return results


if __name__ == "__main__":
    force_flag = "--force" in sys.argv
    files = ensure_ambience_files(force=force_flag)
    print("[init_ambience] Hoàn tất:", {k: str(v) for k, v in files.items()})
