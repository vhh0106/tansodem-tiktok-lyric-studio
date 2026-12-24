#!/usr/bin/env python3
"""
scripts/render_engine.py
------------------------
Bộ điều phối Render siêu tốc dùng chung cho cả Web Batch Queue và CLI (`run_auto.py`):
- Pre-bundle thông minh dựa trên hash `mtime` của `remotion/src/` và `remotion/package.json`.
  Từ bài thứ 2 trở đi bỏ qua hoàn toàn bước bundle!
- Đồng bộ tài nguyên của job (`audio.mp3`, `bg.*`, `cover_bg.jpg`) và `assets/brand/logo.png`
  vào `remotion/build/active/` & `remotion/build/brand/` trước mỗi lần render.
- Truyền props động bằng `--props=<path_to_job.json>`.
- 2 chế độ tốc độ cao (`--image-format=jpeg`):
  1. `final` (1080p chuẩn TikTok): `--scale=1`, `--jpeg-quality=92`, `--crf=20`,
     xuất MP4 + ảnh bìa `TikTokCover` PNG (1080x1920) + `_tiktok_caption.txt` + tăng `series_counters`.
  2. `draft` (nháp 720p): `--scale=0.666667` (720x1280), `--jpeg-quality=78`, `--crf=27`,
     `--x264-preset=ultrafast` (CPU), `"is_draft": true`, bỏ qua ảnh bìa/caption và KHÔNG tăng `series_counters`.
- Hỗ trợ `render_cover_only()` để xuất lại riêng ảnh bìa trong ~2 giây.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from brand_config import BRAND_LOGO_PATH, format_series_badge, has_brand_logo  # noqa: E402
from generate_caption import write_caption_file  # noqa: E402
from hw_profile import detect_hardware_profile  # noqa: E402
from init_ambience import GRAIN_PNG_PATH, ensure_grain_texture  # noqa: E402
from prepare import (  # noqa: E402
    OUTPUT_DIR,
    REMOTION_DIR,
    sanitize_filename_stem,
    sync_job_assets_to_dir,
)
from state_manager import commit_series_episode, peek_next_episode  # noqa: E402

REMOTION_BUILD_DIR = REMOTION_DIR / "build"
BUNDLE_HASH_FILE = REMOTION_BUILD_DIR / ".src_hash"


def _npx_executable() -> str:
    if platform.system().lower().startswith("win"):
        return shutil.which("npx.cmd") or shutil.which("npx") or "npx.cmd"
    return shutil.which("npx") or "npx"


def compute_remotion_source_hash() -> str:
    """Tính hash dựa trên đường dẫn tương đối & mtime của toàn bộ remotion/src/ và package.json."""
    h = hashlib.sha256()
    pkg_json = REMOTION_DIR / "package.json"
    if pkg_json.exists():
        st = pkg_json.stat()
        h.update(f"package.json:{st.st_mtime_ns}:{st.st_size}\n".encode("utf-8"))

    src_dir = REMOTION_DIR / "src"
    if src_dir.exists():
        for p in sorted(src_dir.rglob("*")):
            if not p.is_file():
                continue
            # Bỏ qua current_job.json vì job được truyền qua --props động!
            if p.name == "current_job.json":
                continue
            rel = p.relative_to(REMOTION_DIR).as_posix()
            st = p.stat()
            h.update(f"{rel}:{st.st_mtime_ns}:{st.st_size}\n".encode("utf-8"))
    return h.hexdigest()


def _ensure_default_current_job_json() -> None:
    """
    Đảm bảo `remotion/src/data/current_job.json` luôn tồn tại trước khi `remotion bundle` chạy
    (vì `Root.tsx` import tĩnh file này làm fallback cho Remotion Studio).
    """
    cur_job = REMOTION_DIR / "src" / "data" / "current_job.json"
    if cur_job.exists():
        return
    cur_job.parent.mkdir(parents=True, exist_ok=True)
    stub = {
        "outputStem": "default",
        "songTitle": "Tần Số Đêm",
        "artist": "@tansodem.fm",
        "durationInSeconds": 10,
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
        "channel_handle": "@tansodem.fm",
        "show_watermark": True,
        "watermark_position": "bottom-safe",
        "watermark_opacity": 0.38,
        "show_outro": True,
        "outro_duration": 2.2,
        "outro_text": "Ghé lại Tần Số Đêm mỗi tối 22h nhé.",
        "lyrics": [],
    }
    cur_job.write_text(json.dumps(stub, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ensure_remotion_bundle(
    force_rebundle: bool = False,
    on_log: Optional[Callable[[str], None]] = None,
) -> tuple[Path, bool]:
    """
    Đảm bảo bản Pre-bundle `remotion/build/` đã tồn tại và khớp mã nguồn.
    Trả về `(build_dir, did_rebundle)`.
    """
    ensure_grain_texture()
    _ensure_default_current_job_json()
    current_hash = compute_remotion_source_hash()

    if (
        not force_rebundle
        and REMOTION_BUILD_DIR.exists()
        and (REMOTION_BUILD_DIR / "index.html").exists()
        and BUNDLE_HASH_FILE.exists()
        and BUNDLE_HASH_FILE.read_text(encoding="utf-8").strip() == current_hash
    ):
        if on_log:
            on_log("[render_engine] Tái sử dụng bản Pre-bundle remotion/build/ (bỏ qua bước bundle!)")
        return REMOTION_BUILD_DIR, False

    npx = _npx_executable()
    if on_log:
        on_log("[render_engine] Đang Pre-bundle dự án Remotion vào remotion/build/ ...")
    started = time.time()
    proc = subprocess.run(
        [npx, "remotion", "bundle", "src/index.ts", "--out-dir", "build"],
        cwd=str(REMOTION_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Remotion bundle thất bại ({proc.returncode}):\n{proc.stdout[-1500:]}")

    BUNDLE_HASH_FILE.write_text(current_hash + "\n", encoding="utf-8")
    elapsed = time.time() - started
    if on_log:
        on_log(f"[render_engine] Pre-bundle hoàn tất trong {elapsed:.1f}s!")
    return REMOTION_BUILD_DIR, True


def _sync_assets_into_build(job_dir: Path) -> None:
    """Chép nhanh tài nguyên job (`active/`), `brand/logo.png`, `fx/grain.png` vào `remotion/build/public/`."""
    build_public = REMOTION_BUILD_DIR / "public"
    sync_job_assets_to_dir(
        job_dir=job_dir,
        target_active_dir=build_public / "active",
        target_brand_dir=build_public / "brand",
    )
    # Bảo đảm fx/grain.png luôn có trong build/public/fx/
    if GRAIN_PNG_PATH.exists():
        fx_dir = build_public / "fx"
        fx_dir.mkdir(parents=True, exist_ok=True)
        dest_grain = fx_dir / "grain.png"
        if not dest_grain.exists():
            shutil.copy2(GRAIN_PNG_PATH, dest_grain)


def _resolve_render_hw_flags(
    concurrency_override: Optional[int] = None,
    eco_mode: bool = False,
    hw_accel_override: str = "auto",
) -> Dict[str, Any]:
    prof = detect_hardware_profile(force=False, run_smoke_test=True)
    if concurrency_override is not None and concurrency_override > 0:
        concurrency = int(concurrency_override)
    elif eco_mode:
        concurrency = int(prof.get("eco_concurrency", 1))
    else:
        concurrency = int(prof.get("recommended_concurrency", 2))

    if hw_accel_override == "off":
        gl = "swangle"
        hw_accel = "disable"
        use_cpu_enc = True
    else:
        gl = str(prof.get("gl", "swangle"))
        hw_accel = str(prof.get("hardware_acceleration", "disable"))
        use_cpu_enc = bool(prof.get("use_cpu_encoding", True))

    return {
        "concurrency": max(1, concurrency),
        "gl": gl,
        "hw_accel": hw_accel,
        "use_cpu_encoding": use_cpu_enc,
        "profile": prof,
    }


def render_cover_only(
    job: Dict[str, Any],
    job_dir: Path,
    output_dir: Path = OUTPUT_DIR,
    force_rebundle: bool = False,
    hw_accel_override: str = "auto",
    on_log: Optional[Callable[[str], None]] = None,
) -> Path:
    """Xuất nhanh riêng ảnh bìa 1080x1920 (`TikTokCover`) từ bản Pre-bundle (~2 giây)."""
    build_dir, _ = ensure_remotion_bundle(force_rebundle=force_rebundle, on_log=on_log)
    _sync_assets_into_build(job_dir)
    hw = _resolve_render_hw_flags(hw_accel_override=hw_accel_override)

    output_dir.mkdir(parents=True, exist_ok=True)
    output_stem = sanitize_filename_stem(job.get("outputStem") or "tiktok_video")
    cover_png = output_dir / f"{output_stem}_tiktok_cover.png"

    props_copy = dict(job)
    props_copy["has_logo"] = has_brand_logo()
    props_copy["logoPublicPath"] = "brand/logo.png" if has_brand_logo() else ""

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", encoding="utf-8", delete=False
    ) as tf:
        json.dump(props_copy, tf, ensure_ascii=False)
        props_path = Path(tf.name)

    try:
        npx = _npx_executable()
        cmd = [
            npx,
            "remotion",
            "still",
            str(build_dir),
            "TikTokCover",
            str(cover_png.resolve()),
            f"--props={props_path}",
            f"--gl={hw['gl']}",
            "--image-format=png",
        ]
        if on_log:
            on_log(f"[cover] Đang xuất ảnh bìa 1080x1920 -> {cover_png.name} ...")
        proc = subprocess.run(
            cmd,
            cwd=str(REMOTION_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode != 0 or not cover_png.exists():
            raise RuntimeError(f"Xuất ảnh bìa thất bại ({proc.returncode}):\n{proc.stdout[-1000:]}")
        if on_log:
            on_log(f"[cover] Đã xuất ảnh bìa -> {cover_png.name}")
        return cover_png
    finally:
        try:
            props_path.unlink()
        except OSError:
            pass


def render_job(
    job: Dict[str, Any],
    job_dir: Path,
    quality: str = "final",  # "final" | "draft"
    output_dir: Path = OUTPUT_DIR,
    concurrency: Optional[int] = None,
    eco_mode: bool = False,
    hw_accel: str = "auto",
    force_rebundle: bool = False,
    send_telegram: Optional[bool] = None,
    on_progress: Optional[Callable[[int, str], None]] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """
    Render 1 job từ bản Pre-bundle kèm `--props`:
    - `final`: 1080x1920 JPEG q92 CRF 20 -> xuất MP4 + Cover PNG (nếu bật) + Caption TXT -> tăng `series_counters`.
    - `draft`: 720x1280 (`--scale=0.666667`) JPEG q78 CRF 27 ultrafast + `is_draft=true` -> KHÔNG cover/caption, KHÔNG tăng `series_counters`.
    """
    is_draft = quality == "draft"
    started_at = time.time()

    if on_progress:
        on_progress(2, "Kiểm tra Pre-bundle & phần cứng...")

    build_dir, did_rebundle = ensure_remotion_bundle(force_rebundle=force_rebundle, on_log=on_log)
    hw = _resolve_render_hw_flags(
        concurrency_override=concurrency,
        eco_mode=eco_mode,
        hw_accel_override=hw_accel,
    )

    # Cập nhật số tập Series mới nhất ngay trước lúc render (tránh trùng số tập trong Batch Queue)
    props_for_render = dict(job)
    series_id = str(props_for_render.get("series_id") or "none")
    ep_override = props_for_render.get("episode_override")
    if series_id != "none":
        if ep_override is not None and int(ep_override) > 0:
            effective_episode = int(ep_override)
        else:
            effective_episode = peek_next_episode(series_id)
        props_for_render["episode"] = effective_episode
        props_for_render["series_badge"] = format_series_badge(series_id, effective_episode)
    else:
        effective_episode = 0
        props_for_render["episode"] = 0
        props_for_render["series_badge"] = ""

    props_for_render["is_draft"] = is_draft
    props_for_render["has_logo"] = has_brand_logo()
    props_for_render["logoPublicPath"] = "brand/logo.png" if has_brand_logo() else ""

    # Đồng bộ tài nguyên của job vào thư mục build/
    _sync_assets_into_build(job_dir)

    output_dir.mkdir(parents=True, exist_ok=True)
    output_stem = sanitize_filename_stem(props_for_render.get("outputStem") or "tiktok_video")
    if is_draft:
        output_mp4 = output_dir / f"{output_stem}_draft_720p.mp4"
    else:
        output_mp4 = output_dir / f"{output_stem}_tiktok.mp4"

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", encoding="utf-8", delete=False
    ) as tf:
        json.dump(props_for_render, tf, ensure_ascii=False)
        props_path = Path(tf.name)

    try:
        npx = _npx_executable()
        cmd = [
            npx,
            "remotion",
            "render",
            str(build_dir),
            "TikTokLyric",
            str(output_mp4.resolve()),
            f"--props={props_path}",
            "--codec=h264",
            "--audio-codec=aac",
            "--audio-bitrate=192k",
            "--pixel-format=yuv420p",
            "--image-format=jpeg",
            f"--concurrency={hw['concurrency']}",
            f"--gl={hw['gl']}",
            f"--hardware-acceleration={hw['hw_accel']}",
            "--overwrite",
        ]
        if is_draft:
            cmd += ["--scale=0.6666666666666666", "--jpeg-quality=78", "--crf=27"]
            if hw["use_cpu_encoding"]:
                cmd += ["--x264-preset=ultrafast"]
        else:
            cmd += ["--scale=1", "--jpeg-quality=92", "--crf=20"]
            if hw["use_cpu_encoding"]:
                cmd += ["--x264-preset=fast"]

        if on_log:
            gpu_label = hw["profile"].get("gpu_name", "CPU") if hw["hw_accel"] != "disable" else "CPU (Software GL)"
            on_log(
                f"[render_engine] Bắt đầu render ({'Nháp 720p' if is_draft else 'Chuẩn 1080p'} | "
                f"{gpu_label} | gl={hw['gl']} | hw={hw['hw_accel']} | concurrency={hw['concurrency']}) -> {output_mp4.name}"
            )
        if on_progress:
            on_progress(6, f"Đang render {'nháp 720p' if is_draft else 'chuẩn 1080p'} ({hw['gl']})...")

        popen_kwargs: Dict[str, Any] = {}
        if os.name == "nt" and eco_mode:
            popen_kwargs["creationflags"] = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000)

        proc = subprocess.Popen(
            cmd,
            cwd=str(REMOTION_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **popen_kwargs,
        )

        last_lines = []
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            last_lines.append(line)
            if len(last_lines) > 40:
                last_lines.pop(0)
            if on_log:
                on_log(line)

            m_render = re.search(r"Rendered\s+(\d+)/(\d+)", line)
            if m_render and on_progress:
                cur, tot = int(m_render.group(1)), max(1, int(m_render.group(2)))
                pct = 8 + int((cur / tot) * 74)
                on_progress(min(82, pct), f"Đang render khung hình ({cur}/{tot})...")
                continue

            m_enc = re.search(r"Encoded\s+(\d+)/(\d+)", line)
            if m_enc and on_progress:
                cur, tot = int(m_enc.group(1)), max(1, int(m_enc.group(2)))
                pct = 82 + int((cur / tot) * 12)
                on_progress(min(94, pct), f"Đang nén H.264 + AAC 192kbps ({cur}/{tot})...")

        rc = proc.wait()
        if rc != 0 or not output_mp4.exists():
            tail = "\n".join(last_lines[-15:])
            raise RuntimeError(f"Remotion render thất bại (mã {rc}):\n{tail}")

        cover_filename = ""
        caption_filename = ""
        caption_data: Optional[Dict[str, Any]] = None

        if not is_draft:
            # 1. Xuất ảnh bìa lưới 3 cột 1080x1920 (nếu bật)
            if props_for_render.get("export_cover", True):
                if on_progress:
                    on_progress(95, "Đang xuất ảnh bìa lưới 3 cột (1080x1920)...")
                cover_path = render_cover_only(
                    job=props_for_render,
                    job_dir=job_dir,
                    output_dir=output_dir,
                    force_rebundle=False,
                    hw_accel_override=hw_accel,
                    on_log=on_log,
                )
                cover_filename = cover_path.name

            # 2. Sinh file Caption + Hashtag SEO + Bình luận ghim chuẩn Series
            if on_progress:
                on_progress(98, "Đang tạo Caption & Bình luận ghim...")
            cap_path, caption_data = write_caption_file(
                output_stem=output_stem,
                song_title=props_for_render.get("songTitle", ""),
                artist=props_for_render.get("artist", ""),
                preset=props_for_render.get("preset", "rainy-night"),
                lyrics=props_for_render.get("lyrics", []),
                series_id=series_id,
                episode=effective_episode,
                requester=props_for_render.get("requester", ""),
                custom_caption_opener=props_for_render.get("custom_caption_opener", ""),
                pinned_comment_override=props_for_render.get("pinned_comment_override"),
                output_dir=output_dir,
            )
            caption_filename = cap_path.name

            # 3. CHỈ tăng series_counters sau khi render bản final 1080p thành công!
            if series_id != "none":
                commit_series_episode(series_id, effective_episode)

        elapsed = round(time.time() - started_at, 2)

        telegram_status = "skipped"
        telegram_sent_at = ""
        telegram_error = ""

        # 4. Tự động gửi trọn gói sang Telegram CHỈ KHI render bản final 1080p (cô lập lỗi nghiêm ngặt)
        if not is_draft:
            try:
                from telegram_notifier import send_job_package, should_auto_send

                if should_auto_send(override=send_telegram):
                    if on_progress:
                        on_progress(99, "Đang gửi trọn gói sang Telegram...")
                    tg_res = send_job_package(
                        job_data=props_for_render,
                        output_files={
                            "video_filename": output_mp4.name,
                            "video_path": str(output_mp4),
                            "cover_filename": cover_filename,
                            "cover_path": str(output_dir / cover_filename) if cover_filename else "",
                            "caption_filename": caption_filename,
                            "caption_path": str(output_dir / caption_filename) if caption_filename else "",
                            "caption": caption_data,
                            "render_seconds": elapsed,
                            "episode": effective_episode,
                            "series_badge": props_for_render.get("series_badge", ""),
                        },
                        on_log=on_log,
                    )
                    if tg_res.get("ok"):
                        telegram_status = "sent"
                        telegram_sent_at = str(tg_res.get("sent_at") or "")
                    elif tg_res.get("skipped"):
                        telegram_status = "skipped"
            except Exception as tg_exc:
                telegram_status = "failed"
                telegram_error = str(tg_exc)
                if on_log:
                    on_log(f"[Telegram] Cảnh báo (không ảnh hưởng file đã xuất): {tg_exc}")

        if on_progress:
            on_progress(100, f"Hoàn tất trong {elapsed:.1f} giây!")

        # Lưu lại số tập thực tế & trạng thái Telegram vào job.json của job_dir (nếu là final)
        if not is_draft and (job_dir / "job.json").exists():
            props_for_render["is_draft"] = False
            props_for_render["telegram_status"] = telegram_status
            props_for_render["telegram_sent_at"] = telegram_sent_at
            props_for_render["telegram_error"] = telegram_error
            (job_dir / "job.json").write_text(
                json.dumps(props_for_render, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

        return {
            "quality": quality,
            "did_rebundle": did_rebundle,
            "render_seconds": elapsed,
            "concurrency": hw["concurrency"],
            "gl": hw["gl"],
            "episode": effective_episode,
            "series_badge": props_for_render.get("series_badge", ""),
            "video_filename": output_mp4.name,
            "video_path": str(output_mp4),
            "cover_filename": cover_filename,
            "caption_filename": caption_filename,
            "caption": caption_data,
            "telegram_status": telegram_status,
            "telegram_sent_at": telegram_sent_at,
            "telegram_error": telegram_error,
        }
    finally:
        try:
            props_path.unlink()
        except OSError:
            pass
