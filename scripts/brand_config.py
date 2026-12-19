#!/usr/bin/env python3
"""
scripts/brand_config.py
-----------------------
Cấu hình thương hiệu mặc định cho kênh Tần Số Đêm (@tansodem.fm),
định nghĩa 5 Series (SERIES_CONFIG) và 20 mẫu bình luận ghim chuẩn tương tác.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", encoding="utf-8")

BRAND_DIR = PROJECT_ROOT / "assets" / "brand"
BRAND_LOGO_PATH = BRAND_DIR / "logo.png"

PRESET_ORDER: List[str] = ["rainy-night", "warm-sunset", "minimal-film"]

AMBIENT_BY_PRESET: Dict[str, str] = {
    "rainy-night": "rain",
    "warm-sunset": "waves",
    "minimal-film": "vinyl",
}

AMBIENT_FX_BY_PRESET: Dict[str, str] = {
    "rainy-night": "rain",
    "warm-sunset": "bokeh",
    "minimal-film": "film-dust",
}

GOLDEN_HOURS_BY_PRESET: Dict[str, str] = {
    "rainy-night": "22:00 – 23:30 (Đêm khuya chill)",
    "warm-sunset": "17:30 – 19:00 (Hoàng hôn / tan tầm)",
    "minimal-film": "20:30 – 22:00 (Tối thư giãn)",
}

DEFAULT_OUTRO_BY_PRESET: Dict[str, str] = {
    "rainy-night": "Theo dõi để nghe nhạc chill mỗi tối 22h.",
    "warm-sunset": "Lưu lại cho những buổi chiều cần chút bình yên.",
    "minimal-film": "Cảm ơn bạn đã nán lại nghe hết đoạn nhạc này.",
}

DEFAULT_BRAND_SETTINGS: Dict[str, Any] = {
    "channel_handle": os.environ.get("CHANNEL_HANDLE", "@tansodem.fm").strip() or "@tansodem.fm",
    "show_watermark": True,
    "watermark_position": "bottom-safe",  # "bottom-safe" | "top-left"
    "watermark_opacity": 0.38,            # 0.15 - 0.65
    "show_outro": True,
    "outro_duration": 2.2,                # 1.5 - 3.5 giây
    "outro_text": "Ghé lại Tần Số Đêm mỗi tối 22h nhé.",
    "auto_send_telegram": os.environ.get("TELEGRAM_AUTO_SEND", "true").strip().lower() not in ("0", "false", "no", "off"),
}

SERIES_CONFIG: Dict[str, Dict[str, Any]] = {
    "none": {
        "id": "none",
        "name": "Không thuộc Series",
        "caption_prefix": "",
        "video_badge": "",
        "suggested_preset": None,
        "max_duration": 59.0,
        "cut_duration": 45.0,
        "hashtag": "",
        "comment_groups": ["check_in", "memory", "save_share", "song_request"],
        "supports_requester": False,
    },
    "dem-khuya": {
        "id": "dem-khuya",
        "name": "Đêm #XX",
        "caption_prefix": "Đêm #{ep:02d} – ",
        "video_badge": "ĐÊM #{ep:02d}",
        "suggested_preset": "rainy-night",
        "max_duration": 59.0,
        "cut_duration": 45.0,
        "hashtag": "#nhatky23h",
        "comment_groups": ["check_in", "memory"],
        "supports_requester": False,
    },
    "nhac-cu": {
        "id": "nhac-cu",
        "name": "Nhạc Cũ Ký Ức",
        "caption_prefix": "Ký ức #{ep:02d} – ",
        "video_badge": "KÝ ỨC #{ep:02d}",
        "suggested_preset": "minimal-film",
        "max_duration": 59.0,
        "cut_duration": 45.0,
        "hashtag": "#nhaccukyuc",
        "comment_groups": ["memory", "save_share"],
        "supports_requester": False,
    },
    "30s-cham-tim": {
        "id": "30s-cham-tim",
        "name": "30 Giây Chạm Tim",
        "caption_prefix": "30s Chạm Tim #{ep:02d} – ",
        "video_badge": "30S CHẠM TIM #{ep:02d}",
        "suggested_preset": None,
        "max_duration": 30.0,
        "cut_duration": 30.0,
        "hashtag": "#30giaychamtim",
        "comment_groups": ["save_share", "check_in"],
        "supports_requester": False,
    },
    "chieu-thu-6": {
        "id": "chieu-thu-6",
        "name": "Chiều Thứ 6 Không Vội",
        "caption_prefix": "Chiều Thứ 6 #{ep:02d} – ",
        "video_badge": "CHIỀU THỨ 6 #{ep:02d}",
        "suggested_preset": "warm-sunset",
        "max_duration": 59.0,
        "cut_duration": 45.0,
        "hashtag": "#chieuthu6",
        "comment_groups": ["check_in", "save_share"],
        "supports_requester": False,
    },
    "theo-yeu-cau": {
        "id": "theo-yeu-cau",
        "name": "Trạm Nhạc Theo Yêu Cầu",
        "caption_prefix": "Yêu cầu #{ep:02d} – ",
        "video_badge": "YÊU CẦU #{ep:02d}",
        "suggested_preset": None,
        "max_duration": 59.0,
        "cut_duration": 45.0,
        "hashtag": "#nhactheoyeucau",
        "comment_groups": ["song_request"],
        "supports_requester": True,
    },
}

# Nguyên văn 20 mẫu bình luận ghim chuẩn tương tác chia 4 nhóm
PINNED_COMMENTS_BY_GROUP: Dict[str, List[str]] = {
    "check_in": [
        "Bạn đang nghe đoạn nhạc này lúc mấy giờ và tâm trạng hôm nay thế nào? 🌧️",
        "Thang điểm từ 1 đến 10, hôm nay của bạn ổn ở mức nào?",
        "Giờ này thành phố chỗ bạn đang mưa hay đang lặng gió?",
        "Có ai đang đeo tai nghe, tắt đèn và nghe bài này một mình giống mình không? 🎧",
        "Một từ duy nhất diễn tả cảm xúc của bạn ngay lúc này?",
    ],
    "song_request": [
        "Bạn muốn tối mai 22h kênh lên bài nào tiếp theo? Nhắn tên bài ở đây mình làm nhé 🎵",
        "Bài hát nào bạn từng nghe đi nghe lại suốt một mùa mà chưa từng chán?",
        "Nếu được chọn 1 bài hát để làm nhạc nền cho tuần này của bạn, đó là bài gì?",
        "Có bài nhạc cũ nào bạn muốn nghe lại bản lyric chill không, gợi ý giúp mình với 🎞️",
        "Đêm mai bạn muốn nghe nhạc buồn sâu hay nhạc nhẹ nhàng chữa lành?",
    ],
    "memory": [
        "Câu hát này làm bạn nhớ đến một người, hay một phiên bản cũ của chính mình?",
        "Nghe đến câu nào trong đoạn này làm bạn khựng lại lâu nhất?",
        "Có câu chuyện nào gắn với bài hát này mà bạn chưa từng kể với ai không?",
        "Nếu được gửi đoạn nhạc này cho một người không còn nói chuyện nữa, bạn có dám gửi không?",
        "Lần đầu tiên bạn nghe bài này là vào năm nào và khi ấy bạn đang ở đâu?",
    ],
    "save_share": [
        "Lưu lại để dành tối nào khó ngủ mở lên nghe cho dịu lòng nhé 🌙",
        "Đừng nghe bài này một mình nếu lòng đang yếu, gửi cho đứa bạn hay thức khuya nghe cùng đi.",
        "Đoạn điệp khúc này hợp nhất để nghe lúc ngồi cạnh cửa sổ xe buýt hoặc sau cơn mưa.",
        "Lưu bài này vào mục Yêu thích, biết đâu vài tháng sau nghe lại bạn đã thấy mình nhẹ nhõm hơn nhiều ✨",
        "Nếu vô tình lướt trúng bài này vào một ngày mệt mỏi, coi như đây là một cái ôm nhỏ nhé 🤍",
    ],
}

ALL_PINNED_COMMENTS: List[str] = [
    c
    for grp in ("check_in", "song_request", "memory", "save_share")
    for c in PINNED_COMMENTS_BY_GROUP[grp]
]


def get_series_info(series_id: str) -> Dict[str, Any]:
    return SERIES_CONFIG.get(series_id or "none", SERIES_CONFIG["none"])


def format_series_badge(series_id: str, episode: int) -> str:
    info = get_series_info(series_id)
    tpl = info.get("video_badge", "")
    if not tpl or episode <= 0:
        return ""
    return tpl.format(ep=episode)


def format_series_caption_prefix(series_id: str, episode: int) -> str:
    info = get_series_info(series_id)
    tpl = info.get("caption_prefix", "")
    if not tpl or episode <= 0:
        return ""
    return tpl.format(ep=episode)


def resolve_outro_text(outro_text: str, preset: str) -> str:
    cleaned = (outro_text or "").strip()
    if cleaned:
        return cleaned
    return DEFAULT_OUTRO_BY_PRESET.get(preset, DEFAULT_OUTRO_BY_PRESET["rainy-night"])


def has_brand_logo() -> bool:
    return BRAND_LOGO_PATH.exists() and BRAND_LOGO_PATH.stat().st_size > 100
