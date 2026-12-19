#!/usr/bin/env python3
"""
Quản lý trạng thái bền vững trong `.state.json` (luôn đọc/ghi UTF-8):
- brand_settings (kênh @tansodem.fm, watermark, outro)
- series_counters (bộ đếm tập từng Series, CHỈ tăng khi render final 1080p thành công)
- used_pinned_comments (xoay vòng 20 bình luận ghim chống trùng)
- last_preset, used_unsplash_ids, used_pixabay_ids, last_local_bg
"""

from __future__ import annotations

import copy
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from brand_config import DEFAULT_BRAND_SETTINGS, PRESET_ORDER, SERIES_CONFIG  # noqa: E402

STATE_FILE_PATH = PROJECT_ROOT / ".state.json"
_STATE_LOCK = threading.Lock()


def _default_series_counters() -> Dict[str, int]:
    return {k: 0 for k in SERIES_CONFIG.keys() if k != "none"}


def _default_state() -> Dict[str, Any]:
    return {
        "brand_settings": copy.deepcopy(DEFAULT_BRAND_SETTINGS),
        "series_counters": _default_series_counters(),
        "used_pinned_comments": [],
        "last_preset": "",
        "used_unsplash_ids": [],
        "used_pixabay_ids": [],
        "last_local_bg": {},
        "caption_opener_idx": 0,
        "caption_format_tag_idx": 0,
        "total_prepared": 0,
        "updated_at": "",
    }


def load_state() -> Dict[str, Any]:
    with _STATE_LOCK:
        state = _default_state()
        if STATE_FILE_PATH.exists():
            try:
                loaded = json.loads(STATE_FILE_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    # Hợp nhất brand_settings & series_counters cẩn thận để không mất key mặc định
                    bs = loaded.pop("brand_settings", None)
                    sc = loaded.pop("series_counters", None)
                    state.update(loaded)
                    if isinstance(bs, dict):
                        state["brand_settings"].update(bs)
                    if isinstance(sc, dict):
                        for k, v in sc.items():
                            if k in state["series_counters"]:
                                state["series_counters"][k] = max(0, int(v))
            except Exception:
                pass

        for list_key in ("used_unsplash_ids", "used_pixabay_ids", "used_pinned_comments"):
            if not isinstance(state.get(list_key), list):
                state[list_key] = []
        if not isinstance(state.get("last_local_bg"), dict):
            state["last_local_bg"] = {}
        return state


def save_state(state: Dict[str, Any]) -> None:
    with _STATE_LOCK:
        state["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        for list_key in ("used_unsplash_ids", "used_pixabay_ids"):
            if isinstance(state.get(list_key), list) and len(state[list_key]) > 300:
                state[list_key] = state[list_key][-300:]
        STATE_FILE_PATH.write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )


def get_brand_settings() -> Dict[str, Any]:
    return copy.deepcopy(load_state()["brand_settings"])


def update_brand_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    state = load_state()
    bs = state["brand_settings"]
    if "channel_handle" in updates and updates["channel_handle"] is not None:
        bs["channel_handle"] = str(updates["channel_handle"]).strip() or "@tansodem.fm"
    if "show_watermark" in updates and updates["show_watermark"] is not None:
        bs["show_watermark"] = bool(updates["show_watermark"])
    if "watermark_position" in updates and updates["watermark_position"] in ("bottom-safe", "top-left"):
        bs["watermark_position"] = updates["watermark_position"]
    if "watermark_opacity" in updates and updates["watermark_opacity"] is not None:
        bs["watermark_opacity"] = round(min(0.65, max(0.15, float(updates["watermark_opacity"]))), 2)
    if "show_outro" in updates and updates["show_outro"] is not None:
        bs["show_outro"] = bool(updates["show_outro"])
    if "outro_duration" in updates and updates["outro_duration"] is not None:
        bs["outro_duration"] = round(min(3.5, max(1.5, float(updates["outro_duration"]))), 2)
    if "outro_text" in updates and updates["outro_text"] is not None:
        bs["outro_text"] = str(updates["outro_text"]).strip()
    if "auto_send_telegram" in updates and updates["auto_send_telegram"] is not None:
        bs["auto_send_telegram"] = bool(updates["auto_send_telegram"])

    state["brand_settings"] = bs
    save_state(state)
    return copy.deepcopy(bs)


def peek_next_episode(series_id: str) -> int:
    """Xem trước số tập tiếp theo của Series mà KHÔNG ghi tăng bộ đếm."""
    if not series_id or series_id == "none" or series_id not in SERIES_CONFIG:
        return 0
    state = load_state()
    current = int(state["series_counters"].get(series_id, 0))
    return current + 1


def commit_series_episode(series_id: str, rendered_episode: int) -> int:
    """
    Chỉ gọi khi render bản `final` 1080p thành công.
    Cập nhật `series_counters[series_id]` lên tối thiểu `rendered_episode`.
    """
    if not series_id or series_id == "none" or series_id not in SERIES_CONFIG:
        return 0
    state = load_state()
    cur = int(state["series_counters"].get(series_id, 0))
    new_val = max(cur + 1, int(rendered_episode)) if rendered_episode > 0 else cur + 1
    state["series_counters"][series_id] = new_val
    save_state(state)
    return new_val


def get_all_series_counters() -> Dict[str, int]:
    return copy.deepcopy(load_state()["series_counters"])


def next_rotating_preset(commit: bool = True) -> str:
    state = load_state()
    last = state.get("last_preset", "")
    if last in PRESET_ORDER:
        chosen = PRESET_ORDER[(PRESET_ORDER.index(last) + 1) % len(PRESET_ORDER)]
    else:
        chosen = PRESET_ORDER[0]
    if commit:
        state["last_preset"] = chosen
        state["total_prepared"] = int(state.get("total_prepared", 0)) + 1
        save_state(state)
    return chosen


def record_preset(preset: str) -> None:
    if preset not in PRESET_ORDER:
        return
    state = load_state()
    state["last_preset"] = preset
    state["total_prepared"] = int(state.get("total_prepared", 0)) + 1
    save_state(state)


def reset_clean_state(keep_brand: bool = True) -> Dict[str, Any]:
    """Reset .state.json về sạch sẽ nhưng giữ nguyên brand_settings của @tansodem.fm."""
    brand = get_brand_settings() if keep_brand else copy.deepcopy(DEFAULT_BRAND_SETTINGS)
    clean = _default_state()
    clean["brand_settings"] = brand
    save_state(clean)
    return clean
