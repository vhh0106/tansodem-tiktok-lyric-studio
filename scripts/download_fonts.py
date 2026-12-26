#!/usr/bin/env python3
"""
Tự động tải các font Google Fonts hỗ trợ đầy đủ dấu tiếng Việt:
- Cormorant Garamond
- Playfair Display
- Be Vietnam Pro

Lưu vào `assets/fonts/` và đồng bộ sang `remotion/public/fonts/` để Remotion render offline
mà không bao giờ bị lỗi font hay mất dấu tiếng Việt.
"""

from __future__ import annotations

import os
import re
import shutil
import struct
import sys
import urllib.request
from pathlib import Path
from typing import Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSETS_FONTS_DIR = PROJECT_ROOT / "assets" / "fonts"
REMOTION_FONTS_DIR = PROJECT_ROOT / "remotion" / "public" / "fonts"

# Danh sách font & trọng số cần tải (tên file chuẩn để CSS @font-face tham chiếu cố định)
FONT_SPECS: List[Tuple[str, str, int, str, str]] = [
    # (family_query, family_name, weight, style, output_filename)
    ("Cormorant+Garamond:ital,wght@0,400", "Cormorant Garamond", 400, "normal", "CormorantGaramond-Regular.ttf"),
    ("Cormorant+Garamond:ital,wght@0,600", "Cormorant Garamond", 600, "normal", "CormorantGaramond-SemiBold.ttf"),
    ("Cormorant+Garamond:ital,wght@1,400", "Cormorant Garamond", 400, "italic", "CormorantGaramond-Italic.ttf"),
    ("Playfair+Display:ital,wght@0,400", "Playfair Display", 400, "normal", "PlayfairDisplay-Regular.ttf"),
    ("Playfair+Display:ital,wght@0,600", "Playfair Display", 600, "normal", "PlayfairDisplay-SemiBold.ttf"),
    ("Playfair+Display:ital,wght@1,400", "Playfair Display", 400, "italic", "PlayfairDisplay-Italic.ttf"),
    ("Be+Vietnam+Pro:wght@300", "Be Vietnam Pro", 300, "normal", "BeVietnamPro-Light.ttf"),
    ("Be+Vietnam+Pro:wght@400", "Be Vietnam Pro", 400, "normal", "BeVietnamPro-Regular.ttf"),
    ("Be+Vietnam+Pro:wght@500", "Be Vietnam Pro", 500, "normal", "BeVietnamPro-Medium.ttf"),
    ("Be+Vietnam+Pro:wght@600", "Be Vietnam Pro", 600, "normal", "BeVietnamPro-SemiBold.ttf"),
    ("JetBrains+Mono:ital,wght@0,400", "JetBrains Mono", 400, "normal", "JetBrainsMono-Regular.ttf"),
    ("JetBrains+Mono:ital,wght@0,500", "JetBrains Mono", 500, "normal", "JetBrainsMono-Medium.ttf"),
    ("JetBrains+Mono:ital,wght@0,600", "JetBrains Mono", 600, "normal", "JetBrainsMono-SemiBold.ttf"),
    ("JetBrains+Mono:ital,wght@1,400", "JetBrains Mono", 400, "italic", "JetBrainsMono-Italic.ttf"),
]

# Các ký tự tiếng Việt tiêu biểu để kiểm tra font thực sự hỗ trợ Unicode tiếng Việt
VIETNAMESE_TEST_CHARS = "ăâđêôơưĂÂĐÊÔƠƯắằẳẵặếềểễệốồổỗộớờởỡợứừửữựỳỷỹỵ"


def _ttf_supports_codepoints(ttf_path: Path, test_chars: str) -> bool:
    """Kiểm tra bảng cmap Format 4/12 trong file TTF để chắc chắn có đầy đủ dấu tiếng Việt."""
    try:
        data = ttf_path.read_bytes()
        if len(data) < 12:
            return False
        num_tables = struct.unpack(">H", data[4:6])[0]
        cmap_offset = None
        for i in range(num_tables):
            entry_off = 12 + i * 16
            tag = data[entry_off : entry_off + 4]
            if tag == b"cmap":
                cmap_offset = struct.unpack(">I", data[entry_off + 8 : entry_off + 12])[0]
                break
        if cmap_offset is None:
            return False

        num_subtables = struct.unpack(">H", data[cmap_offset + 2 : cmap_offset + 4])[0]
        supported: set[int] = set()

        for i in range(num_subtables):
            sub_off = cmap_offset + 4 + i * 8
            platform_id, encoding_id, rel_off = struct.unpack(">HHI", data[sub_off : sub_off + 8])
            if platform_id not in (0, 3):
                continue
            table_off = cmap_offset + rel_off
            fmt = struct.unpack(">H", data[table_off : table_off + 2])[0]
            if fmt == 4:
                seg_count = struct.unpack(">H", data[table_off + 6 : table_off + 8])[0] // 2
                end_codes_off = table_off + 14
                start_codes_off = end_codes_off + seg_count * 2 + 2
                for s in range(seg_count):
                    end_c = struct.unpack(">H", data[end_codes_off + s * 2 : end_codes_off + s * 2 + 2])[0]
                    start_c = struct.unpack(">H", data[start_codes_off + s * 2 : start_codes_off + s * 2 + 2])[0]
                    if start_c == 0xFFFF and end_c == 0xFFFF:
                        continue
                    for ch in test_chars:
                        cp = ord(ch)
                        if start_c <= cp <= end_c:
                            supported.add(cp)
            elif fmt == 12:
                num_groups = struct.unpack(">I", data[table_off + 12 : table_off + 16])[0]
                grp_off = table_off + 16
                for g in range(num_groups):
                    start_c, end_c, _ = struct.unpack(">III", data[grp_off + g * 12 : grp_off + g * 12 + 12])
                    for ch in test_chars:
                        cp = ord(ch)
                        if start_c <= cp <= end_c:
                            supported.add(cp)

        required = {ord(c) for c in test_chars}
        return required.issubset(supported)
    except Exception:
        return False


def _fetch_ttf_url_from_google_css(family_query: str) -> str:
    url = f"https://fonts.googleapis.com/css2?family={family_query}&display=swap"
    # User-Agent tối giản để Google Fonts trả về file TTF đầy đủ (bao gồm tiếng Việt)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        css = resp.read().decode("utf-8", errors="replace")

    matches = re.findall(r"url\((https://fonts\.gstatic\.com/[^)]+\.ttf)\)", css)
    if not matches:
        raise RuntimeError(f"Không tìm thấy URL .ttf trong CSS cho {family_query}:\n{css[:300]}")
    return matches[0]


def ensure_fonts(force: bool = False) -> Dict[str, Path]:
    """Tải các font còn thiếu vào assets/fonts/ và copy sang remotion/public/fonts/."""
    ASSETS_FONTS_DIR.mkdir(parents=True, exist_ok=True)
    REMOTION_FONTS_DIR.mkdir(parents=True, exist_ok=True)

    downloaded: Dict[str, Path] = {}

    for family_query, family_name, weight, style, filename in FONT_SPECS:
        dest = ASSETS_FONTS_DIR / filename
        need_download = force or not dest.exists() or dest.stat().st_size < 10_000

        if not need_download and not _ttf_supports_codepoints(dest, VIETNAMESE_TEST_CHARS):
            print(f"[fonts] {filename} thiếu ký tự tiếng Việt, đang tải lại...")
            need_download = True

        if need_download:
            print(f"[fonts] Đang tải {family_name} ({weight} {style}) -> {filename}...")
            ttf_url = _fetch_ttf_url_from_google_css(family_query)
            req = urllib.request.Request(ttf_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
            dest.write_bytes(data)

            if not _ttf_supports_codepoints(dest, VIETNAMESE_TEST_CHARS):
                raise RuntimeError(
                    f"Font {filename} tải về từ {ttf_url} không chứa đầy đủ dấu tiếng Việt!"
                )
            print(f"[fonts] OK: {filename} ({len(data) // 1024} KB, đã xác minh đầy đủ dấu tiếng Việt)")

        # Đồng bộ sang remotion/public/fonts/
        remotion_dest = REMOTION_FONTS_DIR / filename
        if not remotion_dest.exists() or remotion_dest.stat().st_size != dest.stat().st_size:
            shutil.copy2(dest, remotion_dest)

        downloaded[filename] = dest

    return downloaded


if __name__ == "__main__":
    force_flag = "--force" in sys.argv
    ensure_fonts(force=force_flag)
    print(f"[fonts] Hoàn tất! Tất cả font đã sẵn sàng tại {ASSETS_FONTS_DIR}")
