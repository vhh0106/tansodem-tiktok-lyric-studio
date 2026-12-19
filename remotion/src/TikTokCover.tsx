import React from "react";
import { AbsoluteFill, Img, staticFile } from "remotion";
import { ensureVietnameseFontsLoaded } from "./fonts";
import { getPreset } from "./presets";
import { CurrentJob, PresetId } from "./types";

const COVER_ACCENT_BY_PRESET: Record<PresetId, string> = {
  "rainy-night": "#BAE6FD",
  "warm-sunset": "#FDE68A",
  "minimal-film": "#FAFAF9",
};

export const TikTokCover: React.FC<CurrentJob> = (job) => {
  ensureVietnameseFontsLoaded();

  const preset = getPreset(job.preset || "rainy-night");
  const accent = COVER_ACCENT_BY_PRESET[preset.id] || "#BAE6FD";
  const coverBg = job.coverBgPublicPath || (job.bg_type === "image" ? job.bgPublicPath : "");
  const songTitle = (job.songTitle || job.outputStem || "Tần Số Đêm").trim();
  const artist = (job.artist || "").trim();
  const seriesBadge = job.show_series_badge !== false ? (job.series_badge || "").trim() : "";
  const coverQuote = (job.cover_quote || "").trim();
  const channelHandle = (job.channel_handle || "@tansodem.fm").trim();
  const logoPublicPath = job.has_logo && job.logoPublicPath ? job.logoPublicPath : "";

  const titleFontSize = songTitle.length > 18 ? 68 : 84;
  const isMinimalFilm = preset.id === "minimal-film";

  return (
    <AbsoluteFill style={{ backgroundColor: "#06080D", overflow: "hidden" }}>
      {/* Nền tĩnh phóng 1.05 hoặc gradient tĩnh theo preset */}
      {coverBg ? (
        <AbsoluteFill style={{ overflow: "hidden" }}>
          <Img
            src={staticFile(coverBg)}
            style={{
              width: "100%",
              height: "100%",
              objectFit: "cover",
              transform: "scale(1.05)",
              filter: preset.videoFilter,
            }}
          />
        </AbsoluteFill>
      ) : (
        <AbsoluteFill
          style={{
            background: `linear-gradient(155deg, ${preset.gradientColors[0]} 0%, ${preset.gradientColors[1]} 52%, ${preset.gradientColors[2]} 100%)`,
          }}
        />
      )}

      {/* Lớp tối 50% + color tint + vignette mạnh để chữ bìa nổi bật khi thu nhỏ trên lưới 3 cột */}
      <AbsoluteFill style={{ backgroundColor: "rgba(5, 8, 16, 0.50)" }} />
      <AbsoluteFill style={{ backgroundColor: preset.tintColor, mixBlendMode: "soft-light" }} />
      <AbsoluteFill
        style={{
          background:
            "radial-gradient(ellipse at center, rgba(0,0,0,0.06) 32%, rgba(0, 0, 0, 0.78) 100%)",
        }}
      />

      {/* Khóa cứng Vùng An Toàn Lưới 3 Cột TikTok (3:4 chính giữa: top 320px, bottom 380px, left/right 90px) */}
      <div
        style={{
          position: "absolute",
          top: 320,
          bottom: 380,
          left: 90,
          right: 90,
          border: isMinimalFilm ? "1px solid rgba(255, 255, 255, 0.22)" : "none",
          borderRadius: isMinimalFilm ? 8 : 0,
          padding: isMinimalFilm ? "56px 52px" : "44px 36px",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          alignItems: "center",
          textAlign: "center",
          boxSizing: "border-box",
        }}
      >
        {/* Tầng trên: Logo nhỏ (nếu có) + series_badge + vạch nhấn 72px */}
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 18,
          }}
        >
          {logoPublicPath ? (
            <Img
              src={staticFile(logoPublicPath)}
              style={{
                width: 48,
                height: 48,
                objectFit: "contain",
                borderRadius: 10,
                opacity: 0.92,
              }}
            />
          ) : null}

          {seriesBadge ? (
            <div
              style={{
                fontFamily: "'Be Vietnam Pro', sans-serif",
                fontSize: 24,
                fontWeight: 500,
                letterSpacing: "4px",
                textTransform: "uppercase",
                color: accent,
                opacity: 0.92,
                textShadow: "0 2px 12px rgba(0, 0, 0, 0.7)",
              }}
            >
              {seriesBadge}
            </div>
          ) : (
            <div
              style={{
                fontFamily: "'Be Vietnam Pro', sans-serif",
                fontSize: 20,
                fontWeight: 400,
                letterSpacing: "4px",
                textTransform: "uppercase",
                color: accent,
                opacity: 0.75,
              }}
            >
              TẦN SỐ ĐÊM
            </div>
          )}

          <div
            style={{
              width: 72,
              height: 2,
              borderRadius: 99,
              backgroundColor: accent,
              opacity: 0.9,
              boxShadow: `0 0 12px ${accent}`,
            }}
          />
        </div>

        {/* Tầng giữa: Tên bài hát (Playfair Display 84px / 68px nếu > 18 ký tự, tối đa 2 dòng) + Ca sĩ (34px) */}
        <div
          style={{
            width: "100%",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 22,
          }}
        >
          <div
            style={{
              fontFamily: "'Playfair Display', 'Be Vietnam Pro', serif",
              fontSize: titleFontSize,
              fontWeight: 600,
              lineHeight: 1.22,
              color: "#FFFFFF",
              textWrap: "balance",
              textShadow: "0 6px 28px rgba(0, 0, 0, 0.82)",
              display: "-webkit-box",
              WebkitLineClamp: 2,
              WebkitBoxOrient: "vertical",
              overflow: "hidden",
              maxWidth: "100%",
            }}
          >
            {songTitle}
          </div>

          {artist ? (
            <div
              style={{
                fontFamily: "'Be Vietnam Pro', sans-serif",
                fontSize: 34,
                fontWeight: 400,
                letterSpacing: "0.04em",
                color: "rgba(241, 245, 249, 0.84)",
                textShadow: "0 2px 14px rgba(0, 0, 0, 0.75)",
              }}
            >
              {artist}
            </div>
          ) : null}
        </div>

        {/* Tầng dưới: cover_quote nghiêng (Cormorant Garamond 30px) + channel_handle (24px, opacity 0.55) */}
        <div
          style={{
            width: "100%",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 24,
          }}
        >
          {coverQuote ? (
            <div
              style={{
                maxWidth: "90%",
                fontFamily: "'Cormorant Garamond', 'Be Vietnam Pro', serif",
                fontStyle: "italic",
                fontSize: 30,
                fontWeight: 400,
                lineHeight: 1.4,
                color: "rgba(255, 255, 255, 0.86)",
                textWrap: "balance",
                textShadow: "0 2px 12px rgba(0, 0, 0, 0.75)",
              }}
            >
              “{coverQuote}”
            </div>
          ) : null}

          {channelHandle ? (
            <div
              style={{
                fontFamily: "'Be Vietnam Pro', sans-serif",
                fontSize: 24,
                fontWeight: 400,
                letterSpacing: "2.5px",
                color: "#FFFFFF",
                opacity: 0.55,
                textShadow: "0 2px 10px rgba(0, 0, 0, 0.65)",
              }}
            >
              {channelHandle}
            </div>
          ) : null}
        </div>
      </div>
    </AbsoluteFill>
  );
};
