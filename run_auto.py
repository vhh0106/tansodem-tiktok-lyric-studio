#!/usr/bin/env python3
"""
run_auto.py — Studio Pro CLI (1-Click Batch Mode)
-------------------------------------------------
Quét hàng loạt thư mục `input/`, tự động chạy trọn gói:
  prepare (2-pass -14 LUFS + stable-ts + ambient mix + fetch_bg + cover_bg)
  -> render_engine (Pre-bundle + HW profile + 1080p final hoặc 720p draft + Cover 3:4 + Caption 20-comment)
  -> chuyển file gốc sang `processed/` (chỉ khi xuất `final`).
"""

from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

PROJECT_ROOT = Path(__file__).resolve().parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from brand_config import (  # noqa: E402
    GOLDEN_HOURS_BY_PRESET,
    PRESET_ORDER,
    SERIES_CONFIG,
)
from generate_caption import format_caption_txt  # noqa: E402
from prepare import (  # noqa: E402
    CURRENT_JOB_PATH,
    DEFAULT_LYRIC_OFFSET,
    INPUT_DIR,
    OUTPUT_DIR,
    PROCESSED_DIR,
    REMOTION_ACTIVE_DIR,
    REMOTION_BRAND_DIR,
    REMOTION_DIR,
    InputJob,
    discover_jobs,
    prepare_job,
    sync_job_assets_to_dir,
)
from audio_downloader import (  # noqa: E402
    download_audio,
    get_download_delay,
)
from render_engine import render_job  # noqa: E402
from schedule_matcher import (  # noqa: E402
    build_schedule_overrides,
    export_schedule_csv,
    load_launch_plan,
    match_filename_to_slot,
)


def _npx_executable() -> str:
    if platform.system().lower().startswith("win"):
        return shutil.which("npx.cmd") or shutil.which("npx") or "npx.cmd"
    return shutil.which("npx") or "npx"


def _check_environment() -> None:
    for tool in ("ffmpeg", "ffprobe", "node"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"Không tìm thấy '{tool}' trên PATH.")
    if not (REMOTION_DIR / "node_modules").exists():
        raise RuntimeError(f"Chưa cài thư viện Node trong {REMOTION_DIR}.")


def _unique_dest(directory: Path, filename: str) -> Path:
    dest = directory / filename
    if not dest.exists():
        return dest
    stamp = time.strftime("%Y%m%d_%H%M%S")
    cand = directory / f"{dest.stem}_{stamp}{dest.suffix}"
    i = 1
    while cand.exists():
        cand = directory / f"{dest.stem}_{stamp}_{i}{dest.suffix}"
        i += 1
    return cand


def _move_to_processed(files: List[Path]) -> None:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    for src in files:
        if not src.exists():
            continue
        dest = _unique_dest(PROCESSED_DIR, src.name)
        shutil.move(str(src), str(dest))
        print(f"[auto] Đã chuyển '{src.name}' -> processed/{dest.name}")


def _build_brand_overrides(args: argparse.Namespace) -> Dict[str, Any]:
    ov: Dict[str, Any] = {}
    if args.channel:
        ov["channel_handle"] = args.channel
    if args.no_watermark:
        ov["show_watermark"] = False
    if args.watermark_pos:
        ov["watermark_position"] = args.watermark_pos
    if args.no_outro:
        ov["show_outro"] = False
    if args.outro_text is not None:
        ov["outro_text"] = args.outro_text
    if args.outro_duration is not None:
        ov["outro_duration"] = args.outro_duration
    return ov


def _write_cli_batch_summary(completed: List[Dict[str, Any]]) -> None:
    if len(completed) < 2:
        return
    stamp = time.strftime("%Y%m%d_%H%M")
    summary_path = OUTPUT_DIR / f"TONG_HOP_HANG_DOI_{stamp}.txt"
    lines = [
        "========================================================================",
        f"  LỊCH ĐĂNG & TỔNG HỢP LÔ XUẤT TẦN SỐ ĐÊM ({len(completed)} BÀI)",
        f"  Xuất lúc: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        "========================================================================",
        "",
    ]
    for idx, rec in enumerate(completed, start=1):
        preset = rec.get("preset", "rainy-night")
        golden = rec.get("scheduled_time") or GOLDEN_HOURS_BY_PRESET.get(preset, "21:30 – 23:00")
        day_str = f"Ngày {rec['scheduled_day']:02d} | " if rec.get("scheduled_day") else ""
        lines.extend([
            "------------------------------------------------------------------------",
            f"BÀI #{idx:02d}: {day_str}{rec['output_stem']} | Series: {rec.get('series_badge') or 'Độc lập'} | Preset: {preset}",
            f"Khung giờ vàng gợi ý: {golden}",
            f"Video  : {rec['video_filename']}",
            f"Ảnh bìa: {rec.get('cover_filename') or '(không xuất)'}",
            f"Caption: {rec.get('caption_filename') or ''}",
            "",
            format_caption_txt(rec["caption"]) if rec.get("caption") else "",
            "",
        ])
    summary_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"[auto] Đã xuất file tổng hợp lịch đăng -> {summary_path.name}")
    return summary_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Tần Số Đêm — Studio Pro CLI (1-Click Batch + Pre-bundle Engine)"
    )
    parser.add_argument("--preview", action="store_true", help="Mở Remotion Studio xem trước (không tăng số tập Series).")
    parser.add_argument(
        "--use-launch-plan",
        action="store_true",
        help="Tự động khớp file trong input/ với config/launch_plan_15days.json, sắp xếp theo Ngày và xuất LICH_DANG_15_NGAY.csv.",
    )
    parser.add_argument(
        "--download-url",
        type=str,
        default=None,
        help="Tải 1 link TikTok/YouTube/SoundCloud thành MP3 256k vào input/ rồi chạy tự động.",
    )
    parser.add_argument(
        "--urls-file",
        type=Path,
        default=None,
        help="Đọc danh sách link (mỗi dòng 1 link), tải toàn bộ MP3 vào input/ với độ trễ an toàn rồi chạy tự động.",
    )
    parser.add_argument("--preset", choices=["auto", *PRESET_ORDER], default="auto")
    parser.add_argument("--bg-source", choices=["auto", "unsplash", "pixabay", "local", "upload"], default="auto")
    parser.add_argument("--lyric-mode", choices=["word-glow", "line-fade", "code-editor"], default="word-glow")
    parser.add_argument("--no-visualizer", action="store_true")
    parser.add_argument("--video-caption", type=str, default="", help="Caption hiển thị trực tiếp trên video (trống = tự sinh theo bài hát).")
    parser.add_argument("--no-video-caption", action="store_true", help="Ẩn caption trên video.")
    parser.add_argument("--offset", type=float, default=DEFAULT_LYRIC_OFFSET)
    parser.add_argument("--model", type=str, default=None)
    # Series & Cover
    parser.add_argument("--series", choices=list(SERIES_CONFIG.keys()), default="none")
    parser.add_argument("--episode", type=int, default=None, help="Ép số tập cụ thể (mặc định tự tăng).")
    parser.add_argument("--requester", type=str, default="", help="Tên người yêu cầu cho Series theo-yeu-cau.")
    parser.add_argument("--no-series-badge", action="store_true")
    parser.add_argument("--no-cover", action="store_true")
    # Audio mastering & ambience
    parser.add_argument("--target-lufs", type=float, default=-14.0)
    parser.add_argument("--fade-in", type=float, default=0.8)
    parser.add_argument("--fade-out", type=float, default=2.2)
    parser.add_argument("--no-audio-master", action="store_true")
    parser.add_argument("--ambient", choices=["auto", "rain", "vinyl", "waves", "none"], default="auto")
    parser.add_argument("--ambient-volume", type=float, default=0.12)
    # Brand & Outro
    parser.add_argument("--channel", type=str, default=None)
    parser.add_argument("--no-watermark", action="store_true")
    parser.add_argument("--watermark-pos", choices=["bottom-safe", "top-left"], default=None)
    parser.add_argument("--no-outro", action="store_true")
    parser.add_argument("--outro-text", type=str, default=None)
    parser.add_argument("--outro-duration", type=float, default=None)
    # Render Performance
    parser.add_argument("--quality", choices=["final", "draft"], default="final")
    parser.add_argument("--concurrency", type=int, default=None)
    parser.add_argument("--eco", action="store_true", help="Chế độ êm máy (giảm 50% luồng render).")
    parser.add_argument("--hw-accel", choices=["auto", "off"], default="auto")
    parser.add_argument("--force-rebundle", action="store_true")
    # Telegram Bot Notifier
    parser.add_argument("--send-telegram", action="store_true", help="Ép gửi trọn gói sang Telegram sau khi render final 1080p.")
    parser.add_argument("--no-telegram", action="store_true", help="Tắt tự động gửi Telegram ở lượt chạy này.")
    parser.add_argument("--test-telegram", action="store_true", help="Chỉ kiểm tra kết nối Telegram Bot rồi thoát.")

    args = parser.parse_args()

    if args.test_telegram:
        from telegram_notifier import test_connection

        res = test_connection()
        if res.get("ok"):
            print(f"[Telegram] Kết nối thành công! Bot: @{res.get('bot_username') or 'bot'}")
            return 0
        print(f"[Telegram] Kết nối thất bại: {res.get('error')}", file=sys.stderr)
        return 1

    tg_override: Optional[bool] = None
    if args.no_telegram:
        tg_override = False
    elif args.send_telegram:
        tg_override = True

    try:
        _check_environment()
    except Exception as exc:
        print(f"[LỖI MÔI TRƯỜNG] {exc}", file=sys.stderr)
        return 1

    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    # Nếu có --download-url hoặc --urls-file: tải MP3 256k vào input/ trước với độ trễ an toàn
    urls_to_dl: List[str] = []
    if args.download_url and args.download_url.strip():
        urls_to_dl.append(args.download_url.strip())
    if args.urls_file is not None:
        if not args.urls_file.exists():
            print(f"[LỖI] Không tìm thấy file danh sách link: {args.urls_file}", file=sys.stderr)
            return 1
        for line in args.urls_file.read_text(encoding="utf-8-sig").splitlines():
            u = line.strip()
            if u and not u.startswith("#"):
                urls_to_dl.append(u)

    if urls_to_dl:
        delay = get_download_delay()
        print(f"[download] Bắt đầu tải {len(urls_to_dl)} link vào input/ (độ trễ {delay}s/link)...")
        for i, u in enumerate(urls_to_dl, start=1):
            try:
                meta = download_audio(u, INPUT_DIR)
                hint = f" | TikTok sound: {meta['tiktok_sound_hint']}" if meta.get("tiktok_sound_hint") else ""
                print(f"[download] ({i}/{len(urls_to_dl)}) OK -> {meta['filename']} ({meta['duration']}s){hint}")
            except Exception as exc:
                print(f"[download] ({i}/{len(urls_to_dl)}) LỖI: {exc}", file=sys.stderr)
            if i < len(urls_to_dl) and delay > 0:
                time.sleep(delay)

    jobs = discover_jobs(INPUT_DIR)
    brand_ov = _build_brand_overrides(args)

    if args.preview:
        if jobs:
            with tempfile.TemporaryDirectory(prefix="cli_preview_") as td:
                jdir = Path(td)
                prepare_job(
                    jobs[0],
                    job_dir=jdir,
                    preset=args.preset,
                    bg_source=args.bg_source,
                    lyric_mode=args.lyric_mode,
                    show_visualizer=not args.no_visualizer,
                    show_video_caption=not args.no_video_caption,
                    video_caption=args.video_caption,
                    offset_sec=args.offset,
                    whisper_model=args.model,
                    series_id=args.series,
                    episode_override=args.episode,
                    show_series_badge=not args.no_series_badge,
                    requester=args.requester,
                    export_cover=not args.no_cover,
                    enable_audio_master=not args.no_audio_master,
                    target_lufs=args.target_lufs,
                    fade_in=args.fade_in,
                    fade_out=args.fade_out,
                    ambient_type=args.ambient,
                    ambient_volume=args.ambient_volume,
                    brand_overrides=brand_ov,
                    commit_state=False,
                    sync_to_remotion_public=True,
                )
        elif not CURRENT_JOB_PATH.exists():
            print("[preview] Thư mục input/ trống và chưa có current_job.json.")
            return 1
        return subprocess.run([_npx_executable(), "remotion", "studio", "src/index.ts"], cwd=str(REMOTION_DIR)).returncode

    if not jobs:
        print("============================================================")
        print("  Thư mục 'input/' hiện đang trống!")
        print("  Thả nhạc (.mp3/.wav), video (.mp4/.mov) hoặc cặp nền + nhạc")
        print("  (tùy chọn kèm lời .txt) vào 'input/' rồi chạy lại.")
        print("============================================================")
        return 0

    # Nếu bật --use-launch-plan: khớp từng file với config/launch_plan_15days.json & sắp xếp theo Ngày tăng dần
    job_pairs: List[tuple[InputJob, Optional[Dict[str, Any]]]] = []
    if args.use_launch_plan:
        plan = load_launch_plan()
        used_slots: Set[str] = set()
        for j in jobs:
            cand = (j.audio_path.name if j.audio_path else (j.video_or_bg_path.name if j.video_or_bg_path else j.output_stem))
            slot = match_filename_to_slot(cand, plan=plan, used_slot_ids=used_slots)
            if slot is not None:
                used_slots.add(str(slot["slot_id"]))
            job_pairs.append((j, slot))
        job_pairs.sort(key=lambda pair: (0, int(pair[1]["day"])) if pair[1] is not None else (1, 999999))
    else:
        job_pairs = [(j, None) for j in jobs]

    print("============================================================")
    print(f"  TẦN SỐ ĐÊM STUDIO PRO — TÌM THẤY {len(job_pairs)} BÀI ({args.quality.upper()})")
    if args.use_launch_plan:
        matched_n = sum(1 for _, s in job_pairs if s is not None)
        print(f"  Chế độ Lịch 15 Ngày: đã khớp tự động {matched_n}/{len(job_pairs)} bài")
    print("============================================================")

    succeeded = 0
    failed = 0
    completed_finals: List[Dict[str, Any]] = []
    csv_records: List[Dict[str, Any]] = []
    shared_bgs_to_move: Set[Path] = set()
    shared_bg_had_failure: Set[Path] = set()

    for idx, (job, slot) in enumerate(job_pairs, start=1):
        ov = build_schedule_overrides(slot) if slot is not None else {}
        day_lbl = f" [Ngày {ov['scheduled_day']:02d} • {ov['scheduled_time']}]" if ov else ""
        print(f"\n--- [{idx}/{len(job_pairs)}]{day_lbl} Đang xử lý: {ov.get('songTitle') or job.output_stem} ---")
        try:
            with tempfile.TemporaryDirectory(prefix="cli_job_") as td:
                jdir = Path(td)
                payload = prepare_job(
                    job,
                    job_dir=jdir,
                    preset=ov.get("preset", args.preset),
                    bg_source=args.bg_source,
                    lyric_mode=args.lyric_mode,
                    show_visualizer=not args.no_visualizer,
                    show_video_caption=not args.no_video_caption,
                    video_caption=args.video_caption,
                    offset_sec=args.offset,
                    song_title_override=ov.get("songTitle") or None,
                    artist_override=ov.get("artist") or None,
                    whisper_model=args.model,
                    series_id=ov.get("series_id", args.series),
                    episode_override=ov.get("episode_override", args.episode),
                    show_series_badge=not args.no_series_badge,
                    requester=args.requester,
                    export_cover=not args.no_cover,
                    enable_audio_master=not args.no_audio_master,
                    target_lufs=args.target_lufs,
                    fade_in=args.fade_in,
                    fade_out=args.fade_out,
                    ambient_type=ov.get("ambient_type", args.ambient),
                    ambient_volume=float(ov.get("ambient_volume", args.ambient_volume)),
                    clip_duration=ov.get("clip_duration"),
                    custom_caption_opener=ov.get("custom_caption_opener", ""),
                    pinned_comment_override=ov.get("pinned_comment_override"),
                    scheduled_day=ov.get("scheduled_day"),
                    scheduled_cycle=ov.get("scheduled_cycle"),
                    scheduled_time=ov.get("scheduled_time", ""),
                    schedule_slot_id=ov.get("schedule_slot_id", ""),
                    brand_overrides=brand_ov,
                    commit_state=(args.quality == "final"),
                    sync_to_remotion_public=False,
                )

                res = render_job(
                    job=payload,
                    job_dir=jdir,
                    quality=args.quality,
                    output_dir=OUTPUT_DIR,
                    concurrency=args.concurrency,
                    eco_mode=args.eco,
                    hw_accel=args.hw_accel,
                    force_rebundle=(args.force_rebundle and idx == 1),
                    send_telegram=tg_override,
                    on_log=lambda m: print(m),
                )

            if args.quality == "final":
                completed_finals.append(
                    {
                        "output_stem": payload["outputStem"],
                        "song_title": payload.get("songTitle") or payload["outputStem"],
                        "preset": payload["preset"],
                        "series_badge": res.get("series_badge", ""),
                        "scheduled_day": payload.get("scheduled_day"),
                        "scheduled_time": payload.get("scheduled_time", ""),
                        "video_filename": res["video_filename"],
                        "cover_filename": res.get("cover_filename", ""),
                        "caption_filename": res.get("caption_filename", ""),
                        "caption": res.get("caption"),
                    }
                )
                csv_records.append(
                    {
                        "schedule_slot_id": payload.get("schedule_slot_id", ""),
                        "status": "done",
                        "output_files": {
                            "video": res["video_filename"],
                            "cover": res.get("cover_filename", ""),
                            "caption": res.get("caption_filename", ""),
                        },
                        "caption": res.get("caption"),
                    }
                )
                files_to_move: List[Path] = []
                if job.video_or_bg_path is not None:
                    if job.shared_bg:
                        shared_bgs_to_move.add(job.video_or_bg_path)
                    else:
                        files_to_move.append(job.video_or_bg_path)
                if job.audio_path is not None:
                    files_to_move.append(job.audio_path)
                if job.lyrics_path is not None:
                    files_to_move.append(job.lyrics_path)
                _move_to_processed(files_to_move)

            succeeded += 1
        except Exception as exc:
            failed += 1
            if job.shared_bg and job.video_or_bg_path is not None:
                shared_bg_had_failure.add(job.video_or_bg_path)
            print(f"[LỖI] '{job.output_stem}' thất bại: {exc}", file=sys.stderr)

    if args.quality == "final":
        final_shared = [b for b in shared_bgs_to_move if b not in shared_bg_had_failure]
        if final_shared:
            _move_to_processed(final_shared)
        summary_path = _write_cli_batch_summary(completed_finals)
        if len(completed_finals) >= 2:
            try:
                from telegram_notifier import send_batch_summary, should_auto_send

                if should_auto_send(override=tg_override):
                    send_batch_summary(
                        summary_data={
                            "succeeded": len(completed_finals),
                            "failed": failed,
                            "total": len(completed_finals) + failed,
                            "titles": [x.get("song_title") or x.get("output_stem") for x in completed_finals],
                        },
                        summary_file_path=summary_path,
                        on_log=lambda m: print(m),
                    )
            except Exception as tg_exc:
                print(f"[Telegram] Cảnh báo gửi tổng kết lô: {tg_exc}")
        if args.use_launch_plan:
            csv_path = export_schedule_csv(
                queue_items=csv_records,
                output_path=OUTPUT_DIR / "LICH_DANG_30_NGAY.csv",
            )
            print(f"[auto] Đã xuất bảng theo dõi lịch đăng CSV -> {csv_path.name}")

    print("\n============================================================")
    print(f"  HOÀN TẤT: {succeeded} thành công | {failed} thất bại")
    print(f"  Thành phẩm tại: {OUTPUT_DIR}")
    print("============================================================")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
