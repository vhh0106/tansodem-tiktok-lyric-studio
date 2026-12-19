#!/usr/bin/env python3
"""
scripts/schedule_matcher.py
---------------------------
Quản lý Chu kỳ & Lịch phát sóng 15 ngày (và chu kỳ mở rộng Ngày 16+) cho kênh Tần Số Đêm:
- Đọc/ghi `config/launch_plan_15days.json` chuẩn UTF-8.
- Chuẩn hóa tên file (chữ thường, bỏ dấu tiếng Việt kể cả đ/Đ, bỏ ký tự ngăn cách) để khớp thông minh
  với `match_keywords` và `title`.
- Áp toàn bộ thông số của suất phát sóng vào cấu hình job (khôi phục tên hiển thị có dấu chuẩn,
  preset, ambient_type, ambient_volume, series_id, episode_override, clip_duration,
  custom_caption_opener, pinned_comment_override, scheduled_day, scheduled_cycle, scheduled_time, schedule_slot_id).
- Sắp xếp danh sách job theo `scheduled_day` tăng dần (các bài ngoài lịch nối tiếp phía sau).
- Sinh chu kỳ lưới 3 cột mở rộng (`generate_next_cycle`) cho các tuần sau.
- Xuất bảng theo dõi Google Sheets / Excel `output/LICH_DANG_15_NGAY.csv` chuẩn `utf-8-sig`.
"""

from __future__ import annotations

import copy
import csv
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from brand_config import (  # noqa: E402
    ALL_PINNED_COMMENTS,
    AMBIENT_FX_BY_PRESET,
    format_series_badge,
)

CONFIG_DIR = PROJECT_ROOT / "config"
LAUNCH_PLAN_PATH = CONFIG_DIR / "launch_plan_15days.json"
OUTPUT_DIR = PROJECT_ROOT / "output"


def normalize_for_match(text: str) -> str:
    """Chuyển về chữ thường, bỏ dấu tiếng Việt (kể cả đ/Đ) và bỏ ký tự ngăn cách để so khớp linh hoạt."""
    s = (text or "").replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", s)
    no_accents = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    # Thay mọi ký tự ngăn cách (- _ / . ( ) ,) thành khoảng trắng rồi gom gọn
    cleaned = re.sub(r"[^a-zA-Z0-9]+", " ", no_accents).strip().lower()
    return re.sub(r"\s+", " ", cleaned)


def load_launch_plan(path: Path = LAUNCH_PLAN_PATH) -> Dict[str, Any]:
    if not path.exists():
        return {"channel": "@tansodem.fm", "channel_name": "Tần Số Đêm", "slots": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data.get("slots"), list):
        data["slots"] = []
    return data


def save_launch_plan(plan: Dict[str, Any], path: Path = LAUNCH_PLAN_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    plan["slots"] = sorted(plan.get("slots", []), key=lambda s: int(s.get("day", 0)))
    path.write_text(
        json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def get_slot_by_day(day: int, plan: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    data = plan or load_launch_plan()
    for slot in data.get("slots", []):
        if int(slot.get("day", -1)) == int(day):
            return slot
    return None


def update_slot_by_day(day: int, updates: Dict[str, Any], path: Path = LAUNCH_PLAN_PATH) -> Dict[str, Any]:
    plan = load_launch_plan(path)
    target = get_slot_by_day(day, plan)
    if target is None:
        raise KeyError(f"Không tìm thấy suất phát sóng Ngày {day}.")

    allowed_fields = (
        "post_time", "title", "artist", "match_keywords", "preset",
        "ambient_type", "ambient_volume", "series_id", "episode",
        "clip_duration", "caption_opener", "pinned_comment_id",
    )
    for k in allowed_fields:
        if k in updates and updates[k] is not None:
            target[k] = updates[k]
    if "episode" in updates and updates["episode"] in ("", 0, None):
        target["episode"] = None
    if "pinned_comment_id" in updates and updates["pinned_comment_id"] in ("", 0, None):
        target["pinned_comment_id"] = None

    save_launch_plan(plan, path)
    return copy.deepcopy(target)


def match_filename_to_slot(
    filename_or_stem: str,
    plan: Optional[Dict[str, Any]] = None,
    used_slot_ids: Optional[set[str]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Khớp tên file (vd: `3107-3 - Wn, Nau.mp3`, `La Lung - Vu.mp3`, `Duong Toi Cho Em Ve.mp3`)
    với 1 suất trong `launch_plan_15days.json`.
    Ưu tiên từ khóa dài hơn (độ đặc hiệu cao hơn) để tránh khớp nhầm.
    """
    data = plan or load_launch_plan()
    stem = Path(filename_or_stem).stem if "." in filename_or_stem else filename_or_stem
    norm_stem = normalize_for_match(stem)
    compact_stem = norm_stem.replace(" ", "")
    if not norm_stem:
        return None

    used = used_slot_ids or set()
    best_slot: Optional[Dict[str, Any]] = None
    best_score = -1

    for slot in data.get("slots", []):
        sid = str(slot.get("slot_id") or f"day-{int(slot.get('day', 0)):02d}")
        if sid in used:
            continue

        candidates: List[str] = list(slot.get("match_keywords") or [])
        if slot.get("title"):
            candidates.append(str(slot["title"]))
            # Bỏ phần trong ngoặc như (Lofi), (Acoustic), (Yesterday) để tăng độ khớp
            no_paren = re.sub(r"\([^)]*\)", "", str(slot["title"])).strip()
            if no_paren and len(no_paren) >= 4:
                candidates.append(no_paren)

        for kw in candidates:
            norm_kw = normalize_for_match(kw)
            if not norm_kw or len(norm_kw) < 3:
                continue
            compact_kw = norm_kw.replace(" ", "")
            matched = False
            score = 0
            if norm_kw == norm_stem:
                matched = True
                score = 1000 + len(norm_kw)
            elif norm_kw in norm_stem:
                matched = True
                score = 500 + len(norm_kw)
            elif len(compact_kw) >= 4 and compact_kw in compact_stem:
                matched = True
                score = 300 + len(compact_kw)

            if matched and score > best_score:
                best_score = score
                best_slot = slot

    return copy.deepcopy(best_slot) if best_slot is not None else None


def build_schedule_overrides(slot: Dict[str, Any]) -> Dict[str, Any]:
    """Chuyển 1 ô lịch thành bộ tham số ghi đè đầy đủ cho `prepare.py` / `job.json`."""
    preset = str(slot.get("preset") or "rainy-night")
    series_id = str(slot.get("series_id") or "none")
    ep = slot.get("episode")
    ep_int = int(ep) if (ep is not None and str(ep).strip() != "" and int(ep) > 0) else None
    pin_id = slot.get("pinned_comment_id")
    pin_int = int(pin_id) if (pin_id is not None and str(pin_id).strip() != "" and int(pin_id) > 0) else None

    return {
        "songTitle": str(slot.get("title") or "").strip(),
        "artist": str(slot.get("artist") or "").strip(),
        "preset": preset,
        "ambient_fx": AMBIENT_FX_BY_PRESET.get(preset, "rain"),
        "ambient_type": str(slot.get("ambient_type") or "auto"),
        "ambient_volume": float(slot.get("ambient_volume", 0.12)),
        "series_id": series_id,
        "episode_override": ep_int,
        "episode": ep_int or 0,
        "series_badge": format_series_badge(series_id, ep_int or 0),
        "clip_duration": float(slot.get("clip_duration") or 40.0),
        "custom_caption_opener": str(slot.get("caption_opener") or "").strip(),
        "pinned_comment_override": pin_int,
        "scheduled_day": int(slot.get("day", 0)),
        "scheduled_cycle": int(slot.get("cycle", 0)),
        "scheduled_time": str(slot.get("post_time") or "22:00"),
        "schedule_slot_id": str(slot.get("slot_id") or f"day-{int(slot.get('day', 0)):02d}"),
    }


def sort_items_by_schedule_day(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Sắp xếp danh sách job theo `scheduled_day` tăng dần; bài ngoài lịch giữ nguyên thứ tự ở phía sau."""
    def _sort_key(pair: Tuple[int, Dict[str, Any]]) -> Tuple[int, int, int]:
        orig_idx, item = pair
        day = item.get("scheduled_day") or (item.get("config") or {}).get("scheduled_day")
        if day is not None and int(day) > 0:
            return (0, int(day), orig_idx)
        return (1, 999999, orig_idx)

    indexed = list(enumerate(items))
    indexed.sort(key=_sort_key)
    return [item for _, item in indexed]


def generate_next_cycle(
    start_day: Optional[int] = None,
    num_cycles: int = 1,
    path: Path = LAUNCH_PLAN_PATH,
    save: bool = True,
) -> List[Dict[str, Any]]:
    """
    Sinh thêm `num_cycles` chu kỳ lưới 3 cột mới theo khuôn mẫu chuẩn của Tần Số Đêm:
    - Cột 1: rainy-night | 22:00 | rain 12%
    - Cột 2: warm-sunset | 17:45 | waves 10%
    - Cột 3: minimal-film | 12:00 / 22:00 (xen kẽ) | vinyl 12%
    """
    plan = load_launch_plan(path)
    existing = plan.get("slots", [])
    if start_day is None:
        max_day = max((int(s.get("day", 0)) for s in existing), default=0)
        cur_day = max_day + 1
    else:
        cur_day = int(start_day)

    max_cycle = max((int(s.get("cycle", 0)) for s in existing), default=0)
    template_cols = [
        {"preset": "rainy-night", "post_time": "22:00", "ambient_type": "rain", "ambient_volume": 0.12, "clip_duration": 40},
        {"preset": "warm-sunset", "post_time": "17:45", "ambient_type": "waves", "ambient_volume": 0.10, "clip_duration": 38},
        {"preset": "minimal-film", "post_time": "22:00", "ambient_type": "vinyl", "ambient_volume": 0.12, "clip_duration": 38},
    ]

    added: List[Dict[str, Any]] = []
    for c_idx in range(max(1, int(num_cycles))):
        cycle_num = max_cycle + c_idx + 1
        for col_idx, tpl in enumerate(template_cols):
            post_time = tpl["post_time"]
            if col_idx == 2 and cycle_num % 2 == 0:
                post_time = "12:00"
            slot = {
                "slot_id": f"day-{cur_day:02d}",
                "day": cur_day,
                "cycle": cycle_num,
                "post_time": post_time,
                "title": f"Bài hát Ngày {cur_day}",
                "artist": "",
                "match_keywords": [],
                "preset": tpl["preset"],
                "ambient_type": tpl["ambient_type"],
                "ambient_volume": tpl["ambient_volume"],
                "series_id": "none",
                "episode": None,
                "clip_duration": tpl["clip_duration"],
                "caption_opener": "",
                "pinned_comment_id": None,
            }
            added.append(slot)
            cur_day += 1

    if save:
        plan["slots"].extend(added)
        save_launch_plan(plan, path)

    return added


def export_schedule_csv(
    queue_items: Optional[List[Dict[str, Any]]] = None,
    output_path: Path = OUTPUT_DIR / "LICH_DANG_15_NGAY.csv",
    plan_path: Path = LAUNCH_PLAN_PATH,
) -> Path:
    """
    Xuất bảng theo dõi Google Sheets / Excel chuẩn `utf-8-sig` (không lỗi dấu tiếng Việt trên Excel)
    kèm đủ 4 cột trống theo dõi sau 48 giờ.
    """
    from generate_caption import build_hashtags_seo

    plan = load_launch_plan(plan_path)
    slots = plan.get("slots", [])

    items_by_slot: Dict[str, Dict[str, Any]] = {}
    for it in (queue_items or []):
        sid = it.get("schedule_slot_id") or (it.get("config") or {}).get("schedule_slot_id")
        if sid:
            items_by_slot[str(sid)] = it

    output_path.parent.mkdir(parents=True, exist_ok=True)

    headers = [
        "Ngày",
        "Chu kỳ",
        "Giờ vàng",
        "Bài hát",
        "Ca sĩ",
        "Preset",
        "Âm nền",
        "Series",
        "Thời lượng (s)",
        "File Video",
        "File Ảnh bìa",
        "Caption mở đầu",
        "Hashtag SEO",
        "Bình luận ghim",
        "Trạng thái",
        "Giữ chân 3s (%)",
        "Xem TB (s)",
        "Lượt Lưu",
        "Bài khán giả xin",
    ]

    with output_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)

        for slot in slots:
            sid = str(slot.get("slot_id") or f"day-{int(slot.get('day', 0)):02d}")
            matched_item = items_by_slot.get(sid)

            title = str(slot.get("title") or "")
            artist = str(slot.get("artist") or "")
            preset = str(slot.get("preset") or "rainy-night")
            amb = f"{slot.get('ambient_type', 'none')} ({int(float(slot.get('ambient_volume', 0)) * 100)}%)"
            series_id = str(slot.get("series_id") or "none")
            ep = slot.get("episode")
            series_str = format_series_badge(series_id, int(ep)) if (series_id != "none" and ep) else "Độc lập"

            outs = (matched_item.get("output_files") if matched_item else None) or {}
            video_fname = outs.get("video", "")
            cover_fname = outs.get("cover", "")
            cap = (matched_item.get("caption") if matched_item else None) or {}

            caption_opener = cap.get("caption1") or str(slot.get("caption_opener") or "")
            if cap.get("hashtags"):
                hashtags_str = " ".join(cap["hashtags"])
            else:
                hashtags_str = " ".join(build_hashtags_seo(title, artist, series_id))

            pin_id = slot.get("pinned_comment_id")
            if cap.get("pin_comment"):
                pin_text = cap["pin_comment"]
            elif pin_id and 1 <= int(pin_id) <= len(ALL_PINNED_COMMENTS):
                pin_text = ALL_PINNED_COMMENTS[int(pin_id) - 1]
            else:
                pin_text = ""

            if matched_item is None:
                status_vi = "Chưa nạp MP3"
            elif matched_item.get("status") == "done":
                status_vi = "Đã xuất xong"
            elif matched_item.get("status") == "ready":
                status_vi = "Sẵn sàng xuất"
            else:
                status_vi = f"Đã khớp ({matched_item.get('status')})"

            writer.writerow([
                f"Ngày {int(slot.get('day', 0)):02d}",
                f"Chu kỳ {int(slot.get('cycle', 1))}",
                str(slot.get("post_time") or ""),
                title,
                artist,
                preset,
                amb,
                series_str,
                int(float(slot.get("clip_duration") or 40)),
                video_fname,
                cover_fname,
                caption_opener,
                hashtags_str,
                pin_text,
                status_vi,
                "",  # Giữ chân 3s (%)
                "",  # Xem TB (s)
                "",  # Lượt Lưu
                "",  # Bài khán giả xin
            ])

    return output_path
