#!/usr/bin/env python3
"""
web/queue_manager.py
--------------------
Quản lý Hàng đợi sản xuất hàng loạt bền vững trong `jobs/queue.json` (UTF-8):
- Mỗi bài nằm độc lập trong `jobs/<job_id>/` gồm `raw/`, `audio_clean.wav`, `audio.mp3`,
  `bg.*`, `cover_bg.jpg`, `job.json`.
- 7 trạng thái: `pending`, `analyzing`, `ready`, `queued_render`, `rendering`, `done`, `error`.
- 2 luồng nền tuần tự chống tràn RAM/GPU:
  1. Batch Analysis Worker (`pending` -> `ready`)
  2. Batch Render Worker (`queued_render` -> `done`, hỗ trợ graceful stop "Dừng sau bài hiện tại",
     và tự xuất file tổng hợp lịch đăng tuần `output/TONG_HOP_HANG_DOI_<YYYYMMDD_HHMM>.txt`
     khi hoàn tất lô >= 2 bài `final`).
"""

from __future__ import annotations

import copy
import json
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

WEB_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = WEB_DIR.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from audio_master import remaster_from_clean  # noqa: E402
from brand_config import (  # noqa: E402
    AMBIENT_BY_PRESET,
    AMBIENT_FX_BY_PRESET,
    GOLDEN_HOURS_BY_PRESET,
    PRESET_ORDER,
    SERIES_CONFIG,
    format_series_badge,
    get_series_info,
    resolve_outro_text,
)
from fetch_bg import IMAGE_EXTS, VIDEO_EXTS, fetch_background, prepare_custom_background  # noqa: E402
from generate_caption import format_caption_txt, generate_on_video_caption, reroll_pinned_comment  # noqa: E402
from prepare import (  # noqa: E402
    AUDIO_EXTS,
    CURRENT_JOB_PATH,
    DEFAULT_LYRIC_OFFSET,
    JOBS_DIR,
    LYRICS_EXTS,
    OUTPUT_DIR,
    REMOTION_ACTIVE_DIR,
    REMOTION_BRAND_DIR,
    InputJob,
    parse_song_metadata,
    prepare_job,
    reconcile_edited_lyrics,
    sanitize_filename_stem,
    sync_job_assets_to_dir,
)
from audio_downloader import (  # noqa: E402
    classify_url,
    download_audio,
    get_download_delay,
)
from render_engine import render_cover_only, render_job  # noqa: E402
from schedule_matcher import (  # noqa: E402
    build_schedule_overrides,
    get_slot_by_day,
    load_launch_plan,
    match_filename_to_slot,
    sort_items_by_schedule_day,
)
from state_manager import get_brand_settings, peek_next_episode  # noqa: E402

QUEUE_INDEX_PATH = JOBS_DIR / "queue.json"


class QueueManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._event_version = 0
        self._condition = threading.Condition(self._lock)

        self._analysis_thread: Optional[threading.Thread] = None
        self._render_thread: Optional[threading.Thread] = None
        self._download_thread: Optional[threading.Thread] = None
        self._stop_render_after_current = False

        self._download_state: Dict[str, Any] = {
            "is_downloading": False,
            "current": 0,
            "total": 0,
            "stage": "",
            "errors": [],
        }

        self._render_options: Dict[str, Any] = {
            "quality": "final",
            "concurrency": None,
            "eco_mode": False,
            "hw_accel": "auto",
            "force_rebundle": False,
        }
        self._recent_logs: List[str] = []
        self._last_batch_summary_file: str = ""

        JOBS_DIR.mkdir(parents=True, exist_ok=True)
        self._items: List[Dict[str, Any]] = self._load_index()
        self._recover_interrupted_states()

    def _load_index(self) -> List[Dict[str, Any]]:
        if not QUEUE_INDEX_PATH.exists():
            return []
        try:
            data = json.loads(QUEUE_INDEX_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
        return []

    def _save_index(self) -> None:
        JOBS_DIR.mkdir(parents=True, exist_ok=True)
        QUEUE_INDEX_PATH.write_text(
            json.dumps(self._items, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def _notify(self) -> None:
        self._event_version += 1
        self._condition.notify_all()

    def _append_log(self, msg: str) -> None:
        clean = msg.strip()
        if not clean:
            return
        with self._lock:
            self._recent_logs.append(clean)
            if len(self._recent_logs) > 150:
                del self._recent_logs[:-150]
            self._notify()

    def _recover_interrupted_states(self) -> None:
        changed = False
        with self._lock:
            for item in self._items:
                if item.get("status") == "analyzing":
                    item["status"] = "pending"
                    item["stage"] = "Chờ phân tích"
                    changed = True
                elif item.get("status") in ("rendering", "queued_render"):
                    has_job = (self.job_dir(item["job_id"]) / "job.json").exists()
                    item["status"] = "ready" if has_job else "pending"
                    item["progress"] = 0
                    item["stage"] = "Sẵn sàng" if has_job else "Chờ phân tích"
                    changed = True
            if changed:
                self._save_index()

    def job_dir(self, job_id: str) -> Path:
        return JOBS_DIR / job_id

    def _find_item(self, job_id: str) -> Optional[Dict[str, Any]]:
        for item in self._items:
            if item["job_id"] == job_id:
                return item
        return None

    def read_job_json(self, job_id: str) -> Optional[Dict[str, Any]]:
        p = self.job_dir(job_id) / "job.json"
        if not p.exists():
            return None
        return json.loads(p.read_text(encoding="utf-8"))

    def write_job_json(self, job_id: str, data: Dict[str, Any]) -> None:
        p = self.job_dir(job_id) / "job.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def get_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            is_analyzing = bool(self._analysis_thread and self._analysis_thread.is_alive())
            is_rendering = bool(self._render_thread and self._render_thread.is_alive())
            is_downloading = bool(self._download_thread and self._download_thread.is_alive())
            dl_state = copy.deepcopy(self._download_state)
            dl_state["is_downloading"] = is_downloading
            return {
                "version": self._event_version,
                "items": copy.deepcopy(self._items),
                "is_analyzing": is_analyzing,
                "is_rendering": is_rendering,
                "is_downloading": is_downloading,
                "download": dl_state,
                "stop_after_current": self._stop_render_after_current,
                "last_batch_summary_file": self._last_batch_summary_file,
                "logs": list(self._recent_logs[-80:]),
            }

    def wait_for_update(self, last_version: int, timeout: float = 15.0) -> Dict[str, Any]:
        with self._lock:
            if self._event_version == last_version:
                self._condition.wait(timeout=timeout)
            return self.get_snapshot()

    def get_job_detail(self, job_id: str) -> Dict[str, Any]:
        with self._lock:
            item = self._find_item(job_id)
            if not item:
                raise KeyError(f"Không tìm thấy job '{job_id}'")
            job_data = self.read_job_json(job_id)
            return {
                "item": copy.deepcopy(item),
                "job": job_data,
            }

    def _apply_slot_to_item(self, item: Dict[str, Any], slot: Dict[str, Any]) -> None:
        """Áp toàn bộ thông số của 1 ô trong Lịch 15 ngày vào item và job.json (nếu đã có)."""
        ov = build_schedule_overrides(slot)
        cfg = item["config"]

        if ov["songTitle"]:
            item["song_title"] = ov["songTitle"]
        if ov["artist"]:
            item["artist"] = ov["artist"]
        if item["song_title"] and item["artist"]:
            item["output_stem"] = sanitize_filename_stem(f"{item['song_title']} - {item['artist']}")
        elif item["song_title"]:
            item["output_stem"] = sanitize_filename_stem(item["song_title"])

        item["preset"] = ov["preset"]
        item["series_id"] = ov["series_id"]
        item["episode"] = ov["episode"]
        item["series_badge"] = ov["series_badge"]
        item["scheduled_day"] = ov["scheduled_day"]
        item["scheduled_cycle"] = ov["scheduled_cycle"]
        item["scheduled_time"] = ov["scheduled_time"]
        item["schedule_slot_id"] = ov["schedule_slot_id"]

        cfg["preset"] = ov["preset"]
        cfg["ambient_type"] = ov["ambient_type"]
        cfg["ambient_volume"] = ov["ambient_volume"]
        cfg["series_id"] = ov["series_id"]
        cfg["episode_override"] = ov["episode_override"]
        cfg["clip_duration"] = ov["clip_duration"]
        cfg["custom_caption_opener"] = ov["custom_caption_opener"]
        cfg["pinned_comment_override"] = ov["pinned_comment_override"]
        cfg["scheduled_day"] = ov["scheduled_day"]
        cfg["scheduled_cycle"] = ov["scheduled_cycle"]
        cfg["scheduled_time"] = ov["scheduled_time"]
        cfg["schedule_slot_id"] = ov["schedule_slot_id"]

        job_data = self.read_job_json(item["job_id"])
        if job_data is not None:
            job_data["songTitle"] = item["song_title"]
            job_data["artist"] = item["artist"]
            job_data["showMetadata"] = bool(item["song_title"] or item["artist"])
            job_data["outputStem"] = item["output_stem"]
            job_data["preset"] = ov["preset"]
            job_data["ambient_fx"] = ov["ambient_fx"]
            job_data["ambient_type"] = ov["ambient_type"]
            job_data["ambient_volume"] = ov["ambient_volume"]
            job_data["series_id"] = ov["series_id"]
            job_data["episode"] = ov["episode"]
            job_data["episode_override"] = ov["episode_override"]
            job_data["series_badge"] = ov["series_badge"]
            job_data["clip_duration"] = ov["clip_duration"]
            job_data["custom_caption_opener"] = ov["custom_caption_opener"]
            job_data["pinned_comment_override"] = ov["pinned_comment_override"]
            job_data["scheduled_day"] = ov["scheduled_day"]
            job_data["scheduled_cycle"] = ov["scheduled_cycle"]
            job_data["scheduled_time"] = ov["scheduled_time"]
            job_data["schedule_slot_id"] = ov["schedule_slot_id"]
            self.write_job_json(item["job_id"], job_data)

    def match_queue_to_schedule(self) -> Dict[str, Any]:
        """Quét toàn bộ Hàng đợi, khớp với config/launch_plan_15days.json, áp thông số & sắp xếp theo Ngày."""
        plan = load_launch_plan()
        matched_count = 0
        with self._lock:
            used_slot_ids: set[str] = set()
            for it in self._items:
                sid = it.get("schedule_slot_id")
                if sid:
                    used_slot_ids.add(str(sid))

            for it in self._items:
                if it.get("schedule_slot_id"):
                    # Đồng bộ lại thông số mới nhất từ slot nếu người dùng có sửa lịch
                    day = it.get("scheduled_day")
                    if day:
                        for s in plan.get("slots", []):
                            if int(s.get("day", -1)) == int(day):
                                self._apply_slot_to_item(it, s)
                                matched_count += 1
                                break
                    continue

                rf = it.get("raw_files") or {}
                candidate_name = rf.get("audio") or rf.get("bg") or it.get("output_stem", "")
                slot = match_filename_to_slot(candidate_name, plan=plan, used_slot_ids=used_slot_ids)
                if slot is not None:
                    used_slot_ids.add(str(slot["slot_id"]))
                    self._apply_slot_to_item(it, slot)
                    matched_count += 1

            self._items = sort_items_by_schedule_day(self._items)
            self._save_index()
            self._notify()
            return {"matched_count": matched_count, "items": copy.deepcopy(self._items)}

    def get_schedule_with_status(self) -> Dict[str, Any]:
        """Trả về lịch 15 ngày kèm trạng thái ghép nối thực tế với các job trong jobs/."""
        plan = load_launch_plan()
        with self._lock:
            by_slot: Dict[str, Dict[str, Any]] = {}
            for it in self._items:
                sid = it.get("schedule_slot_id") or (it.get("config") or {}).get("schedule_slot_id")
                if sid:
                    by_slot[str(sid)] = it

            enriched_slots: List[Dict[str, Any]] = []
            for slot in plan.get("slots", []):
                s = copy.deepcopy(slot)
                sid = str(s.get("slot_id") or f"day-{int(s.get('day', 0)):02d}")
                it = by_slot.get(sid)
                if it is None:
                    s["slot_status"] = "missing"
                    s["job_id"] = None
                    s["job_status"] = None
                    s["output_files"] = {}
                else:
                    st = it.get("status", "pending")
                    if st == "done":
                        s["slot_status"] = "done"
                    elif st in ("ready", "queued_render", "rendering"):
                        s["slot_status"] = "ready"
                    else:
                        s["slot_status"] = "matched"
                    s["job_id"] = it["job_id"]
                    s["job_status"] = st
                    s["output_files"] = copy.deepcopy(it.get("output_files") or {})
                enriched_slots.append(s)

        return {
            "channel": plan.get("channel", "@tansodem.fm"),
            "channel_name": plan.get("channel_name", "Tần Số Đêm"),
            "grid_pattern": plan.get("grid_pattern", ["rainy-night", "warm-sunset", "minimal-film"]),
            "slots": enriched_slots,
        }

    def add_uploaded_files(
        self,
        saved_files: List[Tuple[str, bytes]],
        default_config: Optional[Dict[str, Any]] = None,
        auto_match_schedule: bool = True,
        forced_slot: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Tự ghép cặp thông minh nhiều file tải lên cùng lúc theo tên gốc.
        Nếu `forced_slot` được truyền -> gán thẳng vào ô lịch đó.
        Nếu `auto_match_schedule=True` -> tự khớp với `launch_plan_15days.json` & sắp xếp hàng đợi theo Ngày.
        """
        cfg = default_config or {}
        audios: List[Tuple[str, bytes]] = []
        bgs: List[Tuple[str, bytes]] = []
        lyrics: List[Tuple[str, bytes]] = []

        for fname, content in saved_files:
            clean_name = Path(fname).name
            ext = Path(clean_name).suffix.lower()
            if ext in AUDIO_EXTS:
                audios.append((clean_name, content))
            elif ext in (VIDEO_EXTS | IMAGE_EXTS):
                bgs.append((clean_name, content))
            elif ext in LYRICS_EXTS:
                lyrics.append((clean_name, content))

        lyrics_by_stem = {Path(n).stem.lower(): (n, c) for n, c in lyrics}
        bgs_by_stem = {Path(n).stem.lower(): (n, c) for n, c in bgs}
        used_bgs: set[str] = set()
        used_lyrics: set[str] = set()

        bundles: List[Dict[str, Any]] = []

        for aud_name, aud_bytes in audios:
            key = Path(aud_name).stem.lower()
            bg_pair = bgs_by_stem.get(key)
            lyr_pair = lyrics_by_stem.get(key)
            if bg_pair:
                used_bgs.add(bg_pair[0])
            if lyr_pair:
                used_lyrics.add(lyr_pair[0])
            bundles.append({"audio": (aud_name, aud_bytes), "bg": bg_pair, "lyrics": lyr_pair})

        rem_bgs = [(n, c) for n, c in bgs if n not in used_bgs]
        rem_lyrics = [(n, c) for n, c in lyrics if n not in used_lyrics]

        if len(bundles) == 1 and bundles[0]["bg"] is None and len(rem_bgs) == 1:
            bundles[0]["bg"] = rem_bgs.pop(0)
        if len(bundles) == 1 and bundles[0]["lyrics"] is None and len(rem_lyrics) == 1:
            bundles[0]["lyrics"] = rem_lyrics.pop(0)

        for bg_name, bg_bytes in rem_bgs:
            if Path(bg_name).suffix.lower() not in VIDEO_EXTS:
                continue
            key = Path(bg_name).stem.lower()
            lyr_pair = lyrics_by_stem.get(key)
            if lyr_pair and lyr_pair[0] in used_lyrics:
                lyr_pair = None
            elif lyr_pair:
                used_lyrics.add(lyr_pair[0])
            bundles.append({"audio": None, "bg": (bg_name, bg_bytes), "lyrics": lyr_pair})

        if not bundles:
            raise ValueError("Không tìm thấy file nhạc (.mp3/.wav) hoặc video (.mp4/.mov) hợp lệ.")

        brand = get_brand_settings()
        plan = load_launch_plan() if auto_match_schedule else None
        created_items: List[Dict[str, Any]] = []

        with self._lock:
            used_slot_ids: set[str] = {
                str(x.get("schedule_slot_id"))
                for x in self._items
                if x.get("schedule_slot_id")
            }

            for b in bundles:
                job_id = f"job_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
                jdir = self.job_dir(job_id)
                raw_dir = jdir / "raw"
                raw_dir.mkdir(parents=True, exist_ok=True)

                aud_file = ""
                bg_file = ""
                lyr_file = ""

                if b["audio"]:
                    n, content = b["audio"]
                    (raw_dir / n).write_bytes(content)
                    aud_file = n
                if b["bg"]:
                    n, content = b["bg"]
                    (raw_dir / n).write_bytes(content)
                    bg_file = n
                if b["lyrics"]:
                    n, content = b["lyrics"]
                    (raw_dir / n).write_bytes(content)
                    lyr_file = n

                stem_source = Path(aud_file).stem if aud_file else Path(bg_file).stem
                parsed_title, parsed_artist, _ = parse_song_metadata(stem_source)
                song_title = (cfg.get("song_title") or "").strip() if len(bundles) == 1 else ""
                artist = (cfg.get("artist") or "").strip() if len(bundles) == 1 else ""
                if not song_title and not artist:
                    song_title, artist = parsed_title, parsed_artist

                series_id = str(cfg.get("series_id") or "none")
                if series_id not in SERIES_CONFIG:
                    series_id = "none"

                ep_override = cfg.get("episode_override")
                ep_num = (
                    int(ep_override)
                    if (ep_override is not None and int(ep_override) > 0)
                    else peek_next_episode(series_id)
                )

                item: Dict[str, Any] = {
                    "job_id": job_id,
                    "output_stem": sanitize_filename_stem(stem_source),
                    "song_title": song_title,
                    "artist": artist,
                    "status": "pending",
                    "progress": 0,
                    "stage": "Chờ phân tích",
                    "error_message": "",
                    "render_seconds": 0.0,
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    "raw_files": {"audio": aud_file, "bg": bg_file, "lyrics": lyr_file},
                    "config": {
                        "preset": cfg.get("preset") or "auto",
                        "bg_source": cfg.get("bg_source") or "auto",
                        "lyric_mode": cfg.get("lyric_mode") or "word-glow",
                        "show_visualizer": bool(cfg.get("show_visualizer", True)),
                        "show_video_caption": bool(cfg.get("show_video_caption", True)),
                        "video_caption": str(cfg.get("video_caption") or "").strip(),
                        "offset": float(cfg.get("offset", DEFAULT_LYRIC_OFFSET)),
                        "series_id": series_id,
                        "episode_override": int(ep_override) if (ep_override and int(ep_override) > 0) else None,
                        "show_series_badge": bool(cfg.get("show_series_badge", True)),
                        "requester": str(cfg.get("requester") or "").strip(),
                        "export_cover": bool(cfg.get("export_cover", True)),
                        "cover_quote": str(cfg.get("cover_quote") or "").strip(),
                        "enable_audio_master": bool(cfg.get("enable_audio_master", True)),
                        "target_lufs": float(cfg.get("target_lufs", -14.0)),
                        "fade_in": float(cfg.get("fade_in", 0.8)),
                        "fade_out": float(cfg.get("fade_out", 2.2)),
                        "ambient_type": str(cfg.get("ambient_type") or "auto"),
                        "ambient_volume": float(cfg.get("ambient_volume", 0.12)),
                        "clip_duration": None,
                        "custom_caption_opener": "",
                        "pinned_comment_override": None,
                        "scheduled_day": None,
                        "scheduled_cycle": None,
                        "scheduled_time": "",
                        "schedule_slot_id": "",
                        "brand": copy.deepcopy(brand),
                    },
                    "preset": cfg.get("preset") if cfg.get("preset") in PRESET_ORDER else "rainy-night",
                    "series_id": series_id,
                    "episode": ep_num,
                    "series_badge": format_series_badge(series_id, ep_num),
                    "scheduled_day": None,
                    "scheduled_cycle": None,
                    "scheduled_time": "",
                    "schedule_slot_id": "",
                    "output_files": {"video": "", "draft_video": "", "cover": "", "caption": ""},
                    "caption": None,
                }

                # Tự động khớp lịch 15 ngày hoặc gán thẳng ô lịch chỉ định
                matched_slot = forced_slot
                if matched_slot is None and auto_match_schedule and plan is not None:
                    matched_slot = match_filename_to_slot(
                        aud_file or bg_file, plan=plan, used_slot_ids=used_slot_ids
                    )

                if matched_slot is not None:
                    sid = str(matched_slot.get("slot_id") or f"day-{int(matched_slot.get('day', 0)):02d}")
                    # Nếu gán thẳng vào 1 ô đã có bài cũ chưa render -> gỡ liên kết slot ở bài cũ
                    if forced_slot is not None:
                        for old_it in self._items:
                            if old_it.get("schedule_slot_id") == sid:
                                old_it["schedule_slot_id"] = ""
                                old_it["scheduled_day"] = None
                    used_slot_ids.add(sid)
                    self._apply_slot_to_item(item, matched_slot)

                self._items.append(item)
                created_items.append(copy.deepcopy(item))

            if auto_match_schedule or forced_slot is not None:
                self._items = sort_items_by_schedule_day(self._items)

            self._save_index()
            self._notify()

        return created_items

    def update_job(self, job_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        """Cập nhật cấu hình & lời bài hát cho 1 job (bảo toàn 100% mốc `words[]` khi sửa dấu)."""
        with self._lock:
            item = self._find_item(job_id)
            if not item:
                raise KeyError(f"Không tìm thấy job '{job_id}'")

            cfg = item["config"]
            for key in (
                "preset", "bg_source", "lyric_mode", "show_visualizer",
                "show_video_caption", "video_caption", "offset",
                "series_id", "episode_override", "show_series_badge", "requester",
                "export_cover", "cover_quote", "enable_audio_master", "target_lufs",
                "fade_in", "fade_out", "ambient_type", "ambient_volume",
            ):
                if key in updates and updates[key] is not None:
                    cfg[key] = updates[key]

            if "episode_override" in updates and updates["episode_override"] in ("", 0, None):
                cfg["episode_override"] = None

            if "songTitle" in updates and updates["songTitle"] is not None:
                item["song_title"] = str(updates["songTitle"]).strip()
            if "artist" in updates and updates["artist"] is not None:
                item["artist"] = str(updates["artist"]).strip()

            series_id = str(cfg.get("series_id") or "none")
            item["series_id"] = series_id
            ep_ov = cfg.get("episode_override")
            ep_num = int(ep_ov) if (ep_ov and int(ep_ov) > 0) else peek_next_episode(series_id)
            item["episode"] = ep_num
            item["series_badge"] = format_series_badge(series_id, ep_num)

            # Cập nhật job.json nếu đã phân tích xong
            job_data = self.read_job_json(job_id)
            if job_data is not None:
                if "songTitle" in updates and updates["songTitle"] is not None:
                    job_data["songTitle"] = item["song_title"]
                if "artist" in updates and updates["artist"] is not None:
                    job_data["artist"] = item["artist"]
                job_data["showMetadata"] = bool(job_data.get("songTitle") or job_data.get("artist"))

                if job_data.get("songTitle") and job_data.get("artist"):
                    job_data["outputStem"] = sanitize_filename_stem(f"{job_data['songTitle']} - {job_data['artist']}")
                elif job_data.get("songTitle"):
                    job_data["outputStem"] = sanitize_filename_stem(job_data["songTitle"])
                item["output_stem"] = job_data["outputStem"]

                if updates.get("preset") in PRESET_ORDER:
                    job_data["preset"] = updates["preset"]
                    job_data["ambient_fx"] = AMBIENT_FX_BY_PRESET.get(updates["preset"], "rain")
                    item["preset"] = updates["preset"]
                if updates.get("ambient_fx") in ("rain", "bokeh", "film-dust", "none"):
                    job_data["ambient_fx"] = updates["ambient_fx"]
                if updates.get("lyric_mode") in ("word-glow", "line-fade", "code-editor"):
                    job_data["lyric_mode"] = updates["lyric_mode"]
                if "show_visualizer" in updates and updates["show_visualizer"] is not None:
                    job_data["show_visualizer"] = bool(updates["show_visualizer"])
                if "show_video_caption" in updates and updates["show_video_caption"] is not None:
                    job_data["show_video_caption"] = bool(updates["show_video_caption"])
                if "video_caption" in updates and updates["video_caption"] is not None:
                    job_data["video_caption"] = str(updates["video_caption"]).strip()
                if "offset" in updates and updates["offset"] is not None:
                    job_data["offset"] = round(float(updates["offset"]), 3)

                # Series & Cover
                job_data["series_id"] = series_id
                job_data["episode"] = ep_num
                job_data["episode_override"] = cfg.get("episode_override")
                job_data["series_badge"] = item["series_badge"]
                job_data["show_series_badge"] = bool(cfg.get("show_series_badge", True))
                job_data["requester"] = str(cfg.get("requester") or "").strip()
                job_data["export_cover"] = bool(cfg.get("export_cover", True))
                if "cover_quote" in updates and updates["cover_quote"] is not None:
                    job_data["cover_quote"] = str(updates["cover_quote"]).strip()

                # Audio config
                job_data["enable_audio_master"] = bool(cfg.get("enable_audio_master", True))
                job_data["target_lufs"] = float(cfg.get("target_lufs", -14.0))
                job_data["ambient_type"] = str(cfg.get("ambient_type") or "auto")
                job_data["ambient_volume"] = float(cfg.get("ambient_volume", 0.12))
                job_data["fade_in"] = float(cfg.get("fade_in", 0.8))
                job_data["fade_out"] = float(cfg.get("fade_out", 2.2))

                # Brand & Outro overrides
                for bk in (
                    "channel_handle", "show_watermark", "watermark_position",
                    "watermark_opacity", "show_outro", "outro_duration", "outro_text",
                ):
                    if bk in updates and updates[bk] is not None:
                        job_data[bk] = updates[bk]
                        cfg.setdefault("brand", {})[bk] = updates[bk]
                job_data["outro_text"] = resolve_outro_text(
                    str(job_data.get("outro_text", "")),
                    str(job_data.get("preset", "rainy-night")),
                )

                # Sửa lời tiếng Việt -> bảo toàn 100% mốc words[] nếu số từ không đổi!
                if "lyrics" in updates and isinstance(updates["lyrics"], list):
                    dur = float(job_data.get("durationSec") or 10.0)
                    job_data["lyrics"] = reconcile_edited_lyrics(
                        job_data.get("lyrics") or [],
                        updates["lyrics"],
                        duration_sec=dur,
                    )

                self.write_job_json(job_id, job_data)

            self._save_index()
            self._notify()
            return {"item": copy.deepcopy(item), "job": job_data}

    def delete_job(self, job_id: str) -> None:
        with self._lock:
            item = self._find_item(job_id)
            if not item:
                raise KeyError(f"Không tìm thấy job '{job_id}'")
            if item["status"] in ("analyzing", "rendering"):
                raise RuntimeError("Không thể xóa bài đang phân tích hoặc đang render.")
            self._items = [x for x in self._items if x["job_id"] != job_id]
            self._save_index()
            self._notify()
        shutil.rmtree(self.job_dir(job_id), ignore_errors=True)

    def reorder_jobs(self, job_ids: List[str]) -> List[Dict[str, Any]]:
        with self._lock:
            by_id = {x["job_id"]: x for x in self._items}
            new_list = [by_id[jid] for jid in job_ids if jid in by_id]
            for x in self._items:
                if x["job_id"] not in set(job_ids):
                    new_list.append(x)
            self._items = new_list
            self._save_index()
            self._notify()
            return copy.deepcopy(self._items)

    def clear_done(self) -> int:
        with self._lock:
            to_remove = [x["job_id"] for x in self._items if x["status"] == "done"]
            self._items = [x for x in self._items if x["status"] != "done"]
            self._save_index()
            self._notify()
        for jid in to_remove:
            shutil.rmtree(self.job_dir(jid), ignore_errors=True)
        return len(to_remove)

    def apply_grid_rotation(self) -> List[Dict[str, Any]]:
        """Chia đều 3 cột lưới TikTok: rainy-night -> warm-sunset -> minimal-film + khớp loại âm nền."""
        with self._lock:
            idx = 0
            for item in self._items:
                if item["status"] == "done":
                    continue
                preset = PRESET_ORDER[idx % len(PRESET_ORDER)]
                amb_type = AMBIENT_BY_PRESET[preset]
                amb_fx = AMBIENT_FX_BY_PRESET[preset]
                item["preset"] = preset
                item["config"]["preset"] = preset
                item["config"]["ambient_type"] = amb_type

                job_data = self.read_job_json(item["job_id"])
                if job_data is not None:
                    job_data["preset"] = preset
                    job_data["ambient_fx"] = amb_fx
                    job_data["ambient_type"] = amb_type
                    self.write_job_json(item["job_id"], job_data)
                idx += 1

            self._save_index()
            self._notify()
            return copy.deepcopy(self._items)

    def apply_brand_to_pending_jobs(self, brand_settings: Dict[str, Any]) -> int:
        """Áp brand_settings mới cho toàn bộ job chưa xuất xong."""
        updated_count = 0
        with self._lock:
            for item in self._items:
                if item["status"] == "done":
                    continue
                item["config"]["brand"] = copy.deepcopy(brand_settings)
                job_data = self.read_job_json(item["job_id"])
                if job_data is not None:
                    for k in (
                        "channel_handle", "show_watermark", "watermark_position",
                        "watermark_opacity", "show_outro", "outro_duration",
                    ):
                        job_data[k] = brand_settings[k]
                    job_data["outro_text"] = resolve_outro_text(
                        brand_settings.get("outro_text", ""),
                        job_data.get("preset", "rainy-night"),
                    )
                    self.write_job_json(item["job_id"], job_data)
                updated_count += 1
            self._save_index()
            self._notify()
        return updated_count

    # --- Tiện ích tức thì theo job_id ---

    def remaster_job_audio(
        self,
        job_id: str,
        ambient_type: Optional[str] = None,
        ambient_volume: Optional[float] = None,
        fade_in: Optional[float] = None,
        fade_out: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Phối lại fade + âm nền từ `audio_clean.wav` trong < 1 giây (KHÔNG chạy lại Whisper)."""
        jdir = self.job_dir(job_id)
        clean_wav = jdir / "audio_clean.wav"
        out_mp3 = jdir / "audio.mp3"
        if not clean_wav.exists():
            raise FileNotFoundError("Bài này chưa có audio_clean.wav. Hãy phân tích nhạc trước.")

        job_data = self.read_job_json(job_id)
        if not job_data:
            raise KeyError("Không tìm thấy job.json.")

        amb_t = ambient_type if ambient_type is not None else job_data.get("ambient_type", "auto")
        amb_v = float(ambient_volume) if ambient_volume is not None else float(job_data.get("ambient_volume", 0.12))
        fi = float(fade_in) if fade_in is not None else float(job_data.get("fade_in", 0.8))
        fo = float(fade_out) if fade_out is not None else float(job_data.get("fade_out", 2.2))

        prev_input_lufs = (job_data.get("audio_report") or {}).get("input_lufs")
        report = remaster_from_clean(
            clean_wav=clean_wav,
            output_mp3=out_mp3,
            preset=job_data.get("preset", "rainy-night"),
            ambient_type=amb_t,
            ambient_volume=amb_v,
            fade_in=fi,
            fade_out=fo,
            input_lufs=prev_input_lufs,
        )

        with self._lock:
            job_data["ambient_type"] = amb_t
            job_data["ambient_volume"] = amb_v
            job_data["fade_in"] = report["fade_in"]
            job_data["fade_out"] = report["fade_out"]
            job_data["audio_report"] = report
            self.write_job_json(job_id, job_data)

            item = self._find_item(job_id)
            if item:
                item["config"]["ambient_type"] = amb_t
                item["config"]["ambient_volume"] = amb_v
                item["config"]["fade_in"] = report["fade_in"]
                item["config"]["fade_out"] = report["fade_out"]
                self._save_index()
                self._notify()

        return {
            "audio_report": report,
            "audio_url": f"/jobs/{job_id}/audio.mp3?t={int(time.time() * 1000)}",
            "job": job_data,
        }

    def refresh_job_bg(
        self,
        job_id: str,
        bg_source: str = "auto",
        preset: Optional[str] = None,
        custom_file: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Đổi nền khác + cập nhật `cover_bg.jpg` mà KHÔNG chạy lại stable-ts."""
        jdir = self.job_dir(job_id)
        job_data = self.read_job_json(job_id)
        if not job_data:
            raise KeyError("Bài này chưa được phân tích. Hãy phân tích nhạc trước.")

        chosen_preset = preset if preset in PRESET_ORDER else job_data.get("preset", "rainy-night")
        dur = float(job_data.get("durationSec") or 0.0)

        if custom_file is not None:
            bg_info = prepare_custom_background(custom_file, audio_duration_sec=dur, target_dir=jdir)
        else:
            bg_info = fetch_background(
                preset=chosen_preset,
                bg_source=bg_source or "auto",
                image_query=job_data.get("image_query") or None,
                video_query=job_data.get("video_query") or None,
                audio_duration_sec=dur,
                target_dir=jdir,
            )

        with self._lock:
            job_data["preset"] = chosen_preset
            job_data["ambient_fx"] = AMBIENT_FX_BY_PRESET.get(chosen_preset, "rain")
            job_data["bg_type"] = bg_info["bg_type"]
            job_data["bgPublicPath"] = bg_info["bg_public_path"]
            job_data["coverBgPublicPath"] = bg_info.get("cover_bg_public_path", "")
            job_data["bgDurationSec"] = bg_info["bg_duration_sec"]
            job_data["bg_source"] = bg_info["bg_source"]
            job_data["bg_credit"] = bg_info["bg_credit"]
            job_data["ken_burns"] = bg_info["ken_burns"]
            job_data["bg_start_offset"] = bg_info["bg_start_offset"]
            job_data["bg_flip_x"] = bg_info["bg_flip_x"]
            self.write_job_json(job_id, job_data)

            item = self._find_item(job_id)
            if item:
                item["preset"] = chosen_preset
                item["config"]["preset"] = chosen_preset
                self._save_index()
                self._notify()

        return {"job": job_data, "bg_info": bg_info}

    def render_job_cover(self, job_id: str) -> Dict[str, Any]:
        """Xuất lại riêng ảnh bìa 1080x1920 trong ~2 giây."""
        jdir = self.job_dir(job_id)
        job_data = self.read_job_json(job_id)
        if not job_data:
            raise KeyError("Chưa có job.json để xuất ảnh bìa.")
        cover_path = render_cover_only(job=job_data, job_dir=jdir, output_dir=OUTPUT_DIR)
        with self._lock:
            item = self._find_item(job_id)
            if item:
                item["output_files"]["cover"] = cover_path.name
                self._save_index()
                self._notify()
        return {
            "cover_filename": cover_path.name,
            "cover_url": f"/output/{cover_path.name}?t={int(time.time() * 1000)}",
        }

    def reroll_job_comment(self, job_id: str) -> Dict[str, Any]:
        """Đổi bình luận ghim mới (ưu tiên nhóm Series) và ghi thẳng vào `_tiktok_caption.txt`."""
        with self._lock:
            item = self._find_item(job_id)
            if not item:
                raise KeyError(f"Không tìm thấy job '{job_id}'")
            series_id = item.get("series_id", "none")
            cur_caption = item.get("caption")
            cur_comment = (cur_caption or {}).get("pin_comment", "")
            cap_fname = (item.get("output_files") or {}).get("caption", "")
            cap_path = (OUTPUT_DIR / cap_fname) if cap_fname else None

        updated = reroll_pinned_comment(
            caption_file=cap_path,
            series_id=series_id,
            current_comment=cur_comment,
            caption_data=cur_caption,
        )

        with self._lock:
            item = self._find_item(job_id)
            if item:
                item["caption"] = updated
                self._save_index()
                self._notify()
        return updated

    def regenerate_video_caption(self, job_id: str) -> Dict[str, Any]:
        """Sinh lại 1 câu caption mới liên quan bài hát để hiển thị trực tiếp trên video."""
        with self._lock:
            item = self._find_item(job_id)
            if not item:
                raise KeyError(f"Không tìm thấy job '{job_id}'")
            job_data = self.read_job_json(job_id)
            song_title = (job_data.get("songTitle") if job_data else "") or item.get("song_title") or item.get("output_stem") or ""
            artist = (job_data.get("artist") if job_data else "") or item.get("artist") or ""
            preset = (job_data.get("preset") if job_data else "") or item.get("preset") or "rainy-night"
            lyrics = (job_data.get("lyrics") if job_data else []) or []

        new_cap = generate_on_video_caption(
            song_title=song_title,
            artist=artist,
            preset=preset,
            lyrics=lyrics,
            custom_caption_opener="",
            force_new=True,
        )

        with self._lock:
            item = self._find_item(job_id)
            if not item:
                raise KeyError(f"Không tìm thấy job '{job_id}'")
            item["config"]["video_caption"] = new_cap
            item["config"]["show_video_caption"] = True
            job_data = self.read_job_json(job_id)
            if job_data is not None:
                job_data["video_caption"] = new_cap
                job_data["show_video_caption"] = True
                self.write_job_json(job_id, job_data)
            self._save_index()
            self._notify()
            return {
                "video_caption": new_cap,
                "item": copy.deepcopy(item),
                "job": job_data,
            }

    # --- Batch Analysis Worker ---

    def start_analyze(self, job_ids: Optional[List[str]] = None) -> bool:
        with self._lock:
            if job_ids:
                for item in self._items:
                    if item["job_id"] in job_ids and item["status"] in ("pending", "error"):
                        item["status"] = "pending"
                        item["error_message"] = ""
                        item["stage"] = "Chờ phân tích"
                self._save_index()
                self._notify()

            if self._analysis_thread and self._analysis_thread.is_alive():
                return False

            self._analysis_thread = threading.Thread(target=self._analysis_worker, daemon=True)
            self._analysis_thread.start()
            return True

    def _analysis_worker(self) -> None:
        while True:
            target_id: Optional[str] = None
            with self._lock:
                for item in self._items:
                    if item["status"] == "pending":
                        item["status"] = "analyzing"
                        item["progress"] = 10
                        item["stage"] = "Đang chuẩn hóa -14 LUFS & tạo lời..."
                        item["error_message"] = ""
                        target_id = item["job_id"]
                        self._save_index()
                        self._notify()
                        break

            if target_id is None:
                break

            try:
                with self._lock:
                    item = copy.deepcopy(self._find_item(target_id))
                assert item is not None

                jdir = self.job_dir(target_id)
                raw_dir = jdir / "raw"
                rf = item["raw_files"]
                aud_p = (raw_dir / rf["audio"]) if rf.get("audio") else None
                bg_p = (raw_dir / rf["bg"]) if rf.get("bg") else None
                lyr_p = (raw_dir / rf["lyrics"]) if rf.get("lyrics") else None

                inp = InputJob(
                    video_or_bg_path=bg_p,
                    audio_path=aud_p,
                    lyrics_path=lyr_p,
                    output_stem=item["output_stem"],
                )
                cfg = item["config"]
                self._append_log(f"[Queue/Analyze] Bắt đầu phân tích '{item['output_stem']}'...")

                payload = prepare_job(
                    inp,
                    job_id=target_id,
                    job_dir=jdir,
                    preset=cfg.get("preset", "auto"),
                    bg_source=cfg.get("bg_source", "auto"),
                    lyric_mode=cfg.get("lyric_mode", "word-glow"),
                    show_visualizer=bool(cfg.get("show_visualizer", True)),
                    show_video_caption=bool(cfg.get("show_video_caption", True)),
                    video_caption=str(cfg.get("video_caption") or ""),
                    offset_sec=float(cfg.get("offset", DEFAULT_LYRIC_OFFSET)),
                    song_title_override=item["song_title"] if (item["song_title"] or item["artist"]) else None,
                    artist_override=item["artist"] if (item["song_title"] or item["artist"]) else None,
                    series_id=cfg.get("series_id", "none"),
                    episode_override=cfg.get("episode_override"),
                    show_series_badge=bool(cfg.get("show_series_badge", True)),
                    requester=cfg.get("requester", ""),
                    export_cover=bool(cfg.get("export_cover", True)),
                    cover_quote=cfg.get("cover_quote", ""),
                    enable_audio_master=bool(cfg.get("enable_audio_master", True)),
                    target_lufs=float(cfg.get("target_lufs", -14.0)),
                    fade_in=float(cfg.get("fade_in", 0.8)),
                    fade_out=float(cfg.get("fade_out", 2.2)),
                    ambient_type=cfg.get("ambient_type", "auto"),
                    ambient_volume=float(cfg.get("ambient_volume", 0.12)),
                    clip_duration=cfg.get("clip_duration"),
                    trim_start_override=cfg.get("trim_start_override"),
                    trim_end_override=cfg.get("trim_end_override"),
                    custom_caption_opener=cfg.get("custom_caption_opener", ""),
                    pinned_comment_override=cfg.get("pinned_comment_override"),
                    scheduled_day=cfg.get("scheduled_day"),
                    scheduled_cycle=cfg.get("scheduled_cycle"),
                    scheduled_time=cfg.get("scheduled_time", ""),
                    schedule_slot_id=cfg.get("schedule_slot_id", ""),
                    source_url=cfg.get("source_url", ""),
                    source_platform=cfg.get("source_platform", ""),
                    tiktok_sound_hint=cfg.get("tiktok_sound_hint", ""),
                    brand_overrides=cfg.get("brand"),
                    commit_state=True,
                    sync_to_remotion_public=False,
                )

                with self._lock:
                    cur = self._find_item(target_id)
                    if cur:
                        cur["status"] = "ready"
                        cur["progress"] = 100
                        cur["stage"] = "Sẵn sàng duyệt & xuất"
                        cur["preset"] = payload["preset"]
                        cur["song_title"] = payload["songTitle"]
                        cur["artist"] = payload["artist"]
                        cur["output_stem"] = payload["outputStem"]
                        cur["episode"] = payload["episode"]
                        cur["series_badge"] = payload["series_badge"]
                        cur["config"]["video_caption"] = payload.get("video_caption", "")
                        cur["config"]["show_video_caption"] = bool(payload.get("show_video_caption", True))
                        self._save_index()
                        self._notify()
                self._append_log(f"[Queue/Analyze] Xong '{payload['outputStem']}' ({payload['preset']}).")
            except Exception as exc:
                self._append_log(f"[Queue/Analyze] LỖI '{target_id}': {exc}")
                with self._lock:
                    cur = self._find_item(target_id)
                    if cur:
                        cur["status"] = "error"
                        cur["progress"] = 0
                        cur["stage"] = "Lỗi phân tích"
                        cur["error_message"] = str(exc)
                        self._save_index()
                        self._notify()

    # --- Batch Render Worker ---

    def start_render(
        self,
        job_ids: Optional[List[str]] = None,
        quality: str = "final",
        concurrency: Optional[int] = None,
        eco_mode: bool = False,
        hw_accel: str = "auto",
        force_rebundle: bool = False,
    ) -> int:
        """Đưa các bài `ready` (hoặc `job_ids` chỉ định) vào `queued_render` và khởi động Render Worker."""
        queued_count = 0
        with self._lock:
            self._stop_render_after_current = False
            self._render_options = {
                "quality": "draft" if quality == "draft" else "final",
                "concurrency": concurrency,
                "eco_mode": bool(eco_mode),
                "hw_accel": hw_accel,
                "force_rebundle": bool(force_rebundle),
            }
            target_set = set(job_ids) if job_ids else None
            for item in self._items:
                if target_set is not None and item["job_id"] not in target_set:
                    continue
                if item["status"] in ("ready", "done", "error") and (self.job_dir(item["job_id"]) / "job.json").exists():
                    item["status"] = "queued_render"
                    item["progress"] = 0
                    item["stage"] = f"Đang xếp hàng ({'Nháp 720p' if quality == 'draft' else '1080p'})"
                    item["error_message"] = ""
                    queued_count += 1
            self._save_index()
            self._notify()

            if queued_count > 0 and not (self._render_thread and self._render_thread.is_alive()):
                self._render_thread = threading.Thread(target=self._render_worker, daemon=True)
                self._render_thread.start()

        return queued_count

    def request_stop_render(self) -> None:
        """Dừng mượt sau bài đang render hiện tại (graceful stop)."""
        with self._lock:
            self._stop_render_after_current = True
            self._notify()
        self._append_log("[Queue/Render] Đã nhận lệnh dừng sau bài hiện tại...")

    def _write_batch_summary_file(self, completed_finals: List[Dict[str, Any]]) -> Optional[Path]:
        if len(completed_finals) < 2:
            return None
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M")
        summary_path = OUTPUT_DIR / f"TONG_HOP_HANG_DOI_{stamp}.txt"

        lines = [
            "========================================================================",
            f"  LỊCH ĐĂNG & TỔNG HỢP HÀNG ĐỢI KÊNH TẦN SỐ ĐÊM ({len(completed_finals)} BÀI)",
            f"  Xuất lúc: {time.strftime('%Y-%m-%d %H:%M:%S')}",
            "========================================================================",
            "",
        ]
        for idx, rec in enumerate(completed_finals, start=1):
            preset = rec.get("preset", "rainy-night")
            golden = GOLDEN_HOURS_BY_PRESET.get(preset, "21:30 – 23:00")
            badge = rec.get("series_badge") or "Độc lập"
            cap = rec.get("caption") or {}
            lines.extend([
                f"------------------------------------------------------------------------",
                f"BÀI #{idx:02d}: {rec.get('output_stem', '')}  |  Series: {badge}  |  Preset: {preset}",
                f"Khung giờ vàng gợi ý: {golden}",
                f"File Video : {rec.get('video_filename', '')}",
                f"File Ảnh bìa: {rec.get('cover_filename', '(không xuất)')}",
                f"File Caption: {rec.get('caption_filename', '')}",
                "",
                format_caption_txt(cap) if cap else "(Không có caption)",
                "",
            ])

        summary_path.write_text("\n".join(lines), encoding="utf-8")
        self._append_log(f"[Queue/Render] Đã xuất file tổng hợp lịch đăng -> {summary_path.name}")
        return summary_path

    def _render_worker(self) -> None:
        completed_finals: List[Dict[str, Any]] = []
        batch_failed = 0
        first_in_batch = True

        while True:
            with self._lock:
                if self._stop_render_after_current:
                    # Đưa các bài còn đang queued_render về lại ready
                    for item in self._items:
                        if item["status"] == "queued_render":
                            item["status"] = "ready"
                            item["stage"] = "Đã tạm dừng"
                    self._stop_render_after_current = False
                    self._save_index()
                    self._notify()
                    break

                target_id: Optional[str] = None
                for item in self._items:
                    if item["status"] == "queued_render":
                        item["status"] = "rendering"
                        item["progress"] = 2
                        item["stage"] = "Đang khởi động Render Engine..."
                        target_id = item["job_id"]
                        self._save_index()
                        self._notify()
                        break

                opts = dict(self._render_options)

            if target_id is None:
                break

            jdir = self.job_dir(target_id)
            try:
                job_data = self.read_job_json(target_id)
                if not job_data:
                    raise RuntimeError("Thiếu job.json trong thư mục job.")

                def _on_prog(pct: int, stage: str) -> None:
                    with self._lock:
                        it = self._find_item(target_id)
                        if it:
                            it["progress"] = pct
                            it["stage"] = stage
                            self._notify()

                res = render_job(
                    job=job_data,
                    job_dir=jdir,
                    quality=opts["quality"],
                    output_dir=OUTPUT_DIR,
                    concurrency=opts["concurrency"],
                    eco_mode=opts["eco_mode"],
                    hw_accel=opts["hw_accel"],
                    force_rebundle=opts["force_rebundle"] if first_in_batch else False,
                    on_progress=_on_prog,
                    on_log=self._append_log,
                )
                first_in_batch = False

                is_draft = res["quality"] == "draft"
                with self._lock:
                    it = self._find_item(target_id)
                    if it:
                        it["status"] = "ready" if is_draft else "done"
                        it["progress"] = 100
                        it["render_seconds"] = res["render_seconds"]
                        it["stage"] = (
                            f"Nháp 720p xong ({res['render_seconds']:.1f}s)"
                            if is_draft
                            else f"Hoàn tất trong {res['render_seconds']:.1f} giây"
                        )
                        if is_draft:
                            it["output_files"]["draft_video"] = res["video_filename"]
                        else:
                            it["output_files"]["video"] = res["video_filename"]
                            it["output_files"]["cover"] = res["cover_filename"]
                            it["output_files"]["caption"] = res["caption_filename"]
                            it["caption"] = res["caption"]
                            it["episode"] = res["episode"]
                            it["series_badge"] = res["series_badge"]
                            it["telegram_status"] = res.get("telegram_status", "skipped")
                            it["telegram_sent_at"] = res.get("telegram_sent_at", "")
                            it["telegram_error"] = res.get("telegram_error", "")
                        self._save_index()
                        self._notify()

                if not is_draft:
                    completed_finals.append(
                        {
                            "output_stem": job_data.get("outputStem", ""),
                            "song_title": job_data.get("songTitle") or job_data.get("outputStem", ""),
                            "preset": job_data.get("preset", "rainy-night"),
                            "series_badge": res.get("series_badge", ""),
                            "video_filename": res.get("video_filename", ""),
                            "cover_filename": res.get("cover_filename", ""),
                            "caption_filename": res.get("caption_filename", ""),
                            "caption": res.get("caption"),
                        }
                    )
            except Exception as exc:
                batch_failed += 1
                self._append_log(f"[Queue/Render] LỖI '{target_id}': {exc}")
                with self._lock:
                    it = self._find_item(target_id)
                    if it:
                        it["status"] = "error"
                        it["stage"] = "Lỗi render"
                        it["error_message"] = str(exc)
                        self._save_index()
                        self._notify()

        # Sau khi xong lô >= 2 bài final -> xuất file tổng hợp lịch đăng tuần & gửi tóm tắt Telegram
        summary_path = self._write_batch_summary_file(completed_finals)
        if summary_path is not None:
            with self._lock:
                self._last_batch_summary_file = summary_path.name
                self._notify()
        if len(completed_finals) >= 2:
            try:
                from telegram_notifier import send_batch_summary, should_auto_send

                if should_auto_send():
                    send_batch_summary(
                        summary_data={
                            "succeeded": len(completed_finals),
                            "failed": batch_failed,
                            "total": len(completed_finals) + batch_failed,
                            "titles": [x.get("song_title") or x.get("output_stem") for x in completed_finals],
                        },
                        summary_file_path=summary_path,
                        on_log=self._append_log,
                    )
            except Exception as tg_exc:
                self._append_log(f"[Telegram] Cảnh báo gửi tổng kết lô: {tg_exc}")

    def send_job_to_telegram_async(self, job_id: str) -> Dict[str, Any]:
        """Gửi thủ công (hoặc gửi lại) trọn gói 5 tin nhắn Telegram cho 1 bài đã render final 1080p."""
        with self._lock:
            item = self._find_item(job_id)
            if item is None:
                raise KeyError("Không tìm thấy job.")
            out = item.get("output_files") or {}
            video_name = out.get("video") or ""
            if not video_name or not (OUTPUT_DIR / video_name).exists():
                raise ValueError("Bài này chưa có bản xuất chuẩn 1080p (final) để gửi sang Telegram.")
            item["telegram_status"] = "sending"
            item["telegram_error"] = ""
            self._save_index()
            self._notify()
            item_copy = copy.deepcopy(item)

        def _worker() -> None:
            try:
                from telegram_notifier import send_job_package

                jdir = self.job_dir(job_id)
                job_data = self.read_job_json(job_id) or {}
                out_files = item_copy.get("output_files") or {}
                res = send_job_package(
                    job_data=job_data,
                    output_files={
                        "video_filename": out_files.get("video", ""),
                        "video_path": str(OUTPUT_DIR / out_files["video"]) if out_files.get("video") else "",
                        "cover_filename": out_files.get("cover", ""),
                        "cover_path": str(OUTPUT_DIR / out_files["cover"]) if out_files.get("cover") else "",
                        "caption_filename": out_files.get("caption", ""),
                        "caption_path": str(OUTPUT_DIR / out_files["caption"]) if out_files.get("caption") else "",
                        "caption": item_copy.get("caption"),
                        "render_seconds": item_copy.get("render_seconds", 0.0),
                        "episode": item_copy.get("episode", 0),
                        "series_badge": item_copy.get("series_badge", ""),
                    },
                    on_log=self._append_log,
                )
                with self._lock:
                    cur = self._find_item(job_id)
                    if cur is not None:
                        if res.get("ok"):
                            cur["telegram_status"] = "sent"
                            cur["telegram_sent_at"] = res.get("sent_at", "")
                            cur["telegram_error"] = ""
                        else:
                            cur["telegram_status"] = "failed"
                            cur["telegram_error"] = str(res.get("reason") or "Không gửi được Telegram")
                        self._save_index()
                        self._notify()
                if (jdir / "job.json").exists():
                    job_data["telegram_status"] = "sent" if res.get("ok") else "failed"
                    job_data["telegram_sent_at"] = res.get("sent_at", "")
                    job_data["telegram_error"] = "" if res.get("ok") else str(res.get("reason") or "")
                    (jdir / "job.json").write_text(
                        json.dumps(job_data, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
            except Exception as exc:
                self._append_log(f"[Telegram] Gửi thủ công '{job_id}' lỗi: {exc}")
                with self._lock:
                    cur = self._find_item(job_id)
                    if cur is not None:
                        cur["telegram_status"] = "failed"
                        cur["telegram_error"] = str(exc)
                        self._save_index()
                        self._notify()

        threading.Thread(target=_worker, daemon=True).start()
        return {"started": True, "job_id": job_id}

    def realign_job_lyrics(self, job_id: str, lyrics_text: str) -> Dict[str, Any]:
        """
        Nhận toàn bộ lời bài hát chuẩn người dùng dán vào, lọc sạch nhãn [Verse]/[Chorus],
        lưu vào `raw/pasted_lyrics.txt` và chạy lại Forced Alignment (`stable-ts align`)
        trên `audio_clean.wav` (hoặc bản gốc full nếu đã cắt điệp khúc) rồi tự động chia dòng 5–9 từ.
        """
        import re as _re
        from prepare import DEFAULT_LYRIC_OFFSET, generate_synced_lyrics

        raw_lines = []
        for ln in (lyrics_text or "").splitlines():
            s = ln.strip()
            if not s:
                continue
            # Bỏ các dòng tiêu đề đoạn như [Verse 1], [Điệp khúc], (Chorus)...
            if _re.match(r"^[\[\(][^\]\)]{1,35}[\]\)]$", s):
                continue
            raw_lines.append(s)
        cleaned_text = "\n".join(raw_lines).strip()
        if not cleaned_text:
            raise ValueError("Nội dung lời bài hát đang trống.")

        with self._lock:
            item = self._find_item(job_id)
            if item is None:
                raise KeyError("Không tìm thấy job.")
            jdir = self.job_dir(job_id)
            raw_dir = jdir / "raw"
            raw_dir.mkdir(parents=True, exist_ok=True)
            pasted_path = raw_dir / "pasted_lyrics.txt"
            pasted_path.write_text(cleaned_text + "\n", encoding="utf-8")
            item["raw_files"]["lyrics"] = pasted_path.name
            raw_audio_name = item["raw_files"].get("audio") or item["raw_files"].get("bg") or ""
            self._save_index()

        job_data = self.read_job_json(job_id)
        clean_wav = jdir / "audio_clean.wav"
        if not job_data or not clean_wav.exists():
            # Bài chưa phân tích -> chỉ lưu sẵn lời để lúc bấm "Phân tích tất cả" tự align
            with self._lock:
                self._notify()
                cur = copy.deepcopy(self._find_item(job_id))
            return {
                "aligned_now": False,
                "message": "Đã lưu lời bài hát chuẩn! Bấm 'Phân tích tất cả' để căn khớp tự động.",
                "item": cur,
                "job": job_data,
                "line_count": len(raw_lines),
            }

        duration_sec = float(job_data.get("durationInSeconds") or 30.0)
        trim_start_sec = float(job_data.get("trimStartSec") or 0.0)
        offset_sec = float(job_data.get("offset", DEFAULT_LYRIC_OFFSET))
        full_src = (raw_dir / raw_audio_name) if (raw_audio_name and (raw_dir / raw_audio_name).exists()) else clean_wav

        self._append_log(f"[Lyrics/Realign] Đang căn khớp & chia lại lời chuẩn cho '{job_data.get('songTitle') or job_id}'...")
        new_lyrics, mode = generate_synced_lyrics(
            clean_wav=clean_wav,
            full_audio_wav=full_src,
            duration_sec=duration_sec,
            trim_start_sec=trim_start_sec,
            lyrics_text_override=cleaned_text,
            offset_sec=offset_sec,
        )

        job_data["lyrics"] = new_lyrics
        job_data["lyric_source"] = mode
        if not job_data.get("cover_quote") and new_lyrics:
            short = next((str(x.get("text", "")).strip() for x in new_lyrics if 8 <= len(str(x.get("text", "")).strip()) <= 45), "")
            job_data["cover_quote"] = short or str(new_lyrics[0].get("text", "")).strip()[:45]
        self.write_job_json(job_id, job_data)

        with self._lock:
            cur_item = self._find_item(job_id)
            if cur_item is not None:
                cur_item["stage"] = f"Đã căn khớp lại {len(new_lyrics)} câu lời chuẩn"
                self._save_index()
                self._notify()
                cur_copy = copy.deepcopy(cur_item)
            else:
                cur_copy = None

        self._append_log(f"[Lyrics/Realign] Hoàn tất: {len(new_lyrics)} câu lời đã khớp từng từ ({mode}).")
        return {
            "aligned_now": True,
            "message": f"Đã căn khớp & chia lại thành {len(new_lyrics)} câu chuẩn từng từ!",
            "item": cur_copy,
            "job": job_data,
            "line_count": len(new_lyrics),
        }

    def get_raw_audio_path(self, job_id: str) -> Path:
        """Trả về đường dẫn file nhạc/video gốc chưa cắt trong `jobs/<job_id>/raw/`."""
        with self._lock:
            item = self._find_item(job_id)
            if item is None:
                raise KeyError("Không tìm thấy job.")
            raw_files = item.get("raw_files") or {}
            fname = raw_files.get("audio") or raw_files.get("bg") or ""
        if not fname:
            raise FileNotFoundError("Job này không có file âm thanh gốc.")
        path = self.job_dir(job_id) / "raw" / fname
        if not path.exists():
            raise FileNotFoundError(f"Không tìm thấy file gốc: {fname}")
        return path

    def retrim_job_audio(
        self,
        job_id: str,
        start_sec: float,
        end_sec: Optional[float] = None,
        duration_sec: Optional[float] = None,
        realign_lyrics: bool = True,
    ) -> Dict[str, Any]:
        """
        Cắt lại đúng đoạn nhạc `[start_sec, end_sec]` (hoặc `start_sec + duration_sec`, tối đa 59s)
        từ file gốc trong `jobs/<job_id>/raw/`, chuẩn hóa lại `-14 LUFS` + trộn âm nền + fade,
        và tự động căn khớp lại lời bài hát cho đoạn mới.
        """
        from audio_master import master_to_clean_wav, remaster_from_clean
        from prepare import (
            DEFAULT_LYRIC_OFFSET,
            MAX_TIKTOK_SECONDS,
            extract_cover_quote,
            generate_synced_lyrics,
            probe_media,
        )

        raw_src = self.get_raw_audio_path(job_id)
        raw_dur = float(probe_media(raw_src)["duration"])
        if raw_dur <= 0.5:
            raise ValueError("File âm thanh gốc quá ngắn hoặc không đọc được.")

        start_s = max(0.0, min(float(start_sec), max(0.0, raw_dur - 2.0)))
        if end_sec is not None and float(end_sec) > start_s + 1.0:
            clip_dur = min(MAX_TIKTOK_SECONDS, float(end_sec) - start_s, raw_dur - start_s)
        elif duration_sec is not None and float(duration_sec) >= 2.0:
            clip_dur = min(MAX_TIKTOK_SECONDS, float(duration_sec), raw_dur - start_s)
        else:
            clip_dur = min(40.0, raw_dur - start_s)
        clip_dur = max(2.0, round(clip_dur, 3))
        end_s = round(start_s + clip_dur, 3)

        jdir = self.job_dir(job_id)
        clean_wav = jdir / "audio_clean.wav"
        final_mp3 = jdir / "audio.mp3"
        job_data = self.read_job_json(job_id)

        with self._lock:
            item = self._find_item(job_id)
            if item is None:
                raise KeyError("Không tìm thấy job.")
            cfg = dict(item.get("config") or {})
            lyrics_fname = (item.get("raw_files") or {}).get("lyrics") or ""

        preset = str((job_data or {}).get("preset") or cfg.get("preset") or "rainy-night")
        if preset == "auto":
            preset = "rainy-night"
        enable_master = bool((job_data or {}).get("enable_audio_master", cfg.get("enable_audio_master", True)))
        target_lufs = float((job_data or {}).get("target_lufs", cfg.get("target_lufs", -14.0)))
        fade_in = float((job_data or {}).get("fade_in", cfg.get("fade_in", 0.8)))
        fade_out = float((job_data or {}).get("fade_out", cfg.get("fade_out", 2.2)))
        ambient_type = str((job_data or {}).get("ambient_type", cfg.get("ambient_type", "auto")))
        ambient_volume = float((job_data or {}).get("ambient_volume", cfg.get("ambient_volume", 0.12)))
        offset_sec = float((job_data or {}).get("offset", cfg.get("offset", DEFAULT_LYRIC_OFFSET)))

        self._append_log(
            f"[Audio/Retrim] Đang cắt lại '{raw_src.name}' từ {start_s:.1f}s -> {end_s:.1f}s ({clip_dur:.1f}s)..."
        )
        clean_info = master_to_clean_wav(
            input_audio=raw_src,
            clean_wav_dest=clean_wav,
            target_lufs=target_lufs,
            enable_master=enable_master,
            trim_start=start_s,
            trim_duration=clip_dur,
        )
        audio_report = remaster_from_clean(
            clean_wav=clean_wav,
            output_mp3=final_mp3,
            preset=preset,
            ambient_type=ambient_type,
            ambient_volume=ambient_volume,
            fade_in=fade_in,
            fade_out=fade_out,
            input_lufs=clean_info.get("input_lufs"),
        )
        actual_dur = float(audio_report["duration"])

        if job_data is None:
            # Nếu bài chưa phân tích, chỉ lưu mốc trim vào config để khi phân tích tự dùng
            with self._lock:
                cur = self._find_item(job_id)
                if cur is not None:
                    cur["config"]["trim_start_override"] = round(start_s, 3)
                    cur["config"]["trim_end_override"] = round(start_s + actual_dur, 3)
                    self._save_index()
                    self._notify()
                    cur_copy = copy.deepcopy(cur)
                else:
                    cur_copy = None
            return {
                "message": f"Đã lưu mốc cắt {start_s:.1f}s -> {start_s + actual_dur:.1f}s. Bấm 'Phân tích tất cả' để chạy!",
                "item": cur_copy,
                "job": None,
                "audio_url": f"/jobs/{job_id}/audio.mp3?t={int(time.time() * 1000)}",
            }

        job_data["durationSec"] = round(actual_dur, 3)
        job_data["audioTrimStartSec"] = round(start_s, 3)
        job_data["audioTrimEndSec"] = round(start_s + actual_dur, 3)
        job_data["fullAudioDurationSec"] = round(raw_dur, 3)
        job_data["audio_report"] = audio_report
        job_data["fade_in"] = float(audio_report["fade_in"])
        job_data["fade_out"] = float(audio_report["fade_out"])

        if realign_lyrics:
            lyrics_path = (jdir / "raw" / lyrics_fname) if lyrics_fname else None
            if lyrics_path and not lyrics_path.exists():
                lyrics_path = None
            new_lyrics, mode = generate_synced_lyrics(
                clean_wav=clean_wav,
                full_audio_wav=raw_src,
                duration_sec=actual_dur,
                trim_start_sec=start_s,
                lyrics_path=lyrics_path,
                offset_sec=offset_sec,
            )
            job_data["lyrics"] = new_lyrics
            job_data["lyricsSource"] = mode
            job_data["cover_quote"] = extract_cover_quote(new_lyrics, max_chars=45)

        self.write_job_json(job_id, job_data)

        with self._lock:
            cur = self._find_item(job_id)
            if cur is not None:
                cur["config"]["trim_start_override"] = round(start_s, 3)
                cur["config"]["trim_end_override"] = round(start_s + actual_dur, 3)
                cur["stage"] = f"Đã cắt lại {start_s:.1f}s → {start_s + actual_dur:.1f}s ({actual_dur:.1f}s)"
                self._save_index()
                self._notify()
                cur_copy = copy.deepcopy(cur)
            else:
                cur_copy = None

        self._append_log(
            f"[Audio/Retrim] Hoàn tất đoạn {start_s:.1f}s -> {start_s + actual_dur:.1f}s "
            f"(LUFS: {audio_report['output_lufs']} | {len(job_data.get('lyrics', []))} câu lời)."
        )
        return {
            "message": f"Đã cắt lại đoạn {start_s:.1f}s → {start_s + actual_dur:.1f}s ({actual_dur:.1f}s)!",
            "item": cur_copy,
            "job": job_data,
            "audio_url": f"/jobs/{job_id}/audio.mp3?t={int(time.time() * 1000)}",
        }

    def sync_job_for_studio(self, job_id: str) -> None:
        """Đồng bộ 1 job sang `remotion/public/active/` và `current_job.json` để mở Remotion Studio."""
        jdir = self.job_dir(job_id)
        job_data = self.read_job_json(job_id)
        if not job_data:
            raise KeyError("Job chưa có dữ liệu để xem trong Remotion Studio.")
        sync_job_assets_to_dir(jdir, REMOTION_ACTIVE_DIR, REMOTION_BRAND_DIR)
        CURRENT_JOB_PATH.write_text(
            json.dumps(job_data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    # --- Tải nhạc trực tiếp từ Link TikTok / YouTube / SoundCloud ---

    def add_downloaded_track(
        self,
        dl_meta: Dict[str, Any],
        auto_match_schedule: bool = True,
        forced_slot: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Tạo job mới trong `jobs/<job_id>/` từ kết quả `download_audio(...)` và gắn metadata nguồn."""
        mp3_path = Path(dl_meta["mp3_path"])
        if not mp3_path.exists():
            raise FileNotFoundError(f"Không tìm thấy file MP3 đã tải: {mp3_path}")

        mp3_bytes = mp3_path.read_bytes()
        created = self.add_uploaded_files(
            [(mp3_path.name, mp3_bytes)],
            default_config={
                "song_title": dl_meta.get("detected_title") or "",
                "artist": dl_meta.get("detected_artist") or "",
            },
            auto_match_schedule=auto_match_schedule,
            forced_slot=forced_slot,
        )
        item = created[0]
        job_id = item["job_id"]

        with self._lock:
            cur = self._find_item(job_id)
            if cur is not None:
                cur["source_url"] = dl_meta.get("source_url", "")
                cur["source_platform"] = dl_meta.get("source_platform", "")
                cur["tiktok_sound_hint"] = dl_meta.get("tiktok_sound_hint", "")
                cur["config"]["source_url"] = cur["source_url"]
                cur["config"]["source_platform"] = cur["source_platform"]
                cur["config"]["tiktok_sound_hint"] = cur["tiktok_sound_hint"]
                self._save_index()
                self._notify()
                return copy.deepcopy(cur)

        return item

    def download_to_schedule_slot(self, day: int, url: str) -> Dict[str, Any]:
        """Tải 1 link TikTok/YouTube/SoundCloud và nạp thẳng vào đúng ô Ngày `{day}` trong Lịch 15 ngày."""
        slot = get_slot_by_day(day)
        if slot is None:
            raise KeyError(f"Không tìm thấy suất Ngày {day} trong config/launch_plan_15days.json.")

        # Validate URL sớm để trả lỗi tiếng Việt rõ ràng (ví dụ link /music/ của TikTok)
        classify_url(url)

        import tempfile

        preferred = f"{slot.get('title', '')} - {slot.get('artist', '')}".strip(" -")
        with tempfile.TemporaryDirectory(prefix=f"dl_day{day}_") as td:
            dl_meta = download_audio(url, Path(td), preferred_filename=preferred or None)
            item = self.add_downloaded_track(
                dl_meta,
                auto_match_schedule=False,
                forced_slot=slot,
            )
            self._append_log(
                f"[Downloader] Đã tải ({dl_meta['source_platform']}) -> gán vào Ngày {day:02d}: {item['song_title']}"
            )
            return {
                "item": item,
                "download_meta": dl_meta,
                "queue": self.get_snapshot(),
                "schedule": self.get_schedule_with_status(),
            }

    def start_download_urls(
        self,
        urls: List[str],
        auto_match_schedule: bool = True,
        auto_analyze: bool = False,
    ) -> Dict[str, Any]:
        """Khởi chạy luồng nền tải tuần tự danh sách link (nghỉ YTDLP_DOWNLOAD_DELAY giữa các link)."""
        clean_urls = [u.strip() for u in urls if u and u.strip()]
        if not clean_urls:
            raise ValueError("Danh sách link đang trống.")

        with self._lock:
            if self._download_thread and self._download_thread.is_alive():
                raise RuntimeError("Đang có một tiến trình tải link khác chạy. Vui lòng đợi hoàn tất.")
            self._download_state = {
                "is_downloading": True,
                "current": 0,
                "total": len(clean_urls),
                "stage": f"Chuẩn bị tải {len(clean_urls)} link...",
                "errors": [],
            }
            self._notify()
            self._download_thread = threading.Thread(
                target=self._download_worker,
                args=(clean_urls, auto_match_schedule, auto_analyze),
                daemon=True,
            )
            self._download_thread.start()

        return {"started": True, "total": len(clean_urls)}

    def _download_worker(
        self,
        urls: List[str],
        auto_match_schedule: bool,
        auto_analyze: bool,
    ) -> None:
        import tempfile

        delay = get_download_delay()
        succeeded_ids: List[str] = []
        errors: List[str] = []

        for idx, url in enumerate(urls, start=1):
            with self._lock:
                self._download_state["current"] = idx
                self._download_state["stage"] = f"Đang tải link {idx}/{len(urls)}..."
                self._notify()

            try:
                classify_url(url)
                with tempfile.TemporaryDirectory(prefix="dl_batch_") as td:
                    dl_meta = download_audio(url, Path(td))
                    item = self.add_downloaded_track(
                        dl_meta,
                        auto_match_schedule=auto_match_schedule,
                        forced_slot=None,
                    )
                    succeeded_ids.append(item["job_id"])
                    day_note = f" (khớp Ngày {item['scheduled_day']:02d})" if item.get("scheduled_day") else ""
                    self._append_log(
                        f"[Downloader] ({idx}/{len(urls)}) OK: {item['song_title'] or item['output_stem']}{day_note}"
                    )
            except Exception as exc:
                err_msg = f"Link {idx}/{len(urls)} lỗi: {exc}"
                errors.append(err_msg)
                self._append_log(f"[Downloader] {err_msg}")
                with self._lock:
                    self._download_state["errors"] = list(errors)
                    self._notify()

            if idx < len(urls) and delay > 0:
                time.sleep(delay)

        with self._lock:
            self._download_state["is_downloading"] = False
            self._download_state["stage"] = (
                f"Tải xong {len(succeeded_ids)}/{len(urls)} link"
                + (f" ({len(errors)} lỗi)" if errors else "!")
            )
            self._download_state["errors"] = list(errors)
            self._notify()

        if auto_analyze and succeeded_ids:
            self.start_analyze(job_ids=succeeded_ids)
