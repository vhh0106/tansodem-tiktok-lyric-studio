import React, { useMemo } from "react";
import {
  AbsoluteFill,
  Audio,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { AmbientOverlay } from "./components/AmbientOverlay";
import { ChannelWatermark } from "./components/ChannelWatermark";
import { ChillAudioVisualizer } from "./components/ChillAudioVisualizer";
import { ChillOutro } from "./components/ChillOutro";
import { ChillWordLyric } from "./components/ChillWordLyric";
import { CodeLyricScene } from "./components/CodeLyricScene";
import { KenBurnsBackground } from "./components/KenBurnsBackground";
import { ensureVietnameseFontsLoaded } from "./fonts";
import { getPreset } from "./presets";
import { CurrentJob } from "./types";

export const TikTokLyricVideo: React.FC<CurrentJob> = (job) => {
  ensureVietnameseFontsLoaded();

  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const timeSec = frame / fps;
  const totalSec = durationInFrames / fps;
  const preset = useMemo(() => getPreset(job.preset || "rainy-night"), [job.preset]);

  const ambientFx = job.ambient_fx || preset.defaultAmbientFx;
  const showOutro = job.show_outro !== false && (job.outro_duration || 0) > 0;
  const outroDuration = showOutro ? Math.min(3.5, Math.max(1.5, Number(job.outro_duration || 2.2))) : 0;

  // Fade-in tổng thể đầu video & fade-out nhẹ cuối video (khi không có Outro)
  const fadeInEnd = Math.max(1, Math.round(fps * 0.45));
  const fadeOutStart = Math.max(
    0,
    Math.min(durationInFrames - 1, durationInFrames - Math.round(fps * 0.55))
  );
  const masterFade = showOutro
    ? interpolate(frame, [0, fadeInEnd], [0, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      })
    : Math.min(
        interpolate(frame, [0, fadeInEnd], [0, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        }),
        interpolate(frame, [fadeOutStart, Math.max(fadeOutStart + 1, durationInFrames)], [1, 0], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        })
      );

  // Chống đè chữ: khi bật Outro, giảm mượt mainContentOpacity (tiêu đề + nhãn Series + ChillWordLyric)
  // từ 1 -> 0 trong 0.45s trước khi Outro hiện rõ 0.15s
  let mainContentOpacity = 1;
  if (showOutro && totalSec > outroDuration + 0.6) {
    const outroStart = totalSec - outroDuration;
    const fadeStart = Math.max(0.5, outroStart - 0.30);
    const fadeEnd = fadeStart + 0.45;
    mainContentOpacity = interpolate(timeSec, [fadeStart, fadeEnd], [1, 0], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
  }

  const eqBars = [0, 1, 2].map((idx) => {
    const wave = 0.35 + 0.65 * Math.abs(Math.sin(timeSec * (3.2 + idx * 0.9) + idx * 1.4));
    return 6 + wave * 12;
  });

  const showWatermark = job.show_watermark !== false;
  const watermarkPos = job.watermark_position || "bottom-safe";
  const channelHandle = (job.channel_handle || "@tansodem.fm").trim();
  const logoPublicPath = job.has_logo && job.logoPublicPath ? job.logoPublicPath : "";
  const seriesBadge = job.show_series_badge !== false ? (job.series_badge || "").trim() : "";

  const isCodeMode = job.lyric_mode === "code-editor";
  const videoCaption =
    job.show_video_caption !== false ? String(job.video_caption || "").trim() : "";

  // Hiệu ứng xuất hiện nhẹ nhàng cho Caption trên video (0.2s -> 0.85s)
  const captionEnter = interpolate(timeSec, [0.2, 0.85], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const captionY = interpolate(captionEnter, [0, 1], [10, 0]);

  // Nếu Watermark ở bottom-safe (cách đáy 356px), đẩy nhẹ vùng visualizer lên 420px cho thoáng mắt
  const bottomSafePad = showWatermark && watermarkPos === "bottom-safe" ? 420 : 380;

  return (
    <AbsoluteFill style={{ backgroundColor: "#05070B", overflow: "hidden" }}>
      {/* 1. Nền điện ảnh (Ken Burns ảnh / Video loop / Gradient động) */}
      <KenBurnsBackground
        bgType={job.bg_type || "gradient"}
        bgPublicPath={job.bgPublicPath || ""}
        bgDurationSec={job.bgDurationSec || 0}
        durationSec={job.durationSec || 5}
        kenBurns={job.ken_burns || "zoom-in"}
        bgStartOffset={job.bg_start_offset || 0}
        bgFlipX={Boolean(job.bg_flip_x)}
        preset={preset}
      />

      {/* 2. Âm thanh chính (đã master -14 LUFS + trộn âm nền + fade) */}
      {job.audioPublicPath ? <Audio src={staticFile(job.audioPublicPath)} /> : null}

      {/* 3. Hiệu ứng khí quyển tối ưu (mưa / bokeh radial-gradient / grain.png tĩnh) */}
      {!isCodeMode ? (
        <AmbientOverlay fx={ambientFx} preset={preset} isDraft={Boolean(job.is_draft)} />
      ) : null}

      {/* 4A. Chế độ Viết Code 3D (Coder IT Style) */}
      {isCodeMode ? (
        <AbsoluteFill style={{ opacity: masterFade }}>
          <CodeLyricScene
            songTitle={job.songTitle || ""}
            artist={job.artist || ""}
            seriesBadge={seriesBadge}
            videoCaption={videoCaption}
            lyrics={job.lyrics || []}
            audioPublicPath={job.audioPublicPath || ""}
            preset={preset}
            mainContentOpacity={mainContentOpacity}
            isDraft={Boolean(job.is_draft)}
          />
          <div
            style={{
              position: "absolute",
              left: 72,
              right: 150,
              bottom: bottomSafePad,
            }}
          >
            <ChillAudioVisualizer
              audioPublicPath={job.audioPublicPath || ""}
              showVisualizer={job.show_visualizer !== false}
              durationSec={job.durationSec || 5}
              preset={preset}
            />
          </div>
        </AbsoluteFill>
      ) : (
        /* 4B. Safe Zone chuẩn TikTok (Word-Glow / Line-Fade) */
        <AbsoluteFill
          style={{
            paddingTop: 192,
            paddingRight: 150,
            paddingBottom: bottomSafePad,
            paddingLeft: 72,
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
            alignItems: "flex-start",
            opacity: masterFade,
          }}
        >
          {/* Header: Nhãn Series + Tên bài hát & Ca sĩ + Caption tâm trạng trên video */}
          <div
            style={{
              width: "100%",
              minHeight: 96,
              display: "flex",
              flexDirection: "column",
              justifyContent: "flex-start",
              gap: 12,
              opacity: mainContentOpacity,
              willChange: "opacity",
            }}
          >
            {seriesBadge ? (
              <div
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  width: "fit-content",
                  padding: "5px 14px",
                  borderRadius: 999,
                  backgroundColor: "rgba(255, 255, 255, 0.08)",
                  border: "1px solid rgba(255, 255, 255, 0.18)",
                  fontFamily: preset.uiFontFamily,
                  fontSize: 18,
                  fontWeight: 600,
                  letterSpacing: "3px",
                  textTransform: "uppercase",
                  color: preset.accentColor,
                  opacity: 0.92,
                  textShadow: "0 2px 10px rgba(0, 0, 0, 0.75)",
                }}
              >
                {seriesBadge}
              </div>
            ) : null}

            {job.showMetadata && (job.songTitle || job.artist) ? (
              <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
                <div
                  style={{
                    display: "flex",
                    alignItems: "flex-end",
                    gap: 4,
                    height: 26,
                    paddingBottom: 2,
                  }}
                >
                  {eqBars.map((h, i) => (
                    <div
                      key={i}
                      style={{
                        width: 3.5,
                        height: Number((h * 1.15).toFixed(2)),
                        borderRadius: 99,
                        backgroundColor: preset.accentColor,
                        boxShadow: preset.progressGlow,
                        opacity: 0.92,
                      }}
                    />
                  ))}
                </div>

                <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
                  {job.songTitle ? (
                    <div
                      style={{
                        fontFamily: preset.uiFontFamily,
                        fontSize: 32,
                        fontWeight: 600,
                        letterSpacing: "0.015em",
                        color: preset.metaTitleColor,
                        textShadow: "0 3px 16px rgba(0, 0, 0, 0.85)",
                        textWrap: "balance",
                      }}
                    >
                      {job.songTitle}
                    </div>
                  ) : null}
                  {job.artist ? (
                    <div
                      style={{
                        fontFamily: preset.artistFontFamily,
                        fontStyle: preset.artistFontStyle,
                        fontSize: preset.artistFontStyle === "italic" ? 26 : 23,
                        fontWeight: 400,
                        letterSpacing: "0.025em",
                        color: preset.metaArtistColor,
                        textShadow: "0 2px 14px rgba(0, 0, 0, 0.82)",
                      }}
                    >
                      {job.artist}
                    </div>
                  ) : null}
                </div>
              </div>
            ) : null}

            {/* Caption tâm trạng liên quan đến bài hát hiển thị trực tiếp trên video */}
            {videoCaption ? (
              <div
                style={{
                  marginTop: 14,
                  maxWidth: 830,
                  padding: "14px 20px",
                  borderRadius: 14,
                  backgroundColor: "rgba(8, 12, 22, 0.44)",
                  border: "1px solid rgba(255, 255, 255, 0.13)",
                  borderLeft: `3.5px solid ${preset.accentColor}`,
                  boxShadow: "0 8px 26px rgba(0, 0, 0, 0.38)",
                  opacity: captionEnter,
                  transform: `translateY(${captionY.toFixed(2)}px)`,
                }}
              >
                <div
                  style={{
                    fontFamily: preset.uiFontFamily,
                    fontSize: 27,
                    fontWeight: 400,
                    lineHeight: 1.48,
                    letterSpacing: "0.01em",
                    color: "rgba(248, 250, 252, 0.94)",
                    textShadow: "0 2px 12px rgba(0, 0, 0, 0.78)",
                    textWrap: "balance",
                  }}
                >
                  “{videoCaption}”
                </div>
              </div>
            ) : null}
          </div>

          {/* Giữa Safe Zone: Lời bài hát nhỏ gọn hơn, thoáng mắt */}
          <div style={{ width: "100%", opacity: mainContentOpacity, willChange: "opacity" }}>
            <ChillWordLyric
              lyrics={job.lyrics || []}
              mode={job.lyric_mode || "word-glow"}
              preset={preset}
            />
          </div>

          {/* Đáy Safe Zone: Sóng nhạc đối xứng + Thanh tiến trình mảnh (vẫn giữ dịu theo fade_out) */}
          <ChillAudioVisualizer
            audioPublicPath={job.audioPublicPath || ""}
            showVisualizer={job.show_visualizer !== false}
            durationSec={job.durationSec || 5}
            preset={preset}
          />
        </AbsoluteFill>
      )}

      {/* 5. Watermark thương hiệu kênh (tự mờ về 0 khi Outro bắt đầu) */}
      <ChannelWatermark
        channelHandle={channelHandle}
        showWatermark={showWatermark}
        position={watermarkPos}
        opacity={job.watermark_opacity ?? 0.38}
        logoPublicPath={logoPublicPath}
        showOutro={showOutro}
        outroDuration={outroDuration}
      />

      {/* 6. Màn hình kết Outro CTA */}
      <ChillOutro
        showOutro={showOutro}
        outroDuration={outroDuration}
        outroText={job.outro_text || "Ghé lại Tần Số Đêm mỗi tối 22h nhé."}
        channelHandle={channelHandle}
        presetId={preset.id}
        logoPublicPath={logoPublicPath}
      />
    </AbsoluteFill>
  );
};
