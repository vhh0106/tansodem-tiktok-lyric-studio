#!/usr/bin/env python3
"""
web/server.py
-------------
Backend FastAPI Studio Pro cho kênh Tần Số Đêm (@tansodem.fm):
- Chạy tại http://127.0.0.1:8000 (tự nhảy sang 8001 nếu bận).
- Quản lý Hàng đợi sản xuất hàng loạt (Batch Queue) + SSE thời gian thực (`/api/queue/events`).
- Tiện ích tức thì: `/api/remaster-audio`, `/api/fetch-bg`, `/api/render-cover`,
  `/api/reroll-comment`, `/api/brand/apply-all`, `/api/hw/detect`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel

WEB_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = WEB_DIR.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
for p in (str(WEB_DIR), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

if os.name == "nt" and not getattr(subprocess.Popen, "_tansodem_no_window_patched", False):
    _CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    _orig_popen_init = subprocess.Popen.__init__

    def _silent_popen_init(self, *args, **kwargs):
        kwargs["creationflags"] = int(kwargs.get("creationflags", 0) or 0) | _CREATE_NO_WINDOW
        return _orig_popen_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _silent_popen_init  # type: ignore[method-assign]
    subprocess.Popen._tansodem_no_window_patched = True  # type: ignore[attr-defined]

from audio_downloader import search_tracks, update_ytdlp_package  # noqa: E402
from brand_config import DEFAULT_OUTRO_BY_PRESET, SERIES_CONFIG, has_brand_logo  # noqa: E402
from hw_profile import detect_hardware_profile  # noqa: E402
from prepare import JOBS_DIR, OUTPUT_DIR, REMOTION_DIR  # noqa: E402
from queue_manager import QueueManager  # noqa: E402
from schedule_matcher import (  # noqa: E402
    export_schedule_csv,
    generate_next_cycle,
    get_slot_by_day,
    update_slot_by_day,
)
from state_manager import (  # noqa: E402
    get_all_series_counters,
    get_brand_settings,
    update_brand_settings,
)

load_dotenv(PROJECT_ROOT / ".env", encoding="utf-8")

STATIC_DIR = WEB_DIR / "static"

app = FastAPI(title="Tần Số Đêm — TikTok Lyric Studio Pro", version="3.0.0")
qm = QueueManager()


def _npx_executable() -> str:
    if platform.system().lower().startswith("win"):
        return shutil.which("npx.cmd") or shutil.which("npx") or "npx.cmd"
    return shutil.which("npx") or "npx"


class ReorderPayload(BaseModel):
    job_ids: List[str]


class AnalyzeAllPayload(BaseModel):
    job_ids: Optional[List[str]] = None


class RenderAllPayload(BaseModel):
    job_ids: Optional[List[str]] = None
    quality: str = "final"  # final | draft
    concurrency: Optional[int] = None
    eco_mode: bool = False
    hw_accel: str = "auto"
    force_rebundle: bool = False


class RemasterAudioPayload(BaseModel):
    job_id: str
    ambient_type: Optional[str] = None
    ambient_volume: Optional[float] = None
    fade_in: Optional[float] = None
    fade_out: Optional[float] = None


class FetchBgPayload(BaseModel):
    job_id: str
    bg_source: str = "auto"
    preset: Optional[str] = None


class JobIdPayload(BaseModel):
    job_id: str


class BrandApplyPayload(BaseModel):
    channel_handle: Optional[str] = None
    show_watermark: Optional[bool] = None
    watermark_position: Optional[str] = None
    watermark_opacity: Optional[float] = None
    show_outro: Optional[bool] = None
    outro_duration: Optional[float] = None
    outro_text: Optional[str] = None


@app.get("/", response_class=HTMLResponse)
def index_page() -> HTMLResponse:
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy web/static/index.html")
    return HTMLResponse(index_file.read_text(encoding="utf-8"))


@app.get("/api/health")
def health_check() -> Dict[str, Any]:
    return {"status": "ok", "version": "3.0.0"}


@app.get("/api/bootstrap")
def api_bootstrap() -> Dict[str, Any]:
    """Trả toàn bộ cấu hình ban đầu: Series, Brand, Counters, Hardware Profile, Env flags và Hàng đợi."""
    hw = detect_hardware_profile(force=False, run_smoke_test=False)
    return {
        "series_config": SERIES_CONFIG,
        "series_counters": get_all_series_counters(),
        "brand_settings": get_brand_settings(),
        "default_outro_by_preset": DEFAULT_OUTRO_BY_PRESET,
        "has_logo": has_brand_logo(),
        "hw_profile": hw,
        "queue": qm.get_snapshot(),
        "env": {
            "has_gemini": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
            "has_unsplash": bool(os.environ.get("UNSPLASH_ACCESS_KEY", "").strip()),
            "has_pixabay": bool(os.environ.get("PIXABAY_API_KEY", "").strip()),
            "bg_source": os.environ.get("BG_SOURCE", "auto"),
        },
    }


# --- Batch Queue Endpoints ---

@app.post("/api/queue/upload")
async def api_queue_upload(
    files: List[UploadFile] = File(...),
    config_json: str = Form("{}"),
    auto_match_schedule: str = Form("true"),
) -> Dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất 1 file nhạc hoặc video.")
    try:
        cfg = json.loads(config_json) if config_json.strip() else {}
    except Exception:
        cfg = {}

    saved: List[tuple[str, bytes]] = []
    for uf in files:
        saved.append((uf.filename or "upload.bin", await uf.read()))

    auto_match = auto_match_schedule.strip().lower() not in {"false", "0", "no", "off"}
    try:
        created = qm.add_uploaded_files(saved, default_config=cfg, auto_match_schedule=auto_match)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {"ok": True, "created": created, "queue": qm.get_snapshot()}


# --- Launch Schedule 15 Days Endpoints ---

class ScheduleExtendPayload(BaseModel):
    num_cycles: int = 1


@app.get("/api/schedule")
def api_get_schedule() -> Dict[str, Any]:
    return qm.get_schedule_with_status()


@app.put("/api/schedule/{day}")
def api_update_schedule_slot(day: int, updates: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        slot = update_slot_by_day(day, updates)
        return {"ok": True, "slot": slot, "schedule": qm.get_schedule_with_status()}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/schedule/match-queue")
def api_schedule_match_queue() -> Dict[str, Any]:
    res = qm.match_queue_to_schedule()
    return {"ok": True, **res, "schedule": qm.get_schedule_with_status()}


@app.post("/api/schedule/upload-slot/{day}")
async def api_schedule_upload_slot(
    day: int,
    files: List[UploadFile] = File(...),
) -> Dict[str, Any]:
    slot = get_slot_by_day(day)
    if slot is None:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy suất Ngày {day} trong lịch.")
    if not files:
        raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất 1 file nhạc (.mp3/.wav).")

    saved: List[tuple[str, bytes]] = []
    for uf in files:
        saved.append((uf.filename or "upload.bin", await uf.read()))

    try:
        created = qm.add_uploaded_files(saved, default_config={}, auto_match_schedule=False, forced_slot=slot)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "ok": True,
        "created": created,
        "queue": qm.get_snapshot(),
        "schedule": qm.get_schedule_with_status(),
    }


@app.post("/api/schedule/extend")
def api_schedule_extend(body: Optional[ScheduleExtendPayload] = None) -> Dict[str, Any]:
    num_cycles = max(1, min(10, int((body.num_cycles if body else 1) or 1)))
    added = generate_next_cycle(num_cycles=num_cycles, save=True)
    return {"ok": True, "added": added, "schedule": qm.get_schedule_with_status()}


@app.get("/api/schedule/export-csv")
def api_schedule_export_csv() -> FileResponse:
    snap = qm.get_snapshot()
    csv_path = export_schedule_csv(
        queue_items=snap.get("items", []),
        output_path=OUTPUT_DIR / "LICH_DANG_30_NGAY.csv",
    )
    return FileResponse(
        csv_path,
        filename=csv_path.name,
        media_type="text/csv; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


# --- Audio Downloader Endpoints (TikTok / YouTube / SoundCloud) ---

class DownloadUrlsPayload(BaseModel):
    urls_text: str = ""
    urls: Optional[List[str]] = None
    auto_match_schedule: bool = True
    auto_analyze: bool = False


class ScheduleSearchPayload(BaseModel):
    custom_query: str = ""
    limit: int = 5


class ScheduleDownloadSlotPayload(BaseModel):
    url: str


@app.post("/api/download/urls")
def api_download_urls(body: DownloadUrlsPayload) -> Dict[str, Any]:
    url_list: List[str] = []
    if body.urls:
        url_list.extend([u.strip() for u in body.urls if u and u.strip()])
    if body.urls_text:
        for line in body.urls_text.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                url_list.append(line)

    if not url_list:
        raise HTTPException(status_code=400, detail="Vui lòng dán ít nhất 1 link TikTok, YouTube hoặc SoundCloud.")

    try:
        res = qm.start_download_urls(
            urls=url_list,
            auto_match_schedule=body.auto_match_schedule,
            auto_analyze=body.auto_analyze,
        )
        return {"ok": True, **res, "queue": qm.get_snapshot()}
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/schedule/search/{day}")
async def api_schedule_search_day(day: int, body: Optional[ScheduleSearchPayload] = None) -> Dict[str, Any]:
    slot = get_slot_by_day(day)
    if slot is None:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy suất Ngày {day}.")

    b = body or ScheduleSearchPayload()
    query = b.custom_query.strip()
    if not query:
        title = str(slot.get("title") or "").strip()
        artist = str(slot.get("artist") or "").strip()
        query = f"{title} {artist}".strip()

    try:
        results = await asyncio.to_thread(
            search_tracks,
            query,
            limit=max(1, min(5, int(b.limit or 5))),
            preset=slot.get("preset"),
        )
        return {"ok": True, "day": day, "query": query, "results": results}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Tìm kiếm thất bại: {exc}") from exc


@app.post("/api/schedule/download-slot/{day}")
async def api_schedule_download_slot(day: int, body: ScheduleDownloadSlotPayload) -> Dict[str, Any]:
    try:
        res = await asyncio.to_thread(qm.download_to_schedule_slot, day, body.url)
        return {"ok": True, **res}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Tải nhạc vào Ngày {day} thất bại: {exc}") from exc


# --- Telegram Bot Notifier Endpoints ---

class TelegramTogglePayload(BaseModel):
    enabled: bool


@app.get("/api/telegram/status")
def api_telegram_status() -> Dict[str, Any]:
    from telegram_notifier import get_telegram_config

    cfg = get_telegram_config()
    return {
        "configured": bool(cfg["configured"]),
        "has_token": bool(cfg["has_token"]),
        "has_chat_id": bool(cfg["has_chat_id"]),
        "auto_send_telegram": bool(cfg["auto_send_telegram"]),
    }


@app.post("/api/telegram/toggle")
def api_telegram_toggle(body: TelegramTogglePayload) -> Dict[str, Any]:
    updated = update_brand_settings({"auto_send_telegram": bool(body.enabled)})
    return {
        "ok": True,
        "auto_send_telegram": bool(updated.get("auto_send_telegram", True)),
    }


@app.post("/api/telegram/test")
async def api_telegram_test() -> Dict[str, Any]:
    from telegram_notifier import test_connection

    res = await asyncio.to_thread(test_connection)
    if res.get("ok"):
        bot_u = res.get("bot_username") or "bot"
        return {
            "ok": True,
            "bot_username": bot_u,
            "message": f"Kết nối thành công! Bot @{bot_u} đã gửi tin nhắn thử tới Telegram.",
        }
    return {
        "ok": False,
        "bot_username": "",
        "error": res.get("error") or "Không thể kết nối Telegram Bot.",
    }


@app.post("/api/queue/{job_id}/send-telegram")
def api_queue_send_telegram(job_id: str) -> Dict[str, Any]:
    from telegram_notifier import is_telegram_configured

    if not is_telegram_configured():
        raise HTTPException(
            status_code=400,
            detail="Chưa cấu hình TELEGRAM_BOT_TOKEN và TELEGRAM_CHAT_ID trong file .env.",
        )
    try:
        res = qm.send_job_to_telegram_async(job_id)
        return {"ok": True, **res, "queue": qm.get_snapshot()}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class RealignLyricsPayload(BaseModel):
    lyrics_text: str


@app.post("/api/queue/{job_id}/realign-lyrics")
async def api_queue_realign_lyrics(job_id: str, body: RealignLyricsPayload) -> Dict[str, Any]:
    try:
        res = await asyncio.to_thread(qm.realign_job_lyrics, job_id, body.lyrics_text)
        return {"ok": True, **res}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Căn khớp lại lời thất bại: {exc}") from exc


class RetrimAudioPayload(BaseModel):
    start_sec: float
    end_sec: Optional[float] = None
    duration_sec: Optional[float] = None
    realign_lyrics: bool = True


@app.get("/api/jobs/{job_id}/raw-audio")
def api_job_raw_audio(job_id: str) -> FileResponse:
    try:
        raw_path = qm.get_raw_audio_path(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(raw_path, headers={"Cache-Control": "no-store"})


@app.post("/api/queue/{job_id}/retrim")
async def api_queue_retrim(job_id: str, body: RetrimAudioPayload) -> Dict[str, Any]:
    try:
        res = await asyncio.to_thread(
            qm.retrim_job_audio,
            job_id,
            body.start_sec,
            body.end_sec,
            body.duration_sec,
            body.realign_lyrics,
        )
        return {"ok": True, **res}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Cắt lại đoạn nhạc thất bại: {exc}") from exc


@app.post("/api/downloader/update-ytdlp")
async def api_update_ytdlp() -> Dict[str, Any]:
    res = await asyncio.to_thread(update_ytdlp_package)
    if not res["ok"]:
        raise HTTPException(status_code=500, detail=f"Cập nhật yt-dlp thất bại:\n{res['output']}")
    return res


@app.get("/api/queue")
def api_queue_list() -> Dict[str, Any]:
    snap = qm.get_snapshot()
    snap["series_counters"] = get_all_series_counters()
    return snap


@app.get("/api/queue/events")
async def api_queue_events() -> StreamingResponse:
    """SSE đẩy tiến độ hàng đợi & render thời gian thực về trình duyệt."""
    async def event_stream():
        last_ver = -1
        while True:
            snap = await asyncio.to_thread(qm.wait_for_update, last_ver, 12.0)
            if snap["version"] != last_ver:
                last_ver = snap["version"]
                snap["series_counters"] = get_all_series_counters()
                yield f"data: {json.dumps(snap, ensure_ascii=False)}\n\n"
            else:
                yield ": keep-alive\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/queue/{job_id}")
def api_queue_get_job(job_id: str) -> Dict[str, Any]:
    try:
        return qm.get_job_detail(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.patch("/api/queue/{job_id}")
def api_queue_patch_job(job_id: str, updates: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        res = qm.update_job(job_id, updates)
        return {"ok": True, **res}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/queue/{job_id}")
def api_queue_delete_job(job_id: str) -> Dict[str, Any]:
    try:
        qm.delete_job(job_id)
        return {"ok": True, "queue": qm.get_snapshot()}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/queue/reorder")
def api_queue_reorder(body: ReorderPayload) -> Dict[str, Any]:
    items = qm.reorder_jobs(body.job_ids)
    return {"ok": True, "items": items}


@app.post("/api/queue/clear-done")
def api_queue_clear_done() -> Dict[str, Any]:
    removed = qm.clear_done()
    return {"ok": True, "removed": removed, "queue": qm.get_snapshot()}


@app.post("/api/queue/apply-grid-rotation")
def api_queue_grid_rotation() -> Dict[str, Any]:
    items = qm.apply_grid_rotation()
    return {"ok": True, "items": items}


@app.post("/api/queue/analyze-all")
def api_queue_analyze_all(body: Optional[AnalyzeAllPayload] = None) -> Dict[str, Any]:
    job_ids = body.job_ids if body else None
    started = qm.start_analyze(job_ids=job_ids)
    return {"ok": True, "started": started, "queue": qm.get_snapshot()}


@app.post("/api/queue/render-all")
def api_queue_render_all(body: Optional[RenderAllPayload] = None) -> Dict[str, Any]:
    b = body or RenderAllPayload()
    queued = qm.start_render(
        job_ids=b.job_ids,
        quality=b.quality,
        concurrency=b.concurrency,
        eco_mode=b.eco_mode,
        hw_accel=b.hw_accel,
        force_rebundle=b.force_rebundle,
    )
    return {"ok": True, "queued": queued, "queue": qm.get_snapshot()}


@app.post("/api/queue/stop-render")
def api_queue_stop_render() -> Dict[str, Any]:
    qm.request_stop_render()
    return {"ok": True}


# --- Tiện ích tức thì theo job_id ---

@app.post("/api/remaster-audio")
async def api_remaster_audio(body: RemasterAudioPayload) -> Dict[str, Any]:
    try:
        res = await asyncio.to_thread(
            qm.remaster_job_audio,
            body.job_id,
            body.ambient_type,
            body.ambient_volume,
            body.fade_in,
            body.fade_out,
        )
        return {"ok": True, **res}
    except (KeyError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/fetch-bg")
async def api_fetch_bg(body: FetchBgPayload) -> Dict[str, Any]:
    try:
        res = await asyncio.to_thread(qm.refresh_job_bg, body.job_id, body.bg_source, body.preset, None)
        return {"ok": True, **res}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/upload-bg")
async def api_upload_bg(job_id: str = Form(...), file: UploadFile = File(...)) -> Dict[str, Any]:
    fname = Path(file.filename or "bg.jpg").name
    with tempfile.TemporaryDirectory(prefix="ui_bg_") as td:
        tmp = Path(td) / fname
        tmp.write_bytes(await file.read())
        try:
            res = await asyncio.to_thread(qm.refresh_job_bg, job_id, "upload", None, tmp)
            return {"ok": True, **res}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/render-cover")
async def api_render_cover(body: JobIdPayload) -> Dict[str, Any]:
    try:
        res = await asyncio.to_thread(qm.render_job_cover, body.job_id)
        return {"ok": True, **res}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/reroll-comment")
def api_reroll_comment(body: JobIdPayload) -> Dict[str, Any]:
    try:
        updated = qm.reroll_job_comment(body.job_id)
        return {"ok": True, "caption": updated}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/queue/{job_id}/regen-video-caption")
async def api_regen_video_caption(job_id: str) -> Dict[str, Any]:
    try:
        res = await asyncio.to_thread(qm.regenerate_video_caption, job_id)
        return {"ok": True, **res}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Tạo lại caption thất bại: {exc}") from exc


@app.post("/api/brand/apply-all")
def api_brand_apply_all(body: BrandApplyPayload) -> Dict[str, Any]:
    bs = update_brand_settings(body.model_dump(exclude_none=True))
    count = qm.apply_brand_to_pending_jobs(bs)
    return {"ok": True, "brand_settings": bs, "updated_jobs": count}


@app.post("/api/hw/detect")
async def api_hw_detect() -> Dict[str, Any]:
    prof = await asyncio.to_thread(detect_hardware_profile, True, True)
    return {"ok": True, "hw_profile": prof}


@app.post("/api/studio")
def api_launch_studio(body: Optional[JobIdPayload] = None) -> Dict[str, Any]:
    if body and body.job_id:
        try:
            qm.sync_job_for_studio(body.job_id)
        except Exception:
            pass
    npx = _npx_executable()
    subprocess.Popen(
        [npx, "remotion", "studio", "src/index.ts"],
        cwd=str(REMOTION_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return {"ok": True}


@app.post("/api/open-output")
def api_open_output() -> Dict[str, Any]:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    sys_name = platform.system().lower()
    try:
        if sys_name.startswith("win"):
            os.startfile(str(OUTPUT_DIR.resolve()))  # type: ignore[attr-defined]
        elif sys_name == "darwin":
            subprocess.Popen(["open", str(OUTPUT_DIR.resolve())])
        else:
            subprocess.Popen(["xdg-open", str(OUTPUT_DIR.resolve())])
    except Exception:
        pass
    return {"ok": True, "path": str(OUTPUT_DIR.resolve())}


# --- Static Media Serving ---

@app.get("/jobs/{job_id}/{filename:path}")
def serve_job_asset(job_id: str, filename: str) -> FileResponse:
    base = (JOBS_DIR / job_id).resolve()
    target = (base / filename).resolve()
    if not str(target).startswith(str(base)) or not target.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy tài nguyên job.")
    return FileResponse(target, headers={"Cache-Control": "no-store"})


@app.get("/output/{filename}")
def serve_output_file(filename: str, download: int = 0) -> FileResponse:
    safe_name = Path(filename).name
    target = (OUTPUT_DIR / safe_name).resolve()
    if not str(target).startswith(str(OUTPUT_DIR.resolve())) or not target.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy file thành phẩm.")
    if download:
        return FileResponse(target, filename=safe_name, media_type="application/octet-stream")
    return FileResponse(target, headers={"Cache-Control": "no-store"})


def _pick_port(preferred: int = 8000, fallback: int = 8001) -> int:
    for port in (preferred, fallback):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return fallback


def main() -> int:
    parser = argparse.ArgumentParser(description="Khởi chạy Studio Pro Web Dashboard — Tần Số Đêm")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--open-browser", action="store_true")
    args = parser.parse_args()

    port = _pick_port(args.port, args.port + 1)
    url = f"http://{args.host}:{port}"
    print("============================================================")
    print(f"  TẦN SỐ ĐÊM — STUDIO PRO DASHBOARD: {url}")
    print("============================================================")

    if args.open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    import uvicorn

    uvicorn.run(app, host=args.host, port=port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
