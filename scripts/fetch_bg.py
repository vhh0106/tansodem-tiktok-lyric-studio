#!/usr/bin/env python3
"""
scripts/fetch_bg.py
-------------------
Hệ thống tự động chọn nền đa nguồn theo thứ tự `BG_SOURCE`
(`auto`: Unsplash -> Pixabay Video -> Kho nội bộ -> Gradient động).
Hỗ trợ ghi trực tiếp vào thư mục riêng của từng job (`jobs/<job_id>/`) hoặc `remotion/public/active/`,
và tự động sinh ảnh nền tĩnh `cover_bg.jpg` cho Composition `TikTokCover`.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from dotenv import load_dotenv

SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from brand_config import PRESET_ORDER  # noqa: E402
from state_manager import load_state, save_state  # noqa: E402

load_dotenv(PROJECT_ROOT / ".env", encoding="utf-8")

BG_CACHE_DIR = PROJECT_ROOT / "assets" / "bg_cache"
BG_LIBRARY_DIR = PROJECT_ROOT / "assets" / "bg_library"
REMOTION_ACTIVE_DIR = PROJECT_ROOT / "remotion" / "public" / "active"

MAX_CACHE_FILES = 30
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXTS = {".mp4", ".mov", ".webm"}
KEN_BURNS_MODES = ["zoom-in", "zoom-out", "pan-left", "pan-right"]

UNSPLASH_QUERIES: Dict[str, List[str]] = {
    "rainy-night": [
        "rainy night street moody film",
        "rain drops window night aesthetic",
    ],
    "warm-sunset": [
        "warm sunset sky aesthetic film",
        "golden hour ocean minimal",
    ],
    "minimal-film": [
        "moody coffee shop window film",
        "moon night clouds minimal photography",
    ],
}

PIXABAY_QUERIES: Dict[str, List[str]] = {
    "rainy-night": ["rain night city", "rain window night"],
    "warm-sunset": ["sunset sky clouds", "golden hour ocean waves"],
    "minimal-film": ["coffee shop rain window", "night sky moon clouds"],
}


def cleanup_bg_cache(max_files: int = MAX_CACHE_FILES) -> None:
    BG_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    files = [p for p in BG_CACHE_DIR.iterdir() if p.is_file() and not p.name.startswith(".")]
    if len(files) <= max_files:
        return
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in files[max_files:]:
        try:
            stale.unlink()
        except OSError:
            pass


def _probe_video(path: Path) -> Dict[str, Any]:
    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
        )
        info = json.loads(proc.stdout.decode("utf-8"))
        streams = info.get("streams", [])
        fmt = info.get("format", {})
        duration = float(fmt.get("duration") or 0.0)
        v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        if duration <= 0 and v_stream and v_stream.get("duration"):
            duration = float(v_stream["duration"])
        return {
            "duration": duration,
            "codec": v_stream.get("codec_name") if v_stream else None,
            "pix_fmt": v_stream.get("pix_fmt") if v_stream else None,
            "width": int(v_stream.get("width", 0)) if v_stream else 0,
            "height": int(v_stream.get("height", 0)) if v_stream else 0,
        }
    except Exception:
        return {"duration": 0.0, "codec": None, "pix_fmt": None, "width": 0, "height": 0}


def _clear_bg_in_dir(target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    for old_name in ("bg.jpg", "bg.png", "bg.webp", "bg.mp4", "cover_bg.jpg"):
        old_path = target_dir / old_name
        if old_path.exists():
            try:
                old_path.unlink()
            except OSError:
                pass


def generate_cover_bg(
    bg_type: str,
    bg_file: Optional[Path],
    target_dir: Path,
    bg_start_offset: float = 0.0,
    bg_duration_sec: float = 0.0,
) -> str:
    """
    Chuẩn bị ảnh nền tĩnh `cover_bg.jpg` trong `target_dir`:
    - Nếu nền là ảnh: copy thẳng sang `cover_bg.jpg`.
    - Nếu nền là video: trích 1 frame sắc nét tại `bg_start_offset + 2s` (kẹp trong độ dài video).
    - Nếu nền là gradient: không cần file ảnh (trả về chuỗi rỗng).
    """
    cover_dest = target_dir / "cover_bg.jpg"
    if bg_type == "image" and bg_file is not None and bg_file.exists():
        shutil.copy2(bg_file, cover_dest)
        return "active/cover_bg.jpg"

    if bg_type == "video" and bg_file is not None and bg_file.exists():
        seek_sec = max(0.0, float(bg_start_offset) + 2.0)
        if bg_duration_sec > 0.2:
            seek_sec = min(seek_sec, max(0.0, bg_duration_sec - 0.25))
        res = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-ss",
                f"{seek_sec:.3f}",
                "-i",
                str(bg_file),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(cover_dest),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if res.returncode == 0 and cover_dest.exists() and cover_dest.stat().st_size > 1000:
            return "active/cover_bg.jpg"
        # Fallback trích frame đầu tiên nếu seek bị trượt
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(bg_file), "-frames:v", "1", "-q:v", "2", str(cover_dest)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if cover_dest.exists() and cover_dest.stat().st_size > 1000:
            return "active/cover_bg.jpg"

    return ""


def _normalize_video_to_dir(src_video: Path, target_dir: Path) -> Tuple[Path, str, float]:
    _clear_bg_in_dir(target_dir)
    dest = target_dir / "bg.mp4"
    info = _probe_video(src_video)

    can_copy = (
        src_video.suffix.lower() == ".mp4"
        and info.get("codec") == "h264"
        and info.get("pix_fmt") in {"yuv420p", "yuvj420p"}
    )
    if can_copy:
        cmd = [
            "ffmpeg", "-y", "-v", "error", "-i", str(src_video),
            "-an", "-c:v", "copy", "-movflags", "+faststart", str(dest),
        ]
    else:
        cmd = [
            "ffmpeg", "-y", "-v", "error", "-i", str(src_video),
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-preset", "fast", "-crf", "18", "-movflags", "+faststart", str(dest),
        ]

    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"Lỗi chuẩn hóa video nền: {res.stderr.decode('utf-8', errors='replace')[-600:]}")

    final_info = _probe_video(dest)
    return dest, "active/bg.mp4", float(final_info.get("duration") or info.get("duration") or 0.0)


def _copy_image_to_dir(src_image: Path, target_dir: Path) -> Tuple[Path, str]:
    _clear_bg_in_dir(target_dir)
    dest = target_dir / "bg.jpg"
    if src_image.suffix.lower() in {".jpg", ".jpeg"}:
        shutil.copy2(src_image, dest)
    else:
        res = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(src_image), "-q:v", "2", str(dest)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if res.returncode != 0:
            ext = src_image.suffix.lower() or ".jpg"
            dest = target_dir / f"bg{ext}"
            shutil.copy2(src_image, dest)
            return dest, f"active/bg{ext}"
    return dest, "active/bg.jpg"


def prepare_custom_background(
    src_path: Path,
    audio_duration_sec: float = 0.0,
    ken_burns: Optional[str] = None,
    target_dir: Path = REMOTION_ACTIVE_DIR,
) -> Dict[str, Any]:
    ext = src_path.suffix.lower()
    if ext in IMAGE_EXTS:
        bg_file, public_path = _copy_image_to_dir(src_path, target_dir)
        cover_public = generate_cover_bg("image", bg_file, target_dir)
        return {
            "bg_type": "image",
            "bg_public_path": public_path,
            "cover_bg_public_path": cover_public,
            "bg_duration_sec": 0.0,
            "bg_source": "upload",
            "bg_credit": src_path.name,
            "ken_burns": ken_burns or random.choice(KEN_BURNS_MODES),
            "bg_start_offset": 0.0,
            "bg_flip_x": False,
        }

    if ext in VIDEO_EXTS:
        bg_file, public_path, bg_dur = _normalize_video_to_dir(src_path, target_dir)
        cover_public = generate_cover_bg("video", bg_file, target_dir, 0.0, bg_dur)
        return {
            "bg_type": "video",
            "bg_public_path": public_path,
            "cover_bg_public_path": cover_public,
            "bg_duration_sec": round(bg_dur, 3),
            "bg_source": "upload",
            "bg_credit": src_path.name,
            "ken_burns": "zoom-in",
            "bg_start_offset": 0.0,
            "bg_flip_x": False,
        }

    raise ValueError(f"Định dạng file nền không hỗ trợ: {src_path.name}")


def _fetch_from_unsplash(
    preset: str,
    custom_query: Optional[str],
    target_dir: Path,
) -> Optional[Dict[str, Any]]:
    access_key = os.environ.get("UNSPLASH_ACCESS_KEY", "").strip()
    if not access_key:
        return None

    queries = []
    if custom_query and custom_query.strip():
        queries.append(custom_query.strip())
    queries.extend(UNSPLASH_QUERIES.get(preset, UNSPLASH_QUERIES["rainy-night"]))

    state = load_state()
    used_ids = set(state.get("used_unsplash_ids", []))
    headers = {"Authorization": f"Client-ID {access_key}", "Accept-Version": "v1"}

    chosen_photo: Optional[Dict[str, Any]] = None
    for query in queries:
        try:
            resp = requests.get(
                "https://api.unsplash.com/search/photos",
                params={"query": query, "orientation": "portrait", "per_page": 30, "content_filter": "high"},
                headers=headers,
                timeout=15,
            )
            if resp.status_code != 200:
                continue
            results = resp.json().get("results", []) or []
            fresh = [p for p in results if p.get("id") and p["id"] not in used_ids]
            pool = fresh if fresh else results
            if pool:
                chosen_photo = random.choice(pool[:12])
                break
        except Exception as exc:
            print(f"[fetch_bg] Lỗi Unsplash API: {exc}")

    if not chosen_photo:
        return None

    photo_id = str(chosen_photo["id"])
    raw_url = (chosen_photo.get("urls") or {}).get("raw") or (chosen_photo.get("urls") or {}).get("regular")
    if not raw_url:
        return None

    dl_loc = (chosen_photo.get("links") or {}).get("download_location")
    if dl_loc:
        try:
            requests.get(dl_loc, headers=headers, timeout=8)
        except Exception:
            pass

    sep = "&" if "?" in raw_url else "?"
    img_url = f"{raw_url}{sep}w=1440&h=2560&fit=crop&q=85"

    BG_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = BG_CACHE_DIR / f"unsplash_{photo_id}.jpg"
    try:
        img_resp = requests.get(img_url, timeout=30)
        img_resp.raise_for_status()
        cache_file.write_bytes(img_resp.content)
    except Exception as exc:
        print(f"[fetch_bg] Tải ảnh Unsplash thất bại: {exc}")
        return None

    cleanup_bg_cache()
    bg_file, public_path = _copy_image_to_dir(cache_file, target_dir)
    cover_public = generate_cover_bg("image", bg_file, target_dir)

    if photo_id not in used_ids:
        state["used_unsplash_ids"].append(photo_id)
        save_state(state)

    author = ((chosen_photo.get("user") or {}).get("name") or "Unsplash").strip()
    kb_mode = random.choice(KEN_BURNS_MODES)
    return {
        "bg_type": "image",
        "bg_public_path": public_path,
        "cover_bg_public_path": cover_public,
        "bg_duration_sec": 0.0,
        "bg_source": "unsplash",
        "bg_credit": f"Unsplash / {author} ({photo_id})",
        "ken_burns": kb_mode,
        "bg_start_offset": 0.0,
        "bg_flip_x": False,
    }


def _fetch_from_pixabay(
    preset: str,
    custom_query: Optional[str],
    audio_duration_sec: float,
    target_dir: Path,
) -> Optional[Dict[str, Any]]:
    api_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not api_key:
        return None

    queries = []
    if custom_query and custom_query.strip():
        queries.append(custom_query.strip())
    queries.extend(PIXABAY_QUERIES.get(preset, PIXABAY_QUERIES["rainy-night"]))

    state = load_state()
    used_ids = set(str(x) for x in state.get("used_pixabay_ids", []))
    chosen_hit: Optional[Dict[str, Any]] = None
    chosen_variant: Optional[Dict[str, Any]] = None

    for query in queries:
        try:
            resp = requests.get(
                "https://pixabay.com/api/videos/",
                params={"key": api_key, "q": query, "per_page": 50, "safesearch": "true"},
                timeout=15,
            )
            if resp.status_code != 200:
                continue
            hits = resp.json().get("hits", []) or []
            portrait_cands, landscape_cands = [], []
            for hit in hits:
                vid_id = str(hit.get("id", ""))
                duration = float(hit.get("duration") or 0.0)
                if not vid_id or duration < 8.0 or vid_id in used_ids:
                    continue
                videos_map = hit.get("videos") or {}
                for tier in ("large", "medium", "small"):
                    var = videos_map.get(tier)
                    if not var or not var.get("url"):
                        continue
                    w, h = int(var.get("width") or 0), int(var.get("height") or 0)
                    if h > w and h >= 720:
                        portrait_cands.append((hit, var))
                        break
                    if w >= 1280:
                        landscape_cands.append((hit, var))
                        break
            pool = portrait_cands if portrait_cands else landscape_cands
            if pool:
                chosen_hit, chosen_variant = random.choice(pool[:12])
                break
        except Exception as exc:
            print(f"[fetch_bg] Lỗi Pixabay API: {exc}")

    if not chosen_hit or not chosen_variant:
        return None

    vid_id = str(chosen_hit["id"])
    BG_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = BG_CACHE_DIR / f"pixabay_{vid_id}.mp4"
    try:
        with requests.get(str(chosen_variant["url"]), stream=True, timeout=45) as r:
            r.raise_for_status()
            with cache_file.open("wb") as f:
                for chunk in r.iter_content(chunk_size=1024 * 256):
                    if chunk:
                        f.write(chunk)
    except Exception as exc:
        print(f"[fetch_bg] Tải video Pixabay thất bại: {exc}")
        return None

    cleanup_bg_cache()
    bg_file, public_path, bg_dur = _normalize_video_to_dir(cache_file, target_dir)

    if vid_id not in used_ids:
        state["used_pixabay_ids"].append(vid_id)
        save_state(state)

    bg_start_offset = 0.0
    bg_flip_x = False
    if audio_duration_sec > 0 and bg_dur >= audio_duration_sec + 10.0:
        bg_start_offset = round(random.uniform(0.0, bg_dur - audio_duration_sec - 1.0), 2)
        bg_flip_x = random.choice([True, False])

    cover_public = generate_cover_bg("video", bg_file, target_dir, bg_start_offset, bg_dur)
    author = str(chosen_hit.get("user") or "Pixabay")
    return {
        "bg_type": "video",
        "bg_public_path": public_path,
        "cover_bg_public_path": cover_public,
        "bg_duration_sec": round(bg_dur, 3),
        "bg_source": "pixabay",
        "bg_credit": f"Pixabay / {author} ({vid_id})",
        "ken_burns": "zoom-in",
        "bg_start_offset": bg_start_offset,
        "bg_flip_x": bg_flip_x,
    }


def _fetch_from_local_library(
    preset: str,
    audio_duration_sec: float,
    target_dir: Path,
) -> Optional[Dict[str, Any]]:
    preset_dir = BG_LIBRARY_DIR / preset
    candidates: List[Path] = []
    if preset_dir.exists():
        candidates = sorted(
            [p for p in preset_dir.iterdir() if p.is_file() and p.suffix.lower() in (IMAGE_EXTS | VIDEO_EXTS)],
            key=lambda p: p.name.lower(),
        )
    if not candidates and BG_LIBRARY_DIR.exists():
        for other in PRESET_ORDER:
            other_dir = BG_LIBRARY_DIR / other
            if other_dir.exists():
                candidates.extend(
                    sorted(
                        [p for p in other_dir.iterdir() if p.is_file() and p.suffix.lower() in (IMAGE_EXTS | VIDEO_EXTS)],
                        key=lambda p: p.name.lower(),
                    )
                )
    if not candidates:
        return None

    state = load_state()
    last_used = (state.get("last_local_bg") or {}).get(preset, "")
    filtered = [p for p in candidates if p.name != last_used]
    chosen = random.choice(filtered if filtered else candidates)

    state.setdefault("last_local_bg", {})[preset] = chosen.name
    save_state(state)

    if chosen.suffix.lower() in IMAGE_EXTS:
        bg_file, public_path = _copy_image_to_dir(chosen, target_dir)
        cover_public = generate_cover_bg("image", bg_file, target_dir)
        return {
            "bg_type": "image",
            "bg_public_path": public_path,
            "cover_bg_public_path": cover_public,
            "bg_duration_sec": 0.0,
            "bg_source": "local",
            "bg_credit": f"Local / {chosen.name}",
            "ken_burns": random.choice(KEN_BURNS_MODES),
            "bg_start_offset": 0.0,
            "bg_flip_x": False,
        }

    bg_file, public_path, bg_dur = _normalize_video_to_dir(chosen, target_dir)
    bg_start_offset = 0.0
    bg_flip_x = False
    if audio_duration_sec > 0 and bg_dur >= audio_duration_sec + 10.0:
        bg_start_offset = round(random.uniform(0.0, bg_dur - audio_duration_sec - 1.0), 2)
        bg_flip_x = random.choice([True, False])

    cover_public = generate_cover_bg("video", bg_file, target_dir, bg_start_offset, bg_dur)
    return {
        "bg_type": "video",
        "bg_public_path": public_path,
        "cover_bg_public_path": cover_public,
        "bg_duration_sec": round(bg_dur, 3),
        "bg_source": "local",
        "bg_credit": f"Local / {chosen.name}",
        "ken_burns": "zoom-in",
        "bg_start_offset": bg_start_offset,
        "bg_flip_x": bg_flip_x,
    }


def fetch_background(
    preset: str = "rainy-night",
    bg_source: Optional[str] = None,
    image_query: Optional[str] = None,
    video_query: Optional[str] = None,
    audio_duration_sec: float = 0.0,
    target_dir: Path = REMOTION_ACTIVE_DIR,
) -> Dict[str, Any]:
    if preset not in PRESET_ORDER:
        preset = "rainy-night"

    source = (bg_source or os.environ.get("BG_SOURCE") or "auto").strip().lower()
    if source == "unsplash":
        order = ["unsplash", "local"]
    elif source == "pixabay":
        order = ["pixabay", "local"]
    elif source == "local":
        order = ["local"]
    else:
        # Ưu tiên video nền động Pixabay trước, fallback sang ảnh nghệ thuật Unsplash (Ken Burns) -> kho nội bộ
        order = ["pixabay", "unsplash", "local"]

    for step in order:
        result: Optional[Dict[str, Any]] = None
        if step == "unsplash":
            result = _fetch_from_unsplash(preset, image_query, target_dir)
        elif step == "pixabay":
            result = _fetch_from_pixabay(preset, video_query, audio_duration_sec, target_dir)
        elif step == "local":
            result = _fetch_from_local_library(preset, audio_duration_sec, target_dir)
        if result is not None:
            return result

    _clear_bg_in_dir(target_dir)
    return {
        "bg_type": "gradient",
        "bg_public_path": "",
        "cover_bg_public_path": "",
        "bg_duration_sec": 0.0,
        "bg_source": "gradient",
        "bg_credit": f"Dynamic Gradient ({preset})",
        "ken_burns": "zoom-in",
        "bg_start_offset": 0.0,
        "bg_flip_x": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Tự động chọn nền chill đa nguồn + trích cover_bg.jpg")
    parser.add_argument("--preset", choices=PRESET_ORDER, default="rainy-night")
    parser.add_argument("--bg-source", choices=["auto", "unsplash", "pixabay", "local"], default=None)
    parser.add_argument("--target-dir", type=Path, default=REMOTION_ACTIVE_DIR)
    parser.add_argument("--audio-duration", type=float, default=0.0)
    args = parser.parse_args()
    res = fetch_background(
        preset=args.preset,
        bg_source=args.bg_source,
        audio_duration_sec=args.audio_duration,
        target_dir=args.target_dir,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
