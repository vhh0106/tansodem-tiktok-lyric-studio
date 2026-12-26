#!/usr/bin/env python3
"""
scripts/generate_caption.py
---------------------------
Tự động tạo Caption tâm trạng, Bộ 5-7 Hashtag SEO (kèm hashtag Series không vượt quá 7),
và chọn 1 trong 20 mẫu bình luận ghim chuẩn tương tác (xoay vòng chống trùng qua
`used_pinned_comments` trong `.state.json`, ưu tiên đúng nhóm của Series).
Hỗ trợ hàm `reroll_pinned_comment()` để đổi câu bình luận ghim và cập nhật thẳng vào file `_tiktok_caption.txt`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv

SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from brand_config import (  # noqa: E402
    ALL_PINNED_COMMENTS,
    PINNED_COMMENTS_BY_GROUP,
    format_series_caption_prefix,
    get_series_info,
)
from state_manager import load_state, save_state  # noqa: E402

load_dotenv(PROJECT_ROOT / ".env", encoding="utf-8")

OUTPUT_DIR = PROJECT_ROOT / "output"

OPENER_POOL: List[str] = [
    "Đêm muộn rồi, thả nhẹ một giai điệu cho lòng bớt chênh vênh.",
    "Có những nỗi nhớ không gọi thành tên, chỉ dám gửi vào câu hát này.",
    "Nghe lại đoạn này mà thấy tim mình chậm đi một nhịp.",
    "Đôi khi bình yên chỉ là ngồi nghe một bài nhạc cũ giữa đêm khuya.",
    "Mưa ngoài hiên rơi chậm, còn lòng người thì cứ mãi nghĩ về một bóng hình.",
    "Dành cho ai đêm nay vẫn chưa thể ngủ vì còn vương vấn một cái tên.",
    "Một chút nhạc chill cho những tâm hồn đang mệt nhoài sau ngày dài.",
    "Không phải bài hát này buồn, chỉ là nó chạm đúng vào chuyện của chúng ta.",
    "Gửi lại đây một đoạn nhạc dịu dàng cho những ngày lòng đầy gió.",
    "Có những câu hát, phải đi qua vài lần thương tổn mới nghe thấy thấm.",
    "Tắt bớt đèn, đeo tai nghe vào và để giai điệu này ôm lấy bạn nhé.",
    "Chiều buông chậm quá, tự nhiên lại thấy nhớ một người từng rất thương.",
    "Đêm nay thành phố yên ắng lạ thường, chỉ còn tiếng nhạc khe khẽ bên tai.",
    "Nếu mệt quá rồi thì cứ dừng lại một chút, nghe hết đoạn nhạc này đã.",
    "Có một kiểu trưởng thành mang tên: nghe nhạc buồn nhưng chẳng còn khóc nữa.",
    "Giai điệu này sinh ra để dành cho những buổi tối ngồi một mình bên cửa sổ.",
    "Hóa ra thứ giữ mình ở lại với một kỷ niệm lâu nhất lại chính là âm nhạc.",
    "Một đoạn lyric nhỏ cho những điều chưa kịp nói thành lời.",
    "Cứ mỗi lần giai điệu này vang lên là cả bầu trời ký ức lại ùa về.",
    "Trời hôm nay đẹp lắm, nhưng lòng người thì hơi chông chênh một chút.",
    "Nghe một bài nhạc nhẹ để nhắc bản thân rằng mọi chuyện rồi cũng sẽ ổn thôi.",
    "Những lúc không biết tâm sự cùng ai, đành tìm về góc nhạc quen thuộc này.",
    "Có ai giống mình, thích nhất cảm giác nghe nhạc chill lúc nửa đêm không?",
    "Vài dòng nhạc dịu êm để xoa dịu những vết xước chẳng ai nhìn thấy.",
    "Thời gian trôi nhanh thật, chỉ có cảm xúc khi nghe bài này là vẫn nguyên vẹn.",
    "Đừng vội lướt qua, biết đâu đoạn nhạc này đang nói hộ lòng bạn tối nay.",
    "Hoàng hôn nào rồi cũng tắt, chỉ mong lòng người đừng lạnh đi theo năm tháng.",
    "Một ly trà ấm, một khung cửa sổ và vài câu hát thật khẽ.",
    "Nhạc thì vẫn nhẹ nhàng như thế, chỉ có người nghe là mang nhiều tâm sự hơn xưa.",
    "Gửi một chút bình yên đến bất kỳ ai tình cờ nghe được đoạn nhạc này.",
    "Có những cuộc gặp gỡ ngắn ngủi nhưng dư âm lại kéo dài cả một mùa nhớ.",
    "Nghe thật kỹ câu hát này nhé, nhẹ thôi mà thấm tận sâu trong tim.",
]

PRESET_NICHE_HASHTAGS: Dict[str, List[str]] = {
    "rainy-night": ["#nhacchill", "#nhacbuon", "#tamtrang", "#demkhuya"],
    "warm-sunset": ["#nhacchill", "#hoanghon", "#tamtrang", "#chillvibes"],
    "minimal-film": ["#nhacchill", "#binhyen", "#lofichill", "#tamtrang"],
}

FORMAT_HASHTAG_POOL: List[str] = [
    "#lyricvideo",
    "#lyricsviet",
    "#chillmusic",
    "#suy",
    "#nhacviet",
    "#tansodem",
]


def strip_vietnamese_accents(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", text)
    ascii_str = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"[^a-zA-Z0-9]+", "", ascii_str).lower()


def pick_pinned_comment(
    series_id: str = "none",
    exclude_comment: str = "",
    pinned_comment_override: Optional[int] = None,
) -> str:
    """
    Chọn 1 bình luận ghim từ kho 20 mẫu:
    - Nếu có `pinned_comment_override` (1..20): chọn chính xác mẫu đó và ghi vào `used_pinned_comments`.
    - Ngược lại: ưu tiên nhóm của Series hiện tại, xoay vòng chống trùng qua `.state.json`.
    """
    state = load_state()
    used: List[str] = list(state.get("used_pinned_comments", []))

    if pinned_comment_override is not None:
        idx = int(pinned_comment_override) - 1
        if 0 <= idx < len(ALL_PINNED_COMMENTS):
            chosen = ALL_PINNED_COMMENTS[idx]
            if chosen not in used:
                used.append(chosen)
            if len(set(used)) >= len(ALL_PINNED_COMMENTS):
                used = [chosen]
            state["used_pinned_comments"] = used
            save_state(state)
            return chosen

    info = get_series_info(series_id)
    preferred_groups: List[str] = info.get("comment_groups", ["check_in", "memory", "save_share", "song_request"])

    preferred_pool: List[str] = []
    for grp in preferred_groups:
        preferred_pool.extend(PINNED_COMMENTS_BY_GROUP.get(grp, []))
    if not preferred_pool:
        preferred_pool = list(ALL_PINNED_COMMENTS)

    used_set = set(used)

    available = [c for c in preferred_pool if c not in used_set and c != exclude_comment]
    if not available:
        pref_set = set(preferred_pool)
        used = [c for c in used if c not in pref_set]
        available = [c for c in preferred_pool if c != exclude_comment] or preferred_pool

    chosen = available[0]
    used.append(chosen)
    if len(set(used)) >= len(ALL_PINNED_COMMENTS):
        used = [chosen]

    state["used_pinned_comments"] = used
    save_state(state)
    return chosen


def _extract_highlight_quote(lyrics: List[Dict[str, Any]]) -> str:
    texts = [str(item.get("text", "")).strip() for item in lyrics if str(item.get("text", "")).strip()]
    if not texts:
        return ""

    mood_words = (
        "mưa", "đêm", "nhớ", "thương", "buồn", "cô đơn", "hoàng hôn",
        "chiều", "nắng", "bình yên", "tim", "lòng", "xa", "mơ", "trăng", "gió",
    )
    best_idx = 0
    best_score = -1.0
    for i, line in enumerate(texts):
        wc = len(line.split())
        score = 3.0 if 5 <= wc <= 10 else 0.5
        low = line.lower()
        score += sum(1.5 for kw in mood_words if kw in low)
        if len(texts) >= 4 and 1 <= i <= len(texts) - 2:
            score += 0.8
        if score > best_score:
            best_score = score
            best_idx = i

    if best_idx + 1 < len(texts) and len(texts[best_idx].split()) + len(texts[best_idx + 1].split()) <= 16:
        return f"\"{texts[best_idx]}\n{texts[best_idx + 1]}\""
    return f"\"{texts[best_idx]}\""


def extract_cover_quote(lyrics: List[Dict[str, Any]], max_chars: int = 45) -> str:
    """Trích 1 câu hát ngắn <= 45 ký tự cho ảnh bìa lưới 3 cột nếu người dùng để trống."""
    texts = [str(item.get("text", "")).strip() for item in lyrics if str(item.get("text", "")).strip()]
    if not texts:
        return ""
    short_lines = [t for t in texts if 8 <= len(t) <= max_chars]
    if short_lines:
        return short_lines[len(short_lines) // 2]
    shortest = min(texts, key=len)
    if len(shortest) <= max_chars:
        return shortest
    words = shortest.split()
    acc = ""
    for w in words:
        cand = f"{acc} {w}".strip()
        if len(cand) > max_chars - 1:
            break
        acc = cand
    return f"{acc}…" if acc else shortest[: max_chars - 1] + "…"


def build_hashtags_seo(
    song_title: str,
    artist: str,
    series_id: str = "none",
) -> List[str]:
    """
    Công thức 5-6 hashtag SEO chuẩn kênh Tần Số Đêm (tối đa 7 hashtag):
    [#tenbaihat_khongdau] [#tencasi_khongdau] [#hashtag_series (nếu có)] #nhacchill #tansodem #lyrics
    """
    tags: List[str] = []

    def _add(tag: str) -> None:
        t = tag.strip()
        if not t or not t.startswith("#"):
            return
        if t.lower() not in {x.lower() for x in tags} and len(tags) < 7:
            tags.append(t)

    if song_title:
        clean_title = re.sub(r"\([^)]*\)", "", song_title).strip() or song_title
        slug = strip_vietnamese_accents(clean_title)
        if len(slug) >= 2:
            _add(f"#{slug}")

    if artist:
        primary_artist = artist.split(",")[0].strip() or artist
        slug = strip_vietnamese_accents(primary_artist)
        if len(slug) >= 2:
            _add(f"#{slug}")

    s_tag = get_series_info(series_id).get("hashtag", "")
    if s_tag:
        _add(s_tag)

    for core in ("#nhacchill", "#tansodem", "#lyrics"):
        _add(core)

    return tags[:7]


def strip_series_caption_prefix(text: str) -> str:
    """Loại bỏ tiền tố Series kiểu 'Đêm #01 – ' ở đầu câu để hiển thị gọn trên video."""
    cleaned = (text or "").strip()
    cleaned = re.sub(
        r"^(?:Đêm|Ký\s*ức|Chiều\s*Thứ\s*6|30s\s*Chạm\s*Tim|Yêu\s*cầu)\s*#\d+\s*[–\-:|]\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()
    return cleaned


def generate_on_video_caption(
    song_title: str = "",
    artist: str = "",
    preset: str = "rainy-night",
    lyrics: Optional[List[Dict[str, Any]]] = None,
    custom_caption_opener: str = "",
    force_new: bool = False,
) -> str:
    """
    Tự động tạo 1 dòng caption/status ngắn sâu lắng liên quan trực tiếp đến bài hát
    để hiển thị ngay trên khung hình video TikTok:
    1. Nếu bài thuộc lịch 30 ngày có `custom_caption_opener` (và không ép tạo mới) -> dùng ngay (đã bỏ tiền tố Series).
    2. Nếu có `GEMINI_API_KEY` -> gọi `gemini-2.5-flash` viết 1 câu status ngắn 10-18 từ khớp lời & tên bài.
    3. Offline fallback -> chọn câu hợp tâm trạng từ `OPENER_POOL` (xoay vòng chống trùng).
    """
    if custom_caption_opener and not force_new:
        stripped = strip_series_caption_prefix(custom_caption_opener)
        if stripped:
            return stripped

    lyrics_lines = [str(ln.get("text", "")).strip() for ln in (lyrics or []) if str(ln.get("text", "")).strip()]
    lyrics_snippet = "\n".join(lyrics_lines[:10])

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key:
        try:
            from google import genai

            client = genai.Client(api_key=api_key)
            prompt = (
                "Bạn là biên tập viên kênh nhạc chill tâm trạng Tần Số Đêm (@tansodem.fm).\n"
                f"Bài hát: {song_title or '(không rõ)'} — {artist or ''}\n"
                f"Không khí: {preset}\n"
                f"Lời bài hát:\n{lyrics_snippet[:900]}\n\n"
                "Hãy viết ĐÚNG 1 câu caption tâm trạng ngắn gọn (10 đến 18 từ) để hiển thị trực tiếp lên video TikTok "
                "sao cho liên quan sát đến nội dung/cảm xúc của bài hát này.\n"
                "Yêu cầu: tiếng Việt tự nhiên sâu lắng, KHÔNG dùng hashtag, KHÔNG dùng emoji, KHÔNG bọc ngoặc kép, "
                "KHÔNG ghi tên bài hát hay số tập. Chỉ trả về đúng 1 câu văn duy nhất."
            )
            resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
            text = (resp.text or "").strip().splitlines()[0].strip(" \"'“”‘’•-")
            if 12 <= len(text) <= 130:
                return text
        except Exception as exc:
            print(f"[video_caption] Gemini fallback sang offline: {exc}")

    # Offline fallback: ưu tiên lọc từ khóa hợp tâm trạng bài hát trong OPENER_POOL
    combined = f"{song_title} {lyrics_snippet}".lower()
    mood_hints = {
        "rainy-night": ["đêm", "mưa", "khuya", "nhớ", "ngủ", "cửa sổ"],
        "warm-sunset": ["chiều", "hoàng hôn", "nắng", "thương", "nhớ", "gió"],
        "minimal-film": ["bình yên", "ký ức", "nhạc cũ", "trà", "thời gian", "giai điệu"],
    }
    hints = mood_hints.get(preset, mood_hints["rainy-night"])
    matched_pool = [c for c in OPENER_POOL if any(h in c.lower() for h in hints) or any(w in combined for w in ("mưa", "đêm") if w in c.lower())]
    pool = matched_pool or OPENER_POOL

    state = load_state()
    idx = int(state.get("video_caption_idx", 0))
    chosen = pool[idx % len(pool)]
    state["video_caption_idx"] = (idx + 1) % max(1, len(OPENER_POOL))
    save_state(state)
    return chosen


def _generate_with_gemini(
    song_title: str,
    artist: str,
    preset: str,
    lyrics_text: str,
    series_prefix: str,
    requester: str,
) -> Optional[Tuple[str, str]]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        prompt = (
            "Bạn là biên tập viên kênh nhạc chill đêm khuya Tần Số Đêm (@tansodem.fm).\n"
            f"Tên bài hát: {song_title or '(không rõ)'}\n"
            f"Ca sĩ: {artist or '(không rõ)'}\n"
            f"Preset: {preset}\n"
            f"Lời bài hát:\n{lyrics_text[:1500]}\n\n"
            "Trả về DUY NHẤT JSON hợp lệ (không markdown) gồm 2 khóa:\n"
            '{"caption1_body": "1 câu tối giản dưới 14 từ, sâu lắng", '
            '"caption2": "Trích 1-2 câu hát hay nhất kèm 1 câu chiêm nghiệm nhẹ nhàng"}'
        )
        response = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", (response.text or "").strip(), flags=re.MULTILINE).strip()
        parsed = json.loads(raw)
        c1_body = str(parsed.get("caption1_body", "")).strip()
        c2 = str(parsed.get("caption2", "")).strip()
        if c1_body and c2:
            req_part = f" ({requester.strip()})" if requester.strip() else ""
            meta = f" 🎧 {song_title} — {artist}" if (song_title and artist) else (f" 🎧 {song_title}" if song_title else "")
            c1 = f"{series_prefix}{c1_body}{req_part}{meta}".strip()
            return c1, c2
    except Exception as exc:
        print(f"[caption] Gemini fallback sang chế độ offline: {exc}")
    return None


def generate_caption_data(
    song_title: str,
    artist: str,
    preset: str,
    lyrics: List[Dict[str, Any]],
    series_id: str = "none",
    episode: int = 0,
    requester: str = "",
    custom_caption_opener: str = "",
    pinned_comment_override: Optional[int] = None,
) -> Dict[str, Any]:
    state = load_state()
    opener_idx = int(state.get("caption_opener_idx", 0))
    fmt_idx = int(state.get("caption_format_tag_idx", 0))

    series_prefix = format_series_caption_prefix(series_id, episode)
    hashtags = build_hashtags_seo(song_title, artist, series_id)
    pin_comment = pick_pinned_comment(
        series_id=series_id,
        pinned_comment_override=pinned_comment_override,
    )

    lyrics_text = "\n".join(str(x.get("text", "")).strip() for x in lyrics if str(x.get("text", "")).strip())
    ai_pair = _generate_with_gemini(song_title, artist, preset, lyrics_text, series_prefix, requester)

    if ai_pair is not None:
        caption1, caption2 = ai_pair
        source = "gemini"
    else:
        source = "offline"
        short_openers = [
            "Nghe khẽ thôi kẻo lòng lại nhớ.",
            "Một góc bình yên cho đêm muộn.",
            "Giai điệu nhỏ dành cho tâm hồn mệt nhoài.",
            "Tắt đèn và nghe hết đoạn này nhé.",
            "Đôi khi chỉ cần một bài nhạc đủ dịu.",
            "Chậm lại một nhịp giữa ngày vội vã.",
        ]
        short_line = short_openers[opener_idx % len(short_openers)]
        req_part = f" {requester.strip()}." if requester.strip() else ""
        meta_suffix = (
            f" 🎧 {song_title} — {artist}"
            if (song_title and artist)
            else (f" 🎧 {song_title}" if song_title else "")
        )
        caption1 = f"{series_prefix}{short_line}{req_part}{meta_suffix}".strip()

        opener = OPENER_POOL[opener_idx % len(OPENER_POOL)]
        quote = _extract_highlight_quote(lyrics)
        caption2 = f"{quote}\n\n{opener}" if quote else opener

        state = load_state()
        state["caption_opener_idx"] = (opener_idx + 1) % len(OPENER_POOL)
        state["caption_format_tag_idx"] = (fmt_idx + 1) % len(FORMAT_HASHTAG_POOL)
        save_state(state)

    # Nếu có custom_caption_opener từ Lịch 15 ngày: đặt nguyên văn làm Caption 1
    # (KHÔNG ghép trùng tiền tố Series nếu câu đã bắt đầu bằng tiền tố Series đó)
    custom_c1 = (custom_caption_opener or "").strip()
    if custom_c1:
        if series_prefix and not custom_c1.lower().startswith(series_prefix.strip().lower()):
            # Chỉ thêm tiền tố nếu câu mở đầu chưa chứa dạng "#01 –" hoặc tiền tố Series
            if not re.match(r"^(Đêm|Ký ức|30s Chạm Tim|Chiều Thứ 6|Yêu cầu)\s+#\d+", custom_c1, flags=re.IGNORECASE):
                custom_c1 = f"{series_prefix}{custom_c1}"
        caption1 = custom_c1

    if source == "gemini":
        state = load_state()
        state["caption_format_tag_idx"] = (fmt_idx + 1) % len(FORMAT_HASHTAG_POOL)
        save_state(state)

    return {
        "source": source,
        "series_id": series_id,
        "episode": episode,
        "caption1": caption1,
        "caption2": caption2,
        "hashtags": hashtags,
        "pin_comment": pin_comment,
    }


def format_caption_txt(data: Dict[str, Any]) -> str:
    hashtags_str = " ".join(data.get("hashtags", []))
    lines = [
        "=== GỢI Ý CAPTION 1 (TỐI GIẢN) ===",
        data.get("caption1", ""),
        "",
        "=== GỢI Ý CAPTION 2 (TRÍCH LỜI & TÂM TRẠNG) ===",
        data.get("caption2", ""),
        "",
        "=== BỘ HASHTAG SEO ===",
        hashtags_str,
        "",
        "=== BÌNH LUẬN GHIM KÉO TƯƠNG TÁC ===",
        data.get("pin_comment", ""),
        "",
    ]
    return "\n".join(lines)


def write_caption_file(
    output_stem: str,
    song_title: str,
    artist: str,
    preset: str,
    lyrics: List[Dict[str, Any]],
    series_id: str = "none",
    episode: int = 0,
    requester: str = "",
    custom_caption_opener: str = "",
    pinned_comment_override: Optional[int] = None,
    output_dir: Path = OUTPUT_DIR,
) -> Tuple[Path, Dict[str, Any]]:
    output_dir.mkdir(parents=True, exist_ok=True)
    data = generate_caption_data(
        song_title=song_title,
        artist=artist,
        preset=preset,
        lyrics=lyrics,
        series_id=series_id,
        episode=episode,
        requester=requester,
        custom_caption_opener=custom_caption_opener,
        pinned_comment_override=pinned_comment_override,
    )
    content = format_caption_txt(data)
    out_file = output_dir / f"{output_stem}_tiktok_caption.txt"
    out_file.write_text(content, encoding="utf-8")
    data["file_path"] = str(out_file)
    data["full_text"] = content
    print(f"[caption] Đã xuất caption ({data['source']}) -> {out_file.name}")
    return out_file, data


def reroll_pinned_comment(
    caption_file: Optional[Path],
    series_id: str = "none",
    current_comment: str = "",
    caption_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Đổi câu bình luận ghim mới (ưu tiên nhóm của Series, chống trùng) và cập nhật thẳng
    vào file `_tiktok_caption.txt` chuẩn UTF-8 (KHÔNG tăng series_counters).
    """
    new_comment = pick_pinned_comment(series_id=series_id, exclude_comment=current_comment)

    if caption_data is not None:
        updated = dict(caption_data)
        updated["pin_comment"] = new_comment
        new_text = format_caption_txt(updated)
        updated["full_text"] = new_text
        if caption_file is not None:
            caption_file.parent.mkdir(parents=True, exist_ok=True)
            caption_file.write_text(new_text, encoding="utf-8")
            updated["file_path"] = str(caption_file)
        return updated

    if caption_file is not None and caption_file.exists():
        raw = caption_file.read_text(encoding="utf-8")
        marker = "=== BÌNH LUẬN GHIM KÉO TƯƠNG TÁC ==="
        if marker in raw:
            before = raw.split(marker, 1)[0]
            new_text = f"{before}{marker}\n{new_comment}\n"
        else:
            new_text = f"{raw.rstrip()}\n\n{marker}\n{new_comment}\n"
        caption_file.write_text(new_text, encoding="utf-8")
        return {
            "pin_comment": new_comment,
            "full_text": new_text,
            "file_path": str(caption_file),
        }

    return {"pin_comment": new_comment}


def main() -> int:
    parser = argparse.ArgumentParser(description="Tạo caption tâm trạng, hashtag SEO & bình luận ghim")
    parser.add_argument(
        "--job",
        type=Path,
        default=PROJECT_ROOT / "remotion" / "src" / "data" / "current_job.json",
    )
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args()

    job = json.loads(args.job.read_text(encoding="utf-8"))
    write_caption_file(
        output_stem=job.get("outputStem", "video"),
        song_title=job.get("songTitle", ""),
        artist=job.get("artist", ""),
        preset=job.get("preset", "rainy-night"),
        lyrics=job.get("lyrics", []),
        series_id=job.get("series_id", "none"),
        episode=int(job.get("episode", 0) or 0),
        requester=job.get("requester", ""),
        output_dir=args.output_dir,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
