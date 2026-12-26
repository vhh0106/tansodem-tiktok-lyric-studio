#!/usr/bin/env python3
"""
scripts/prepare.py
------------------
Studio Pro chuẩn phòng thu cho từng job (`jobs/<job_id>/`):
1. Hỗ trợ 3 dạng đầu vào (chỉ video, nền video/ảnh + nhạc, chỉ nhạc).
2. Nếu chọn Series `30s-cham-tim` -> tự giới hạn cắt nhạc tối đa 30s; các Series khác tối đa 59s (cắt 45s RMS cao nhất).
3. Bước A âm thanh (`audio_master.master_to_clean_wav`): chuẩn hóa 2 lượt `-14 LUFS` ra `jobs/<job_id>/audio_clean.wav`.
4. Chạy `stable-ts` trên `audio_clean.wav` (trước khi fade và trước khi trộn tiếng mưa/đĩa than) để không sót từ đầu/cuối.
5. Phân tích tâm trạng (Gemini -> Từ khóa tiếng Việt -> Xoay vòng `.state.json`) & áp Series preset gợi ý nếu để `auto`.
6. Bước B âm thanh (`audio_master.remaster_from_clean`): trộn âm nền không gian (`normalize=0`) + limiter `-1.0 dBTP` + fade `qsin` ra `jobs/<job_id>/audio.mp3`.
7. Lấy nền qua `fetch_bg.py` vào `jobs/<job_id>/` (kèm `cover_bg.jpg`).
8. Kế thừa `brand_settings` từ `.state.json` (`@tansodem.fm`, logo, watermark, outro) và xuất `jobs/<job_id>/job.json` (+ đồng bộ `current_job.json`).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from dotenv import load_dotenv

SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from audio_master import (  # noqa: E402
    master_to_clean_wav,
    remaster_from_clean,
    resolve_ambient_type,
)
from brand_config import (  # noqa: E402
    AMBIENT_BY_PRESET,
    AMBIENT_FX_BY_PRESET,
    BRAND_LOGO_PATH,
    PRESET_ORDER,
    SERIES_CONFIG,
    format_series_badge,
    get_series_info,
    has_brand_logo,
    resolve_outro_text,
)
from fetch_bg import (  # noqa: E402
    IMAGE_EXTS,
    REMOTION_ACTIVE_DIR,
    VIDEO_EXTS,
    fetch_background,
    prepare_custom_background,
)
from generate_caption import extract_cover_quote  # noqa: E402
from state_manager import (  # noqa: E402
    get_brand_settings,
    next_rotating_preset,
    peek_next_episode,
    record_preset,
)

load_dotenv(PROJECT_ROOT / ".env", encoding="utf-8")

INPUT_DIR = PROJECT_ROOT / "input"
OUTPUT_DIR = PROJECT_ROOT / "output"
PROCESSED_DIR = PROJECT_ROOT / "processed"
JOBS_DIR = PROJECT_ROOT / "jobs"
REMOTION_DIR = PROJECT_ROOT / "remotion"
REMOTION_BRAND_DIR = REMOTION_DIR / "public" / "brand"
CURRENT_JOB_PATH = REMOTION_DIR / "src" / "data" / "current_job.json"

AUDIO_EXTS = {".mp3", ".wav"}
LYRICS_EXTS = {".txt"}
MEDIA_BG_EXTS = VIDEO_EXTS | IMAGE_EXTS

MAX_TIKTOK_SECONDS = 59.0
HIGHLIGHT_CUT_SECONDS = 45.0
DEFAULT_LYRIC_OFFSET = -0.18
MIN_WORD_DURATION = 0.14
MIN_WORDS_PER_LINE = 5
MAX_WORDS_PER_LINE = 9
FPS = 30
VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920

_MODEL_CACHE: Dict[str, Any] = {}


@dataclass
class InputJob:
    video_or_bg_path: Optional[Path]
    audio_path: Optional[Path]
    lyrics_path: Optional[Path]
    output_stem: str
    shared_bg: bool = False

    @property
    def source_files(self) -> List[Path]:
        files: List[Path] = []
        if self.video_or_bg_path is not None:
            files.append(self.video_or_bg_path)
        if self.audio_path is not None:
            files.append(self.audio_path)
        if self.lyrics_path is not None:
            files.append(self.lyrics_path)
        return files


def _ensure_assets_ready() -> None:
    import download_fonts
    import init_ambience

    download_fonts.ensure_fonts()
    init_ambience.ensure_ambience_files()
    # Đồng bộ logo thương hiệu nếu có
    if has_brand_logo():
        REMOTION_BRAND_DIR.mkdir(parents=True, exist_ok=True)
        dest_logo = REMOTION_BRAND_DIR / "logo.png"
        if not dest_logo.exists() or dest_logo.stat().st_size != BRAND_LOGO_PATH.stat().st_size:
            shutil.copy2(BRAND_LOGO_PATH, dest_logo)


def _run_cmd(cmd: Sequence[str], capture: bool = True) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(
        list(cmd),
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        check=False,
    )
    if result.returncode != 0:
        stderr_txt = ""
        if result.stderr:
            stderr_txt = result.stderr.decode("utf-8", errors="replace")[-1200:]
        raise RuntimeError(f"Lệnh thất bại ({result.returncode}): {' '.join(cmd)}\n{stderr_txt}")
    return result


def probe_media(path: Path) -> Dict[str, Any]:
    proc = _run_cmd(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ]
    )
    info = json.loads(proc.stdout.decode("utf-8"))
    streams = info.get("streams", [])
    fmt = info.get("format", {})
    duration = float(fmt.get("duration") or 0.0)
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if duration <= 0.0:
        for s in streams:
            if s.get("duration"):
                duration = max(duration, float(s["duration"]))
    return {
        "duration": duration,
        "has_video": video_stream is not None,
        "has_audio": audio_stream is not None,
    }


def parse_song_metadata(stem: str) -> Tuple[str, str, bool]:
    cleaned = re.sub(r"\s+", " ", stem).strip()
    if " - " in cleaned:
        left, right = cleaned.split(" - ", 1)
    elif "-" in cleaned:
        left, right = cleaned.split("-", 1)
    else:
        return "", "", False

    title = left.strip()
    artist = right.strip()
    if not title or not artist:
        return "", "", False
    return title, artist, True


def sanitize_filename_stem(stem: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", stem).strip(" .")
    return cleaned or f"video_{int(time.time())}"


def discover_jobs(input_dir: Path = INPUT_DIR) -> List[InputJob]:
    if not input_dir.exists():
        return []

    all_files = sorted(
        [
            p
            for p in input_dir.iterdir()
            if p.is_file() and not p.name.startswith(".") and not p.name.startswith("~")
        ],
        key=lambda p: p.name.lower(),
    )

    bgs = [p for p in all_files if p.suffix.lower() in MEDIA_BG_EXTS]
    audios = [p for p in all_files if p.suffix.lower() in AUDIO_EXTS]
    lyrics_files = [p for p in all_files if p.suffix.lower() in LYRICS_EXTS]

    used_bgs: set[Path] = set()
    used_audios: set[Path] = set()
    used_lyrics: set[Path] = set()

    lyrics_by_stem = {p.stem.lower(): p for p in lyrics_files}
    audio_by_stem = {p.stem.lower(): p for p in audios}

    jobs: List[InputJob] = []

    for bg in bgs:
        key = bg.stem.lower()
        if key in audio_by_stem and audio_by_stem[key] not in used_audios:
            aud = audio_by_stem[key]
            lyr = lyrics_by_stem.get(key)
            used_bgs.add(bg)
            used_audios.add(aud)
            if lyr:
                used_lyrics.add(lyr)
            jobs.append(
                InputJob(
                    video_or_bg_path=bg,
                    audio_path=aud,
                    lyrics_path=lyr,
                    output_stem=sanitize_filename_stem(aud.stem),
                )
            )

    rem_bgs = [b for b in bgs if b not in used_bgs]
    rem_audios = [a for a in audios if a not in used_audios]
    rem_lyrics = [l for l in lyrics_files if l not in used_lyrics]

    if len(rem_bgs) == 1 and len(rem_audios) == 1:
        bg, aud = rem_bgs[0], rem_audios[0]
        lyr = (
            lyrics_by_stem.get(aud.stem.lower())
            or lyrics_by_stem.get(bg.stem.lower())
            or (rem_lyrics[0] if len(rem_lyrics) == 1 else None)
        )
        preferred_stem = aud.stem if "-" in aud.stem else (bg.stem if "-" in bg.stem else aud.stem)
        jobs.append(
            InputJob(
                video_or_bg_path=bg,
                audio_path=aud,
                lyrics_path=lyr,
                output_stem=sanitize_filename_stem(preferred_stem),
            )
        )
        return jobs

    if len(rem_bgs) == 1 and len(rem_audios) > 1:
        bg = rem_bgs[0]
        for aud in rem_audios:
            lyr = lyrics_by_stem.get(aud.stem.lower())
            jobs.append(
                InputJob(
                    video_or_bg_path=bg,
                    audio_path=aud,
                    lyrics_path=lyr,
                    output_stem=sanitize_filename_stem(aud.stem),
                    shared_bg=True,
                )
            )
        return jobs

    for bg in rem_bgs:
        if bg.suffix.lower() not in VIDEO_EXTS:
            continue
        lyr = lyrics_by_stem.get(bg.stem.lower())
        if lyr is None and len(rem_bgs) == 1 and not rem_audios and len(rem_lyrics) == 1:
            lyr = rem_lyrics[0]
        if lyr:
            used_lyrics.add(lyr)
        jobs.append(
            InputJob(
                video_or_bg_path=bg,
                audio_path=None,
                lyrics_path=lyr,
                output_stem=sanitize_filename_stem(bg.stem),
            )
        )

    for aud in rem_audios:
        lyr = lyrics_by_stem.get(aud.stem.lower())
        if lyr is None and len(rem_audios) == 1 and not rem_bgs and len(rem_lyrics) == 1:
            lyr = rem_lyrics[0]
        if lyr:
            used_lyrics.add(lyr)
        jobs.append(
            InputJob(
                video_or_bg_path=None,
                audio_path=aud,
                lyrics_path=lyr,
                output_stem=sanitize_filename_stem(aud.stem),
            )
        )

    return jobs


def find_best_energy_segment(audio_path: Path, clip_duration: float = HIGHLIGHT_CUT_SECONDS) -> float:
    sample_rate = 8000
    proc = _run_cmd(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(audio_path),
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-f",
            "s16le",
            "-",
        ]
    )
    samples = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    total_sec = int(len(samples) // sample_rate)
    window = int(round(clip_duration))
    if total_sec <= window:
        return 0.0

    trimmed = samples[: total_sec * sample_rate].reshape(total_sec, sample_rate)
    energy_per_sec = np.mean(trimmed * trimmed, axis=1)
    kernel = np.ones(window, dtype=np.float32)
    window_scores = np.convolve(energy_per_sec, kernel, mode="valid")
    return float(int(np.argmax(window_scores)))


def _has_cuda_gpu() -> bool:
    if os.environ.get("WHISPER_DEVICE", "").strip().lower() == "cpu":
        return False
    # Trên Windows, ctranslate2/faster-whisper cần cublas64_12.dll để chạy CUDA.
    # Nếu máy có driver NVIDIA nhưng chưa cài CUDA Toolkit 12, tự hạ sang CPU int8 để tránh lỗi lúc transcribe.
    if os.name == "nt":
        import ctypes

        try:
            ctypes.WinDLL("cublas64_12.dll")
        except OSError:
            print("[lyrics] Không tìm thấy cublas64_12.dll trên Windows -> Tự động dùng CPU (int8) ổn định.")
            return False
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            return True
    except Exception:
        pass
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def _is_cuda_runtime_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(k in msg for k in ("cublas", "cudnn", "cudart", "cuda", ".dll", "cannot be loaded"))


def load_whisper_model(preferred_model: Optional[str] = None, force_cpu: bool = False) -> Any:
    import stable_whisper

    requested = (preferred_model or os.environ.get("WHISPER_MODEL") or "medium").strip()
    use_cuda = False if force_cpu else _has_cuda_gpu()
    cache_key = f"{requested}:{'cuda' if use_cuda else 'cpu'}"
    if cache_key in _MODEL_CACHE:
        return _MODEL_CACHE[cache_key]

    candidates: List[Tuple[str, str, str]] = []
    if use_cuda:
        candidates.append((requested, "cuda", "float16"))
        candidates.append((requested, "cuda", "int8_float16"))
        if requested != "small":
            candidates.append(("small", "cuda", "float16"))
    # Luôn có phương án dự phòng CPU int8 ngay phía sau
    candidates.append((requested, "cpu", "int8"))
    if requested != "small":
        candidates.append(("small", "cpu", "int8"))

    last_err: Optional[Exception] = None
    for model_name, device, compute_type in candidates:
        try:
            print(
                f"[lyrics] Đang nạp Stable Whisper (faster-whisper): "
                f"model='{model_name}', device='{device}', compute_type='{compute_type}'..."
            )
            model = stable_whisper.load_faster_whisper(
                model_name,
                device=device,
                compute_type=compute_type,
                cpu_threads=max(1, min(8, os.cpu_count() or 4)),
            )
            _MODEL_CACHE[cache_key] = model
            return model
        except Exception as exc:
            last_err = exc
            print(f"[lyrics] Không nạp được {model_name}/{device}/{compute_type}: {exc}")

    try:
        fallback_name = "small"
        model = stable_whisper.load_model(fallback_name, device="cpu")
        _MODEL_CACHE[cache_key] = model
        return model
    except Exception as exc:
        raise RuntimeError(f"Không thể nạp model Whisper: {last_err} | {exc}") from exc


def _load_audio_16k_float32(audio_path: Path) -> np.ndarray:
    proc = _run_cmd(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(audio_path),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "s16le",
            "-",
        ]
    )
    return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def distribute_words_by_char_length(
    text: str,
    line_start: float,
    line_end: float,
    min_word_dur: float = MIN_WORD_DURATION,
) -> List[Dict[str, Any]]:
    tokens = [tok.strip() for tok in text.strip().split() if tok.strip()]
    if not tokens:
        return []

    start = max(0.0, float(line_start))
    end = max(start + 0.14, float(line_end))
    total_dur = end - start

    weights = [max(1, len(tok)) for tok in tokens]
    weight_sum = float(sum(weights))

    cursor = start
    words: List[Dict[str, Any]] = []
    for idx, (tok, w) in enumerate(zip(tokens, weights)):
        seg_dur = total_dur * (w / weight_sum)
        w_start = cursor
        w_end = end if idx == len(tokens) - 1 else min(end, cursor + seg_dur)
        if w_end - w_start < min_word_dur:
            w_end = min(end, w_start + min_word_dur)
        words.append(
            {
                "word": tok,
                "start": round(w_start, 3),
                "end": round(max(w_start, w_end), 3),
            }
        )
        cursor = min(end, w_start + seg_dur)
    return words


def normalize_line_words(
    words: Optional[List[Dict[str, Any]]],
    text: str,
    line_start: float,
    line_end: float,
    duration_sec: float,
    offset_sec: float = 0.0,
) -> Tuple[str, float, float, List[Dict[str, Any]]]:
    clean_text = re.sub(r"\s+", " ", (text or "")).strip()
    adj_line_start = max(0.0, min(duration_sec, float(line_start) + offset_sec))
    adj_line_end = max(adj_line_start + 0.14, min(duration_sec, float(line_end) + offset_sec))

    if not words:
        generated = distribute_words_by_char_length(clean_text, adj_line_start, adj_line_end)
        final_text = " ".join(w["word"] for w in generated) if generated else clean_text
        return final_text, round(adj_line_start, 3), round(adj_line_end, 3), generated

    cleaned_words: List[Dict[str, Any]] = []
    for w in words:
        tok = str(w.get("word", "")).strip()
        if not tok:
            continue
        ws = max(0.0, min(duration_sec, float(w.get("start", line_start)) + offset_sec))
        we = max(ws, min(duration_sec, float(w.get("end", ws + MIN_WORD_DURATION)) + offset_sec))
        cleaned_words.append({"word": tok, "start": ws, "end": we})

    if not cleaned_words:
        generated = distribute_words_by_char_length(clean_text, adj_line_start, adj_line_end)
        final_text = " ".join(w["word"] for w in generated) if generated else clean_text
        return final_text, round(adj_line_start, 3), round(adj_line_end, 3), generated

    actual_start = max(0.0, min(adj_line_start, cleaned_words[0]["start"]))
    actual_end = min(duration_sec, max(adj_line_end, cleaned_words[-1]["end"], actual_start + 0.14))

    for w in cleaned_words:
        w["start"] = round(max(0.0, min(actual_end, w["start"])), 3)
        min_end = min(actual_end, w["start"] + MIN_WORD_DURATION)
        w["end"] = round(max(min_end, min(actual_end, w["end"])), 3)

    rebuilt_text = " ".join(w["word"] for w in cleaned_words).strip()
    rebuilt_text = re.sub(r"\s+([,.;:!?…])", r"\1", rebuilt_text)
    return rebuilt_text, round(actual_start, 3), round(actual_end, 3), cleaned_words


def reconcile_edited_lyrics(
    old_lyrics: List[Dict[str, Any]],
    edited_lines: List[Dict[str, Any]],
    duration_sec: float,
) -> List[Dict[str, Any]]:
    """
    Bảo toàn 100% mốc thời gian từng từ khi sửa dấu tiếng Việt mà số từ không đổi;
    nếu số từ thay đổi -> phân bổ lại theo tỉ lệ độ dài ký tự trong [start, end].
    """
    old_by_id: Dict[Any, Dict[str, Any]] = {line.get("id"): line for line in (old_lyrics or [])}
    result: List[Dict[str, Any]] = []

    for idx, item in enumerate(edited_lines):
        raw_text = re.sub(r"\s+", " ", str(item.get("text", "")).strip())
        if not raw_text:
            continue

        new_start = max(0.0, min(duration_sec, float(item.get("start", 0.0))))
        new_end = max(new_start + 0.14, min(duration_sec, float(item.get("end", new_start + 1.5))))
        new_tokens = [tok.strip() for tok in raw_text.split() if tok.strip()]

        prev = old_by_id.get(item.get("id"))
        prev_words = (prev.get("words") if isinstance(prev, dict) else None) or item.get("words") or []

        if isinstance(prev_words, list) and len(prev_words) == len(new_tokens) and len(new_tokens) > 0:
            old_line_start = float(prev.get("start", new_start)) if isinstance(prev, dict) else new_start
            delta = round(new_start - old_line_start, 4)
            preserved_words: List[Dict[str, Any]] = []
            for tok, pw in zip(new_tokens, prev_words):
                ws = max(0.0, min(duration_sec, float(pw.get("start", new_start)) + delta))
                we = max(ws, min(duration_sec, float(pw.get("end", ws + MIN_WORD_DURATION)) + delta))
                preserved_words.append({"word": tok, "start": round(ws, 3), "end": round(we, 3)})
            words_final = preserved_words
        else:
            words_final = distribute_words_by_char_length(raw_text, new_start, new_end)

        result.append(
            {
                "id": idx,
                "text": " ".join(w["word"] for w in words_final),
                "start": round(new_start, 3),
                "end": round(new_end, 3),
                "words": words_final,
            }
        )

    result.sort(key=lambda x: x["start"])
    for i, ln in enumerate(result):
        ln["id"] = i
    return result


def _extract_segments_from_result(result: Any) -> List[List[Dict[str, Any]]]:
    segments_words: List[List[Dict[str, Any]]] = []
    if result is None:
        return segments_words

    for seg in getattr(result, "segments", []) or []:
        words_raw = getattr(seg, "words", None) or []
        seg_words: List[Dict[str, Any]] = []
        if words_raw:
            for w in words_raw:
                token = str(getattr(w, "word", "")).strip()
                if not token:
                    continue
                w_start = float(getattr(w, "start", seg.start))
                w_end = float(getattr(w, "end", seg.end))
                if w_end < w_start:
                    w_end = w_start + MIN_WORD_DURATION
                seg_words.append({"word": token, "start": w_start, "end": w_end})
        else:
            text = str(getattr(seg, "text", "")).strip()
            if text:
                s0 = float(getattr(seg, "start", 0.0))
                s1 = max(s0 + 0.25, float(getattr(seg, "end", s0 + 1.0)))
                seg_words = distribute_words_by_char_length(text, s0, s1)
        if seg_words:
            segments_words.append(seg_words)
    return segments_words


def _split_long_word_group(words: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    n = len(words)
    if n <= MAX_WORDS_PER_LINE:
        return [words]
    num_chunks = math.ceil(n / MAX_WORDS_PER_LINE)
    while num_chunks > 1 and (n / num_chunks) < MIN_WORDS_PER_LINE:
        num_chunks -= 1

    chunks: List[List[Dict[str, Any]]] = []
    start_idx = 0
    remaining_chunks = num_chunks

    while remaining_chunks > 1:
        remaining_words = n - start_idx
        min_take = max(MIN_WORDS_PER_LINE, remaining_words - (remaining_chunks - 1) * MAX_WORDS_PER_LINE)
        max_take = min(MAX_WORDS_PER_LINE, remaining_words - (remaining_chunks - 1) * MIN_WORDS_PER_LINE)
        ideal_take = remaining_words / remaining_chunks

        if min_take > max_take:
            take = max(1, round(ideal_take))
        else:
            best_take = round(ideal_take)
            best_score = -1e9
            for cand in range(min_take, max_take + 1):
                split_pos = start_idx + cand
                prev_word = words[split_pos - 1]["word"]
                next_word = words[split_pos]
                gap = max(0.0, next_word["start"] - words[split_pos - 1]["end"])
                punct_bonus = 1.6 if re.search(r"[,.;:!?…]$", prev_word) else 0.0
                balance_penalty = abs(cand - ideal_take) * 0.45
                score = punct_bonus + min(gap, 1.5) * 1.2 - balance_penalty
                if score > best_score:
                    best_score = score
                    best_take = cand
            take = best_take

        chunks.append(words[start_idx : start_idx + take])
        start_idx += take
        remaining_chunks -= 1

    if start_idx < n:
        chunks.append(words[start_idx:])
    return chunks


def format_lyric_lines(
    segments_words: List[List[Dict[str, Any]]],
    duration_sec: float,
    offset_sec: float = DEFAULT_LYRIC_OFFSET,
    preserve_short_lines: bool = False,
) -> List[Dict[str, Any]]:
    merged_groups: List[List[Dict[str, Any]]] = []
    for seg in segments_words:
        if not seg:
            continue
        if (
            not preserve_short_lines
            and merged_groups
            and len(merged_groups[-1]) < MIN_WORDS_PER_LINE
            and len(merged_groups[-1]) + len(seg) <= MAX_WORDS_PER_LINE
        ):
            gap = seg[0]["start"] - merged_groups[-1][-1]["end"]
            last_text = merged_groups[-1][-1]["word"]
            if gap <= 0.45 and not re.search(r"[.!?]$", last_text):
                merged_groups[-1].extend(seg)
                continue
        merged_groups.append(list(seg))

    balanced_lines: List[List[Dict[str, Any]]] = []
    for grp in merged_groups:
        balanced_lines.extend(_split_long_word_group(grp))

    formatted: List[Dict[str, Any]] = []
    for line_words in balanced_lines:
        raw_start = line_words[0]["start"]
        raw_end = max(raw_start + 0.35, line_words[-1]["end"])
        raw_text = " ".join(w["word"] for w in line_words)
        text, l_start, l_end, norm_words = normalize_line_words(
            words=line_words,
            text=raw_text,
            line_start=raw_start,
            line_end=raw_end,
            duration_sec=duration_sec,
            offset_sec=offset_sec,
        )
        if not text or l_start >= duration_sec - 0.05:
            continue
        formatted.append(
            {
                "id": len(formatted),
                "text": text,
                "start": l_start,
                "end": l_end,
                "words": norm_words,
            }
        )

    for i in range(len(formatted) - 1):
        curr = formatted[i]
        nxt = formatted[i + 1]
        if nxt["start"] < curr["start"] + 0.15:
            nxt["start"] = round(min(duration_sec, curr["start"] + 0.15), 3)
        if curr["end"] > nxt["start"]:
            curr["end"] = round(max(curr["start"] + 0.15, nxt["start"] - 0.03), 3)
            for w in curr["words"]:
                if w["end"] > curr["end"]:
                    w["end"] = curr["end"]
                if w["start"] > w["end"]:
                    w["start"] = w["end"]
    return formatted


def _slice_segments_to_window(
    segments_words: List[List[Dict[str, Any]]],
    trim_start: float,
    window_duration: float,
) -> List[List[Dict[str, Any]]]:
    trim_end = trim_start + window_duration
    sliced: List[List[Dict[str, Any]]] = []
    for seg in segments_words:
        kept: List[Dict[str, Any]] = []
        for w in seg:
            mid = (w["start"] + w["end"]) * 0.5
            if trim_start <= mid <= trim_end:
                kept.append(
                    {
                        "word": w["word"],
                        "start": max(0.0, w["start"] - trim_start),
                        "end": min(window_duration, w["end"] - trim_start),
                    }
                )
        if kept:
            sliced.append(kept)
    return sliced


def generate_synced_lyrics(
    clean_wav: Path,
    full_audio_wav: Path,
    duration_sec: float,
    trim_start_sec: float,
    lyrics_path: Optional[Path] = None,
    lyrics_text_override: Optional[str] = None,
    whisper_model_name: Optional[str] = None,
    offset_sec: float = DEFAULT_LYRIC_OFFSET,
) -> Tuple[List[Dict[str, Any]], str]:
    """Luôn chạy `stable-ts` trên `audio_clean.wav` (trước khi fade và trước khi trộn âm nền)."""
    model = load_whisper_model(whisper_model_name)
    clip_audio_16k = _load_audio_16k_float32(clean_wav)

    raw_text = ""
    if lyrics_text_override and lyrics_text_override.strip():
        raw_text = lyrics_text_override.strip()
    elif lyrics_path is not None and lyrics_path.exists():
        raw_text = lyrics_path.read_text(encoding="utf-8-sig").strip()

    def _invoke_with_cpu_fallback(fn):
        nonlocal model
        try:
            return fn(model)
        except Exception as exc:
            if _is_cuda_runtime_error(exc):
                print(f"[lyrics] Lỗi thư viện CUDA/cuBLAS khi chạy ({exc}) -> Tự chuyển sang CPU (int8) và chạy lại...")
                _MODEL_CACHE.clear()
                model = load_whisper_model(whisper_model_name, force_cpu=True)
                return fn(model)
            raise

    if raw_text:
        print("[lyrics] Có lời gốc (.txt) -> Chạy Forced Alignment trên audio_clean.wav...")
        segments_words: List[List[Dict[str, Any]]] = []

        if trim_start_sec > 0.5:
            try:
                full_audio_16k = _load_audio_16k_float32(full_audio_wav)
                full_res = _invoke_with_cpu_fallback(
                    lambda m: m.align(full_audio_16k, raw_text, language="vi", original_split=True)
                )
                segments_words = _slice_segments_to_window(
                    _extract_segments_from_result(full_res), trim_start_sec, duration_sec
                )
            except Exception as exc:
                print(f"[lyrics] Cảnh báo align bản full thất bại ({exc}), thử align trực tiếp trên audio_clean.wav...")

        if not segments_words:
            res = _invoke_with_cpu_fallback(
                lambda m: m.align(clip_audio_16k, raw_text, language="vi", original_split=True)
            )
            segments_words = _extract_segments_from_result(res)

        if segments_words:
            all_starts = [w["start"] for seg in segments_words for w in seg]
            span = (max(all_starts) - min(all_starts)) if all_starts else 0.0
            if len(all_starts) > 2 and span < 0.25:
                print("[lyrics] Âm thanh không có giọng hát rõ -> Phân bổ nhịp đều theo độ dài ký tự.")
                raw_lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
                pad = min(0.35, duration_sec * 0.06)
                usable = max(0.5, duration_sec - pad * 2)
                total_chars = sum(max(1, len(ln)) for ln in raw_lines)
                cursor = pad
                distributed: List[List[Dict[str, Any]]] = []
                for ln in raw_lines:
                    line_dur = usable * (max(1, len(ln)) / max(1, total_chars))
                    distributed.append(distribute_words_by_char_length(ln, cursor, cursor + line_dur))
                    cursor += line_dur
                segments_words = distributed

        formatted = format_lyric_lines(
            segments_words,
            duration_sec=duration_sec,
            offset_sec=offset_sec,
            preserve_short_lines=True,
        )
        return formatted, "align"

    print("[lyrics] Không có .txt -> Chạy transcribe(language='vi') trên audio_clean.wav...")
    res = _invoke_with_cpu_fallback(
        lambda m: m.transcribe(clip_audio_16k, language="vi", word_timestamps=True, vad=False)
    )
    segments_words = _extract_segments_from_result(res)
    formatted = format_lyric_lines(
        segments_words,
        duration_sec=duration_sec,
        offset_sec=offset_sec,
        preserve_short_lines=False,
    )
    return formatted, "transcribe" if formatted else "empty"


def analyze_mood_and_preset(
    lyrics: List[Dict[str, Any]],
    song_title: str = "",
    requested_preset: str = "auto",
    series_id: str = "none",
    commit_state: bool = True,
) -> Dict[str, Any]:
    if requested_preset in PRESET_ORDER:
        if commit_state:
            record_preset(requested_preset)
        return {"preset": requested_preset, "image_query": "", "video_query": "", "mood_source": "manual"}

    # Nếu Series có preset gợi ý đặc trưng (vd: dem-khuya -> rainy-night, chieu-thu-6 -> warm-sunset, nhac-cu -> minimal-film)
    suggested = get_series_info(series_id).get("suggested_preset")
    if suggested in PRESET_ORDER:
        if commit_state:
            record_preset(suggested)
        return {"preset": suggested, "image_query": "", "video_query": "", "mood_source": f"series:{series_id}"}

    lyrics_text = " ".join(str(x.get("text", "")) for x in lyrics).strip()
    combined = f"{song_title} {lyrics_text}".strip()

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if gemini_key and combined:
        try:
            from google import genai

            client = genai.Client(api_key=gemini_key)
            prompt = (
                "Phân tích tâm trạng lời bài hát tiếng Việt sau và chọn 1 preset phù hợp nhất:\n"
                "- rainy-night: mưa, đêm, cô đơn, buồn sâu lắng\n"
                "- warm-sunset: hoàng hôn, chiều, nắng, nhớ nhung, biển, ấm áp\n"
                "- minimal-film: bình yên, cà phê, mây, trăng, tối giản, hoài niệm\n\n"
                f"Nội dung: {combined[:1200]}\n\n"
                "Trả về DUY NHẤT JSON hợp lệ (không markdown) theo mẫu:\n"
                '{"preset": "rainy-night|warm-sunset|minimal-film", '
                '"image_query": "short English Unsplash query", '
                '"video_query": "short English Pixabay video query"}'
            )
            resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", (resp.text or "").strip(), flags=re.MULTILINE).strip()
            parsed = json.loads(raw)
            chosen = str(parsed.get("preset", "")).strip()
            if chosen in PRESET_ORDER:
                if commit_state:
                    record_preset(chosen)
                return {
                    "preset": chosen,
                    "image_query": str(parsed.get("image_query", "")).strip(),
                    "video_query": str(parsed.get("video_query", "")).strip(),
                    "mood_source": "gemini",
                }
        except Exception as exc:
            print(f"[mood] Gemini fallback sang phân tích từ khóa offline: {exc}")

    low = combined.lower()
    keyword_groups = {
        "rainy-night": ["mưa", "đêm", "cô đơn", "buồn", "khóc", "lạnh", "khuya", "nước mắt", "vắng", "tối"],
        "warm-sunset": ["hoàng hôn", "chiều", "nắng", "nhớ", "biển", "vàng", "ấm", "mùa thu", "gió", "thương"],
        "minimal-film": ["bình yên", "cà phê", "mây", "trăng", "phố", "chậm", "mơ", "yên bình", "nhẹ nhàng"],
    }
    scores = {p: sum(low.count(kw) for kw in kws) for p, kws in keyword_groups.items()}
    best_preset = max(scores, key=lambda k: scores[k])
    if scores[best_preset] > 0:
        if commit_state:
            record_preset(best_preset)
        return {"preset": best_preset, "image_query": "", "video_query": "", "mood_source": "keywords"}

    rotated = next_rotating_preset(commit=commit_state)
    return {"preset": rotated, "image_query": "", "video_query": "", "mood_source": "rotate"}


def sync_job_assets_to_dir(job_dir: Path, target_active_dir: Path, target_brand_dir: Optional[Path] = None) -> None:
    """Chép nhanh tài nguyên của job (audio.mp3, bg.*, cover_bg.jpg) & brand/logo.png vào thư mục đích."""
    target_active_dir.mkdir(parents=True, exist_ok=True)
    for stale in ("audio.mp3", "bg.jpg", "bg.png", "bg.webp", "bg.mp4", "cover_bg.jpg"):
        p = target_active_dir / stale
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass

    for fname in ("audio.mp3", "bg.jpg", "bg.png", "bg.webp", "bg.mp4", "cover_bg.jpg"):
        src = job_dir / fname
        if src.exists():
            shutil.copy2(src, target_active_dir / fname)

    if target_brand_dir is not None and has_brand_logo():
        target_brand_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(BRAND_LOGO_PATH, target_brand_dir / "logo.png")


def prepare_job(
    job: InputJob,
    job_id: Optional[str] = None,
    job_dir: Optional[Path] = None,
    preset: str = "auto",
    bg_source: Optional[str] = None,
    lyric_mode: str = "word-glow",
    show_visualizer: bool = True,
    offset_sec: float = DEFAULT_LYRIC_OFFSET,
    song_title_override: Optional[str] = None,
    artist_override: Optional[str] = None,
    lyrics_text_override: Optional[str] = None,
    whisper_model: Optional[str] = None,
    series_id: str = "none",
    episode_override: Optional[int] = None,
    show_series_badge: bool = True,
    requester: str = "",
    export_cover: bool = True,
    cover_quote: str = "",
    show_video_caption: bool = True,
    video_caption: str = "",
    enable_audio_master: bool = True,
    target_lufs: float = -14.0,
    fade_in: float = 0.8,
    fade_out: float = 2.2,
    ambient_type: str = "auto",
    ambient_volume: float = 0.12,
    clip_duration: Optional[float] = None,
    trim_start_override: Optional[float] = None,
    trim_end_override: Optional[float] = None,
    custom_caption_opener: str = "",
    pinned_comment_override: Optional[int] = None,
    scheduled_day: Optional[int] = None,
    scheduled_cycle: Optional[int] = None,
    scheduled_time: str = "",
    schedule_slot_id: str = "",
    source_url: str = "",
    source_platform: str = "",
    tiktok_sound_hint: str = "",
    brand_overrides: Optional[Dict[str, Any]] = None,
    commit_state: bool = True,
    sync_to_remotion_public: bool = True,
) -> Dict[str, Any]:
    """Chuẩn bị trọn bộ 1 job Studio Pro trong `jobs/<job_id>/`."""
    _ensure_assets_ready()

    resolved_job_id = job_id or f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    target_job_dir = job_dir or (JOBS_DIR / resolved_job_id)
    target_job_dir.mkdir(parents=True, exist_ok=True)

    series_key = series_id if series_id in SERIES_CONFIG else "none"
    series_info = get_series_info(series_key)

    if song_title_override is not None or artist_override is not None:
        song_title = (song_title_override or "").strip()
        artist = (artist_override or "").strip()
        show_metadata = bool(song_title or artist)
    else:
        song_title, artist, show_metadata = parse_song_metadata(job.output_stem)

    if job.audio_path is not None:
        audio_source = job.audio_path
    elif job.video_or_bg_path is not None:
        v_info = probe_media(job.video_or_bg_path)
        if not v_info["has_audio"]:
            raise RuntimeError(
                f"Video '{job.video_or_bg_path.name}' không có âm thanh và không có file nhạc đi kèm."
            )
        audio_source = job.video_or_bg_path
    else:
        raise RuntimeError("Thiếu cả file video lẫn file nhạc đầu vào.")

    clean_wav = target_job_dir / "audio_clean.wav"
    final_mp3 = target_job_dir / "audio.mp3"

    if clip_duration is not None and float(clip_duration) > 0:
        max_allowed = float(clip_duration)
        cut_window = float(clip_duration)
    else:
        max_allowed = float(series_info.get("max_duration", MAX_TIKTOK_SECONDS))
        cut_window = float(series_info.get("cut_duration", HIGHLIGHT_CUT_SECONDS))

    with tempfile.TemporaryDirectory(prefix="tiktok_pro_") as tmp_str:
        full_audio_wav = Path(tmp_str) / "full_audio.wav"
        _run_cmd(
            [
                "ffmpeg", "-y", "-v", "error", "-i", str(audio_source),
                "-vn", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(full_audio_wav),
            ]
        )
        raw_dur = probe_media(full_audio_wav)["duration"]
        if raw_dur <= 0.2:
            raise RuntimeError(f"File âm thanh quá ngắn hoặc lỗi: {audio_source.name}")

        trim_start = 0.0
        trim_dur: Optional[float] = None
        if trim_start_override is not None:
            trim_start = max(0.0, min(float(trim_start_override), max(0.0, raw_dur - 1.0)))
            if trim_end_override is not None and float(trim_end_override) > trim_start + 1.0:
                trim_dur = min(MAX_TIKTOK_SECONDS, float(trim_end_override) - trim_start, raw_dur - trim_start)
            else:
                trim_dur = min(MAX_TIKTOK_SECONDS, cut_window, raw_dur - trim_start)
            print(
                f"[prepare] Cắt thủ công theo mốc người dùng: {trim_start:.1f}s -> {trim_start + trim_dur:.1f}s ({trim_dur:.1f}s)"
            )
        elif raw_dur > max_allowed + 0.25:
            trim_start = find_best_energy_segment(full_audio_wav, cut_window)
            trim_dur = min(cut_window, raw_dur - trim_start)
            print(
                f"[prepare] Nhạc dài {raw_dur:.1f}s (> {max_allowed:.0f}s) -> "
                f"Cắt tự động {trim_dur:.1f}s cao trào nhất từ giây {trim_start:.1f}s (RMS)"
            )

        # Bước A: Chuẩn hóa 2 lượt -14 LUFS -> audio_clean.wav (48kHz Stereo)
        clean_report = master_to_clean_wav(
            input_audio=full_audio_wav,
            clean_wav_dest=clean_wav,
            target_lufs=target_lufs,
            enable_master=enable_audio_master,
            trim_start=trim_start,
            trim_duration=trim_dur,
        )
        duration_sec = float(clean_report["duration"])

        # Nhận diện lời từ audio_clean.wav (trước khi fade & trước khi trộn âm nền)
        lyrics, lyrics_source = generate_synced_lyrics(
            clean_wav=clean_wav,
            full_audio_wav=full_audio_wav,
            duration_sec=duration_sec,
            trim_start_sec=trim_start,
            lyrics_path=job.lyrics_path,
            lyrics_text_override=lyrics_text_override,
            whisper_model_name=whisper_model,
            offset_sec=offset_sec,
        )

    # Phân tích tâm trạng & chọn Preset
    mood_info = analyze_mood_and_preset(
        lyrics=lyrics,
        song_title=song_title,
        requested_preset=preset,
        series_id=series_key,
        commit_state=commit_state,
    )
    chosen_preset = mood_info["preset"]
    ambient_fx = AMBIENT_FX_BY_PRESET.get(chosen_preset, "rain")

    # Bước B: Trộn âm nền không gian + limiter -1.0 dBTP + fade qsin -> audio.mp3
    audio_report = remaster_from_clean(
        clean_wav=clean_wav,
        output_mp3=final_mp3,
        preset=chosen_preset,
        ambient_type=ambient_type,
        ambient_volume=ambient_volume,
        fade_in=fade_in,
        fade_out=fade_out,
        input_lufs=clean_report.get("input_lufs"),
    )

    # Chọn/chuẩn bị nền + trích cover_bg.jpg vào target_job_dir
    use_uploaded_bg = (
        job.video_or_bg_path is not None
        and (bg_source in (None, "", "auto", "upload"))
    )
    if use_uploaded_bg and job.video_or_bg_path is not None:
        bg_info = prepare_custom_background(
            job.video_or_bg_path,
            audio_duration_sec=duration_sec,
            target_dir=target_job_dir,
        )
    else:
        effective_bg_source = None if bg_source == "upload" else bg_source
        bg_info = fetch_background(
            preset=chosen_preset,
            bg_source=effective_bg_source,
            image_query=mood_info.get("image_query") or None,
            video_query=mood_info.get("video_query") or None,
            audio_duration_sec=duration_sec,
            target_dir=target_job_dir,
        )

    # Kế thừa thương hiệu Tần Số Đêm từ .state.json
    brand = get_brand_settings()
    if brand_overrides:
        for k, v in brand_overrides.items():
            if v is not None:
                brand[k] = v

    # Tính số tập dự kiến (KHÔNG ghi tăng series_counters ở bước prepare!)
    if series_key != "none":
        ep_num = int(episode_override) if (episode_override is not None and int(episode_override) > 0) else peek_next_episode(series_key)
    else:
        ep_num = 0

    series_badge = format_series_badge(series_key, ep_num)
    resolved_quote = (cover_quote or "").strip() or extract_cover_quote(lyrics, max_chars=45)
    resolved_video_caption = (video_caption or "").strip()
    if not resolved_video_caption and show_video_caption:
        try:
            from generate_caption import generate_on_video_caption

            resolved_video_caption = generate_on_video_caption(
                song_title=song_title,
                artist=artist,
                preset=chosen_preset,
                lyrics=lyrics,
                custom_caption_opener=custom_caption_opener,
            )
        except Exception as exc:
            print(f"[video_caption] Không tạo được caption trên video: {exc}")

    final_output_stem = sanitize_filename_stem(
        f"{song_title} - {artist}" if (song_title and artist) else (song_title or job.output_stem)
    )

    job_payload: Dict[str, Any] = {
        "jobId": resolved_job_id,
        "outputStem": final_output_stem,
        "songTitle": song_title,
        "artist": artist,
        "showMetadata": show_metadata,
        "preset": chosen_preset,
        "mood_source": mood_info.get("mood_source", "rotate"),
        "image_query": mood_info.get("image_query", ""),
        "video_query": mood_info.get("video_query", ""),
        "fps": FPS,
        "width": VIDEO_WIDTH,
        "height": VIDEO_HEIGHT,
        "durationSec": round(duration_sec, 3),
        "audioTrimStartSec": round(trim_start, 3),
        "audioTrimEndSec": round(trim_start + duration_sec, 3),
        "fullAudioDurationSec": round(raw_dur, 3),
        "audioPublicPath": "active/audio.mp3",
        "bg_type": bg_info["bg_type"],
        "bgPublicPath": bg_info["bg_public_path"],
        "coverBgPublicPath": bg_info.get("cover_bg_public_path", ""),
        "bgDurationSec": bg_info["bg_duration_sec"],
        "bg_source": bg_info["bg_source"],
        "bg_credit": bg_info["bg_credit"],
        "ken_burns": bg_info["ken_burns"],
        "bg_start_offset": bg_info["bg_start_offset"],
        "bg_flip_x": bg_info["bg_flip_x"],
        "ambient_fx": ambient_fx,
        "show_visualizer": bool(show_visualizer),
        "lyric_mode": lyric_mode if lyric_mode in ("word-glow", "line-fade", "code-editor") else "word-glow",
        "offset": round(float(offset_sec), 3),
        "lyricsSource": lyrics_source,
        "lyrics": lyrics,
        # Series & Cover & On-Video Caption
        "series_id": series_key,
        "episode": ep_num,
        "episode_override": int(episode_override) if (episode_override is not None and int(episode_override) > 0) else None,
        "series_badge": series_badge,
        "show_series_badge": bool(show_series_badge),
        "requester": (requester or "").strip(),
        "export_cover": bool(export_cover),
        "cover_quote": resolved_quote,
        "show_video_caption": bool(show_video_caption),
        "video_caption": resolved_video_caption,
        # Audio Mastering
        "enable_audio_master": bool(enable_audio_master),
        "target_lufs": float(target_lufs),
        "ambient_type": ambient_type,
        "ambient_volume": float(ambient_volume),
        "fade_in": float(audio_report["fade_in"]),
        "fade_out": float(audio_report["fade_out"]),
        "audio_report": audio_report,
        # Thương hiệu & Outro
        "channel_handle": brand["channel_handle"],
        "has_logo": has_brand_logo(),
        "logoPublicPath": "brand/logo.png" if has_brand_logo() else "",
        "show_watermark": bool(brand["show_watermark"]),
        "watermark_position": brand["watermark_position"],
        "watermark_opacity": float(brand["watermark_opacity"]),
        "show_outro": bool(brand["show_outro"]),
        "outro_duration": float(brand["outro_duration"]),
        "outro_text": resolve_outro_text(brand.get("outro_text", ""), chosen_preset),
        # Lịch phát sóng 15 ngày (Launch Schedule)
        "clip_duration": float(clip_duration) if (clip_duration is not None and float(clip_duration) > 0) else None,
        "custom_caption_opener": (custom_caption_opener or "").strip(),
        "pinned_comment_override": int(pinned_comment_override) if (pinned_comment_override is not None and int(pinned_comment_override) > 0) else None,
        "scheduled_day": int(scheduled_day) if (scheduled_day is not None and int(scheduled_day) > 0) else None,
        "scheduled_cycle": int(scheduled_cycle) if (scheduled_cycle is not None and int(scheduled_cycle) > 0) else None,
        "scheduled_time": (scheduled_time or "").strip(),
        "schedule_slot_id": (schedule_slot_id or "").strip(),
        # Nguồn tải từ link (TikTok / YouTube / SoundCloud)
        "source_url": (source_url or "").strip(),
        "source_platform": (source_platform or "").strip(),
        "tiktok_sound_hint": (tiktok_sound_hint or "").strip(),
        "is_draft": False,
    }

    (target_job_dir / "job.json").write_text(
        json.dumps(job_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    if sync_to_remotion_public:
        sync_job_assets_to_dir(target_job_dir, REMOTION_ACTIVE_DIR, REMOTION_BRAND_DIR)
        CURRENT_JOB_PATH.parent.mkdir(parents=True, exist_ok=True)
        CURRENT_JOB_PATH.write_text(
            json.dumps(job_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print(
        f"[prepare] Xong job '{resolved_job_id}' | Preset={chosen_preset} | Series={series_key} #{ep_num:02d} | "
        f"LUFS={audio_report['output_lufs']} (TP={audio_report['true_peak']}) | Lines={len(lyrics)}"
    )
    return job_payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Chuẩn bị job Studio Pro TikTok Lyric")
    parser.add_argument("--input-dir", type=Path, default=INPUT_DIR)
    parser.add_argument("--preset", choices=["auto", *PRESET_ORDER], default="auto")
    parser.add_argument("--series", choices=list(SERIES_CONFIG.keys()), default="none")
    parser.add_argument("--bg-source", choices=["auto", "unsplash", "pixabay", "local", "upload"], default="auto")
    args = parser.parse_args()

    jobs = discover_jobs(args.input_dir)
    if not jobs:
        print(f"[prepare] Không tìm thấy file hợp lệ trong {args.input_dir}")
        return 1
    prepare_job(jobs[0], preset=args.preset, series_id=args.series, bg_source=args.bg_source)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
