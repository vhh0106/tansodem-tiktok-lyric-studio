#!/usr/bin/env python3
"""
scripts/audio_downloader.py
---------------------------
Module tải nhạc & tìm kiếm bản phối bằng `yt-dlp` + FFmpeg cho kênh Tần Số Đêm:
1. `classify_url(url)`: nhận diện TikTok (kể cả vt.tiktok.com / vm.tiktok.com / tiktok.com/t/),
   YouTube (watch / youtu.be / music.youtube.com / shorts), SoundCloud;
   chặn link `/music/` hoặc `/tag/` của TikTok với thông báo tiếng Việt rõ ràng.
2. `download_audio(url, output_dir, preferred_filename=None)`:
   tải `bestaudio/best`, tách MP3 256kbps qua `FFmpegExtractAudio`, `noplaylist=True`,
   chống lỗi khóa Cookie trên Windows (tự retry không dùng cookie nếu lỗi cookie database),
   trích xuất `source_platform`, `source_url`, `duration`, `detected_title`, `detected_artist`,
   và `tiktok_sound_hint`.
3. `search_tracks(query, limit=5, preset=None)`:
   tìm nhanh 3–5 bản phối khớp tên bài bằng `ytsearch8:<query>` (`extract_flat=True`),
   lọc bỏ video dài > 420s và ngắn < 20s.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import yt_dlp
from dotenv import load_dotenv

SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPTS_DIR.parent
load_dotenv(PROJECT_ROOT / ".env", encoding="utf-8")

TIKTOK_MUSIC_TAG_ERROR = (
    "Đây là link trang âm thanh TikTok. Hãy bấm vào 1 video bất kỳ trong trang đó "
    "rồi copy link video dán vào đây."
)


def get_download_delay() -> float:
    raw = os.environ.get("YTDLP_DOWNLOAD_DELAY", "2.5").strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 2.5


def get_cookies_browser() -> str:
    val = os.environ.get("YTDLP_COOKIES_BROWSER", "").strip().lower()
    if val in ("chrome", "edge", "firefox", "brave", "chromium", "opera", "safari"):
        return val
    return ""


def sanitize_filename(name: str, max_len: int = 110) -> str:
    """Làm sạch tên file an toàn cho Windows/macOS/Linux, giữ nguyên tiếng Việt có dấu."""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", (name or "")).strip(" .")
    cleaned = re.sub(r"\s+", " ", cleaned)
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" .")
    return cleaned or "audio_track"


def format_duration_mmss(seconds: Optional[float]) -> str:
    if seconds is None or seconds <= 0:
        return "00:00"
    total = int(round(seconds))
    m, s = divmod(total, 60)
    return f"{m:02d}:{s:02d}"


def classify_url(url: str) -> Dict[str, Any]:
    """
    Nhận diện & kiểm tra link hợp lệ (TikTok / YouTube / SoundCloud).
    Ném ValueError kèm thông báo tiếng Việt nếu link không hợp lệ hoặc là link trang âm thanh TikTok.
    """
    raw = (url or "").strip()
    if not raw:
        raise ValueError("Link đang trống. Vui lòng dán link TikTok, YouTube hoặc SoundCloud.")

    if not re.match(r"^https?://", raw, flags=re.IGNORECASE):
        raw = "https://" + raw

    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower().split(":")[0]
    path = (parsed.path or "").lower()

    # 1. TikTok
    if host in ("vt.tiktok.com", "vm.tiktok.com") or host == "tiktok.com" or host.endswith(".tiktok.com"):
        if "/music/" in path or "/tag/" in path:
            raise ValueError(TIKTOK_MUSIC_TAG_ERROR)
        if host in ("vt.tiktok.com", "vm.tiktok.com") or "/video/" in path or "/t/" in path or "/photo/" in path:
            return {"platform": "tiktok", "url": raw, "valid": True}
        raise ValueError(
            "Link TikTok chưa đúng định dạng video. Hãy mở 1 video cụ thể rồi copy link (ví dụ tiktok.com/@.../video/... hoặc vt.tiktok.com/...)."
        )

    # 2. YouTube
    if host in ("youtu.be", "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"):
        if host == "youtu.be" and len(path.strip("/")) >= 5:
            return {"platform": "youtube", "url": raw, "valid": True}
        if path.startswith("/watch") or path.startswith("/shorts/") or path.startswith("/embed/") or path.startswith("/live/"):
            return {"platform": "youtube", "url": raw, "valid": True}
        raise ValueError("Link YouTube chưa trỏ đến 1 video/bài nhạc cụ thể (cần dạng watch?v=..., youtu.be/..., shorts/...).")

    # 3. SoundCloud
    if host == "soundcloud.com" or host.endswith(".soundcloud.com"):
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 1:
            return {"platform": "soundcloud", "url": raw, "valid": True}
        raise ValueError("Link SoundCloud chưa trỏ đến bài nhạc cụ thể.")

    raise ValueError(
        f"Nền tảng '{host or raw}' chưa được hỗ trợ. Chỉ hỗ trợ link TikTok, YouTube và SoundCloud."
    )


def _is_cookie_lock_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    keywords = (
        "could not copy",
        "cookie database",
        "cookiesfrombrowser",
        "failed to decrypt",
        "dpapi",
        "permission denied",
        "sqlite3",
        "keyring",
    )
    return any(k in msg for k in keywords)


def _extract_title_artist_and_hint(info: Dict[str, Any], platform: str) -> Dict[str, str]:
    raw_title = str(info.get("title") or "").strip()
    track = str(info.get("track") or "").strip()
    artist = str(info.get("artist") or info.get("creator") or info.get("uploader") or "").strip()

    detected_title = track or raw_title
    detected_artist = artist

    # Nếu title dạng "Ten Bai Hat - Ca Si" mà không có track riêng, tách ra gọn gàng
    if not track and " - " in raw_title:
        parts = raw_title.split(" - ", 1)
        left, right = parts[0].strip(), parts[1].strip()
        if left and right:
            detected_title = left
            detected_artist = right

    tiktok_sound_hint = ""
    if platform == "tiktok":
        if track and artist and artist.lower() not in track.lower():
            tiktok_sound_hint = f"{track} - {artist}"
        elif track:
            tiktok_sound_hint = track
        else:
            tiktok_sound_hint = raw_title

    return {
        "detected_title": detected_title,
        "detected_artist": detected_artist,
        "tiktok_sound_hint": tiktok_sound_hint,
    }


def _probe_duration_ffprobe(path: Path) -> float:
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if proc.returncode == 0:
            return float(proc.stdout.decode("utf-8", errors="replace").strip() or 0.0)
    except Exception:
        pass
    return 0.0


def download_audio(
    url: str,
    output_dir: Path,
    preferred_filename: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Tải & tách file MP3 256kbps chất lượng cao từ TikTok / YouTube / SoundCloud.
    Tự động retry không dùng cookie nếu gặp lỗi khóa Cookie trên Windows.
    """
    classified = classify_url(url)
    clean_url = classified["url"]
    platform = classified["platform"]

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    safe_pref = sanitize_filename(preferred_filename) if preferred_filename else ""
    outtmpl = str(out_dir / (f"{safe_pref}.%(ext)s" if safe_pref else "%(title).90s.%(ext)s"))

    def _build_opts(use_cookies: bool) -> Dict[str, Any]:
        opts: Dict[str, Any] = {
            "format": "bestaudio/best",
            "noplaylist": True,
            "outtmpl": outtmpl,
            "quiet": True,
            "no_warnings": True,
            "restrictfilenames": False,
            "windowsfilenames": True,
            "overwrites": True,
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "256",
                }
            ],
        }
        browser = get_cookies_browser() if use_cookies else ""
        if browser:
            opts["cookiesfrombrowser"] = (browser,)
        return opts

    use_cookies = bool(get_cookies_browser())
    info: Optional[Dict[str, Any]] = None
    cookie_warning = ""

    try:
        with yt_dlp.YoutubeDL(_build_opts(use_cookies=use_cookies)) as ydl:
            info = ydl.extract_info(clean_url, download=True)
    except Exception as exc:
        if use_cookies and _is_cookie_lock_error(exc):
            cookie_warning = (
                f"Cảnh báo: Trình duyệt '{get_cookies_browser()}' đang khóa file cookie ({exc}). "
                "Đã tự động thử tải lại không dùng cookie."
            )
            print(f"[downloader] {cookie_warning}")
            with yt_dlp.YoutubeDL(_build_opts(use_cookies=False)) as ydl:
                info = ydl.extract_info(clean_url, download=True)
        else:
            raise RuntimeError(f"Tải âm thanh thất bại ({platform}): {exc}") from exc

    if not isinstance(info, dict):
        raise RuntimeError("yt-dlp không trả về metadata hợp lệ.")

    # Xác định chính xác file .mp3 vừa xuất ra
    mp3_path: Optional[Path] = None
    if safe_pref and (out_dir / f"{safe_pref}.mp3").exists():
        mp3_path = out_dir / f"{safe_pref}.mp3"
    else:
        req_dl = info.get("requested_downloads") or []
        for entry in req_dl:
            fp = entry.get("filepath")
            if fp:
                cand = Path(fp).with_suffix(".mp3")
                if cand.exists():
                    mp3_path = cand
                    break
        if mp3_path is None:
            mp3s = sorted(out_dir.glob("*.mp3"), key=lambda p: p.stat().st_mtime, reverse=True)
            if mp3s:
                mp3_path = mp3s[0]

    if mp3_path is None or not mp3_path.exists():
        raise RuntimeError("Không tìm thấy file .mp3 sau khi yt-dlp trích xuất.")

    meta = _extract_title_artist_and_hint(info, platform)
    duration = float(info.get("duration") or 0.0) or _probe_duration_ffprobe(mp3_path)

    return {
        "mp3_path": str(mp3_path.resolve()),
        "filename": mp3_path.name,
        "source_platform": platform,
        "source_url": clean_url,
        "duration": round(duration, 2),
        "detected_title": meta["detected_title"],
        "detected_artist": meta["detected_artist"],
        "tiktok_sound_hint": meta["tiktok_sound_hint"],
        "cookie_warning": cookie_warning,
    }


def search_tracks(
    query: str,
    limit: int = 5,
    preset: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Tìm nhanh 3–5 bản phối khớp tên bài bằng yt-dlp (`ytsearch8:<query>`, `extract_flat=True`).
    Tự động loại bỏ video quá dài (> 420s — tránh bản tổng hợp 1 tiếng) và quá ngắn (< 20s).
    """
    q = (query or "").strip()
    if not q:
        return []

    low_q = q.lower()
    # Bổ sung từ khóa phụ nhẹ nhàng nếu tên bài chưa có chỉ dẫn audio/lofi/acoustic/lyrics
    if not any(k in low_q for k in ("audio", "lofi", "acoustic", "lyric", "lyrics", "remix", "cover")):
        if preset == "rainy-night":
            q_search = f"{q} lofi audio"
        elif preset == "warm-sunset":
            q_search = f"{q} acoustic audio"
        else:
            q_search = f"{q} audio"
    else:
        q_search = q

    opts: Dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "noplaylist": True,
    }

    with yt_dlp.YoutubeDL(opts) as ydl:
        res = ydl.extract_info(f"ytsearch10:{q_search}", download=False)

    entries = (res or {}).get("entries") or []
    filtered: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        vid_id = str(entry.get("id") or "").strip()
        if not vid_id or vid_id in seen_ids:
            continue

        dur = entry.get("duration")
        if dur is not None:
            try:
                dur_f = float(dur)
            except (TypeError, ValueError):
                dur_f = 0.0
            if dur_f > 420.0 or (0 < dur_f < 20.0):
                continue
        else:
            dur_f = 0.0

        url = str(entry.get("url") or "").strip()
        if not url.startswith("http"):
            url = f"https://www.youtube.com/watch?v={vid_id}"

        thumbs = entry.get("thumbnails") or []
        thumb = ""
        if isinstance(thumbs, list) and thumbs:
            thumb = str(thumbs[-1].get("url") or thumbs[0].get("url") or "")
        if not thumb:
            thumb = f"https://i.ytimg.com/vi/{vid_id}/hqdefault.jpg"

        seen_ids.add(vid_id)
        filtered.append(
            {
                "id": vid_id,
                "title": str(entry.get("title") or "").strip(),
                "channel": str(entry.get("channel") or entry.get("uploader") or "").strip(),
                "duration": round(dur_f, 1),
                "duration_text": format_duration_mmss(dur_f),
                "url": url,
                "thumbnail": thumb,
            }
        )
        if len(filtered) >= max(1, min(limit, 5)):
            break

    return filtered


def update_ytdlp_package() -> Dict[str, Any]:
    """Cập nhật nhanh `yt-dlp` trong `.venv` hiện tại."""
    proc = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--upgrade", "--no-cache-dir", "yt-dlp"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    ver_proc = subprocess.run(
        [sys.executable, "-c", "import yt_dlp; print(yt_dlp.version.__version__)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return {
        "ok": proc.returncode == 0,
        "version": ver_proc.stdout.strip() or yt_dlp.version.__version__,
        "output": proc.stdout[-800:],
    }
