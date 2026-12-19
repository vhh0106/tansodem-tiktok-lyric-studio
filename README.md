# Tần Số Đêm (`@tansodem.fm`) — TikTok Chill Lyric Studio Pro

Hệ thống tạo video TikTok Lyric chủ đề nhạc Chill / Tâm trạng tự động toàn diện bằng **Python (FastAPI + `stable-ts` + `yt-dlp`) + FFmpeg + Remotion (TypeScript)**.

## Tính năng chính
- **2 chế độ hoạt động:** Giao diện Web Localhost (`http://127.0.0.1:8000`) & Chế độ chạy hàng loạt 1 chạm (CLI/Bat).
- **Tải nhạc trực tiếp:** Dán 1 hoặc nhiều link TikTok (`vt.tiktok.com`, `tiktok.com/.../video/...`), YouTube, SoundCloud để tải MP3 256kbps; hoặc tìm nhanh 3–5 bản phối khớp tên bài trong Lịch 15 ngày.
- **Chuẩn hóa phòng thu `-14 LUFS`:** 2-pass linear loudnorm (`audio_clean.wav`) trước khi chạy `stable-ts`, sau đó trộn âm nền không gian (`rain`, `vinyl`, `waves`), chặn đỉnh `-1.0 dBTP` và `afade` `qsin`.
- **Remotion Studio Pro (`1080×1920`, 30fps):** Hiệu ứng sáng từng từ (`word-glow`), sóng nhạc đối xứng (`@remotion/media-utils`), Watermark + Outro CTA đồng bộ logo `assets/brand/logo.png`, Ảnh bìa lưới 3 cột (`TikTokCover` 3:4), Pre-bundle + xuất nháp 720p.
- **Lịch phát sóng 15 ngày (Lưới 3 cột) & 5 Series:** Tự khớp tên file không dấu, sắp xếp theo ngày, xoay vòng 20 bình luận ghim, xuất `LICH_DANG_15_NGAY.csv` (`utf-8-sig`) cho Excel/Google Sheets.

## Cài đặt nhanh
```bash
# 1. Tạo môi trường ảo Python & cài thư viện
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. Cài thư viện Remotion
cd remotion && npm install && cd ..

# 3. (Tùy chọn) Cấu hình API keys
cp .env.example .env
```

## Khởi chạy 1 chạm
- **Mở Giao diện Web:** `./start_ui.sh` (macOS/Linux) hoặc nhấp đúp `MO_GIAO_DIEN.bat` (Windows).
- **Chạy hàng loạt CLI:** thả file vào `input/` rồi chạy `./run.sh` (hoặc `TAO_VIDEO.bat`), hỗ trợ `--use-launch-plan`, `--download-url`, `--urls-file`, `--quality draft`.
