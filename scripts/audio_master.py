#!/usr/bin/env python3
"""
scripts/audio_master.py
-----------------------
Xử lý âm thanh 2 tầng chuẩn phòng thu cho từng job (`jobs/<job_id>/`):

Bước A (`master_to_clean_wav`):
  - Chuẩn hóa 2 lượt (Two-Pass Linear Loudnorm) về `-14 LUFS`, `TP = -1.0 dBTP`, `LRA = 11`
    (tự fallback về 1 lượt nếu file quá ngắn không đo được JSON).
  - Xuất `audio_clean.wav` (48000 Hz, Stereo) để `stable-ts` nhận diện lời chính xác tuyệt đối
    trước khi gắn fade và trộn tiếng mưa/đĩa than/sóng biển.

Bước B (`remaster_from_clean`):
  - Đọc `audio_clean.wav` -> trộn âm nền không gian (`normalize=0`), chặn đỉnh sóng `-1.0 dBTP`
    (`alimiter=limit=0.891:attack=5:release=50`), áp `afade` `curve=qsin` đầu/cuối
    (tổng `fade_in + fade_out <= 40%` thời lượng).
  - Xuất `audio.mp3` (48000 Hz, Stereo, 256k) trong < 1 giây.
  - Trả về báo cáo `{input_lufs, output_lufs, true_peak, duration, fade_in, fade_out, ambient_type, ambient_volume}`.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from brand_config import AMBIENT_BY_PRESET  # noqa: E402
from init_ambience import AMBIENCE_DIR, ensure_ambience_files  # noqa: E402


def _run_ff(cmd: list[str]) -> subprocess.CompletedProcess[bytes]:
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")[-1200:]
        raise RuntimeError(f"FFmpeg lỗi ({proc.returncode}): {' '.join(cmd[:8])}...\n{err}")
    return proc


def probe_audio_duration(path: Path) -> float:
    proc = _run_ff(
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
    dur = float((info.get("format") or {}).get("duration") or 0.0)
    if dur <= 0:
        for s in info.get("streams") or []:
            if s.get("duration"):
                dur = max(dur, float(s["duration"]))
    return dur


def _parse_loudnorm_json(stderr_text: str) -> Optional[Dict[str, str]]:
    """Trích khối JSON cuối cùng do bộ lọc FFmpeg `loudnorm=print_format=json` in ra."""
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr_text, flags=re.DOTALL)
    if not matches:
        return None
    try:
        data = json.loads(matches[-1])
        required = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
        if all(k in data for k in required):
            return {k: str(data[k]) for k in required}
    except Exception:
        return None
    return None


def measure_loudness(audio_path: Path, target_lufs: float = -14.0) -> Optional[Dict[str, str]]:
    """Đo nhanh 5 thông số loudness bằng loudnorm pass 1."""
    proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(audio_path),
            "-af",
            f"loudnorm=I={target_lufs}:TP=-1.0:LRA=11:print_format=json",
            "-f",
            "null",
            "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    stderr_txt = proc.stderr.decode("utf-8", errors="replace")
    return _parse_loudnorm_json(stderr_txt)


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        if f != f or f in (float("inf"), float("-inf")):
            return default
        return f
    except Exception:
        return default


def master_to_clean_wav(
    input_audio: Path,
    clean_wav_dest: Path,
    target_lufs: float = -14.0,
    enable_master: bool = True,
    trim_start: float = 0.0,
    trim_duration: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Bước A: Chuẩn hóa 2 lượt (Two-Pass Linear Loudnorm) về `target_lufs` (-14 LUFS),
    xuất `audio_clean.wav` (48000 Hz, Stereo) sạch để chạy `stable-ts`.
    """
    clean_wav_dest.parent.mkdir(parents=True, exist_ok=True)

    # Tách/cắt ra file nguồn tạm trước khi đo loudness (nếu cần cắt đoạn cao trào)
    src_for_measure = input_audio
    temp_cut: Optional[Path] = None
    if trim_start > 0.01 or trim_duration is not None:
        temp_cut = clean_wav_dest.parent / "_tmp_cut_source.wav"
        cut_cmd = ["ffmpeg", "-y", "-v", "error"]
        if trim_start > 0.01:
            cut_cmd += ["-ss", f"{trim_start:.3f}"]
        if trim_duration is not None and trim_duration > 0:
            cut_cmd += ["-t", f"{trim_duration:.3f}"]
        cut_cmd += [
            "-i",
            str(input_audio),
            "-vn",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(temp_cut),
        ]
        _run_ff(cut_cmd)
        src_for_measure = temp_cut

    try:
        if not enable_master:
            _run_ff(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(src_for_measure),
                    "-vn",
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    "-c:a",
                    "pcm_s16le",
                    str(clean_wav_dest),
                ]
            )
            stats = measure_loudness(clean_wav_dest, target_lufs) or {}
            dur = probe_audio_duration(clean_wav_dest)
            return {
                "input_lufs": round(_safe_float(stats.get("input_i"), -14.0), 2),
                "output_lufs": round(_safe_float(stats.get("input_i"), -14.0), 2),
                "true_peak": round(_safe_float(stats.get("input_tp"), -1.0), 2),
                "duration": round(dur, 3),
                "two_pass": False,
            }

        # Lượt 1: Đo 5 thông số loudness
        measured = measure_loudness(src_for_measure, target_lufs=target_lufs)
        valid_two_pass = False
        if measured:
            in_i = _safe_float(measured.get("input_i"), -99.0)
            if -70.0 < in_i < 0.0:
                valid_two_pass = True

        if valid_two_pass and measured:
            af_pass2 = (
                f"loudnorm=I={target_lufs}:TP=-1.0:LRA=11:"
                f"measured_I={measured['input_i']}:"
                f"measured_TP={measured['input_tp']}:"
                f"measured_LRA={measured['input_lra']}:"
                f"measured_thresh={measured['input_thresh']}:"
                f"offset={measured['target_offset']}:"
                f"linear=true:print_format=json"
            )
            proc2 = _run_ff(
                [
                    "ffmpeg",
                    "-y",
                    "-hide_banner",
                    "-i",
                    str(src_for_measure),
                    "-vn",
                    "-af",
                    af_pass2,
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    "-c:a",
                    "pcm_s16le",
                    str(clean_wav_dest),
                ]
            )
            out_stats = _parse_loudnorm_json(proc2.stderr.decode("utf-8", errors="replace")) or {}
            input_lufs = _safe_float(measured.get("input_i"), -14.0)
            output_lufs = _safe_float(out_stats.get("output_i"), target_lufs)
            true_peak = _safe_float(out_stats.get("output_tp"), -1.0)
        else:
            # Fallback 1 lượt nếu file quá ngắn không đo được JSON hợp lệ
            _run_ff(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(src_for_measure),
                    "-vn",
                    "-af",
                    f"loudnorm=I={target_lufs}:TP=-1.0:LRA=11",
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    "-c:a",
                    "pcm_s16le",
                    str(clean_wav_dest),
                ]
            )
            post = measure_loudness(clean_wav_dest, target_lufs) or {}
            input_lufs = _safe_float((measured or {}).get("input_i"), -14.0)
            output_lufs = _safe_float(post.get("input_i"), target_lufs)
            true_peak = _safe_float(post.get("input_tp"), -1.0)

        dur = probe_audio_duration(clean_wav_dest)
        return {
            "input_lufs": round(input_lufs, 2),
            "output_lufs": round(output_lufs, 2),
            "true_peak": round(true_peak, 2),
            "duration": round(dur, 3),
            "two_pass": valid_two_pass,
        }
    finally:
        if temp_cut is not None and temp_cut.exists():
            try:
                temp_cut.unlink()
            except OSError:
                pass


def resolve_ambient_type(ambient_type: str, preset: str) -> str:
    amb = (ambient_type or "auto").strip().lower()
    if amb == "auto":
        return AMBIENT_BY_PRESET.get(preset, "rain")
    if amb in ("rain", "vinyl", "waves", "none"):
        return amb
    return "none"


def remaster_from_clean(
    clean_wav: Path,
    output_mp3: Path,
    preset: str = "rainy-night",
    ambient_type: str = "auto",
    ambient_volume: float = 0.12,
    fade_in: float = 0.8,
    fade_out: float = 2.2,
    input_lufs: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Bước B: Đọc `audio_clean.wav`, trộn âm nền không gian (với `normalize=0`),
    khóa đỉnh sóng `-1.0 dBTP` (`alimiter=limit=0.891:attack=5:release=50`),
    áp `afade` `curve=qsin` đầu/cuối và xuất `audio.mp3` (48000 Hz, Stereo, 256k).
    """
    if not clean_wav.exists():
        raise FileNotFoundError(f"Không tìm thấy audio_clean.wav tại {clean_wav}")

    ensure_ambience_files()
    output_mp3.parent.mkdir(parents=True, exist_ok=True)

    duration = probe_audio_duration(clean_wav)
    if duration <= 0.1:
        raise RuntimeError("audio_clean.wav có độ dài không hợp lệ.")

    # Giới hạn tổng fade_in + fade_out <= 40% thời lượng bài
    fi = max(0.0, float(fade_in))
    fo = max(0.0, float(fade_out))
    max_total_fade = duration * 0.40
    if fi + fo > max_total_fade and (fi + fo) > 0:
        ratio = max_total_fade / (fi + fo)
        fi = round(fi * ratio, 3)
        fo = round(fo * ratio, 3)

    resolved_amb = resolve_ambient_type(ambient_type, preset)
    amb_vol = round(min(0.35, max(0.0, float(ambient_volume))), 3)
    amb_file = AMBIENCE_DIR / f"{resolved_amb}.mp3" if resolved_amb != "none" else None
    use_amb = bool(amb_file and amb_file.exists() and amb_vol > 0.001)

    fade_parts = []
    if fi > 0.02:
        fade_parts.append(f"afade=t=in:st=0:d={fi:.3f}:curve=qsin")
    if fo > 0.02:
        fade_out_st = max(0.0, duration - fo)
        fade_parts.append(f"afade=t=out:st={fade_out_st:.3f}:d={fo:.3f}:curve=qsin")
    fade_chain = ",".join(fade_parts)

    if use_amb and amb_file is not None:
        # Lặp mượt âm nền, cắt khớp độ dài bài, lọc sạch 140Hz-7200Hz, trộn normalize=0,
        # khóa cứng đỉnh sóng -1.0 dBTP (0.891), rồi áp fade tổng thể.
        post_chain = "alimiter=limit=0.891:attack=5:release=50"
        if fade_chain:
            post_chain = f"{post_chain},{fade_chain}"
        filter_complex = (
            f"[1:a]atrim=0:{duration:.4f},asetpts=PTS-STARTPTS,"
            f"highpass=f=140,lowpass=f=7200,volume={amb_vol:.3f}[amb];"
            f"[0:a][amb]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
            f"{post_chain}[out]"
        )
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(clean_wav),
            "-stream_loop",
            "-1",
            "-i",
            str(amb_file),
            "-filter_complex",
            filter_complex,
            "-map",
            "[out]",
            "-t",
            f"{duration:.4f}",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "256k",
            str(output_mp3),
        ]
    else:
        af = "alimiter=limit=0.891:attack=5:release=50"
        if fade_chain:
            af = f"{af},{fade_chain}"
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(clean_wav),
            "-af",
            af,
            "-t",
            f"{duration:.4f}",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "256k",
            str(output_mp3),
        ]

    _run_ff(cmd)

    # Đo lại LUFS & True Peak thực tế của audio.mp3 thành phẩm
    post_stats = measure_loudness(output_mp3) or {}
    out_dur = probe_audio_duration(output_mp3) or duration

    return {
        "input_lufs": round(_safe_float(input_lufs, _safe_float(post_stats.get("input_i"), -14.0)), 2),
        "output_lufs": round(_safe_float(post_stats.get("input_i"), -14.0), 2),
        "true_peak": round(_safe_float(post_stats.get("input_tp"), -1.0), 2),
        "duration": round(out_dur, 3),
        "clean_duration": round(duration, 3),
        "fade_in": round(fi, 2),
        "fade_out": round(fo, 2),
        "ambient_type": resolved_amb if use_amb else "none",
        "ambient_volume": amb_vol if use_amb else 0.0,
    }
