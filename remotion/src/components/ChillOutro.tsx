import React from "react";
import { AbsoluteFill, Easing, Img, interpolate, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { PresetId } from "../types";

interface ChillOutroProps {
  showOutro: boolean;
  outroDuration: number;
  outroText: string;
  channelHandle: string;
  presetId: PresetId;
  logoPublicPath?: string;
}

const OUTRO_ACCENT_BY_PRESET: Record<PresetId, string> = {
  "rainy-night": "#BAE6FD",
  "warm-sunset": "#FDE68A",
  "minimal-film": "#FAFAF9",
};

export const ChillOutro: React.FC<ChillOutroProps> = ({
  showOutro,
  outroDuration,
  outroText,
  channelHandle,
  presetId,
  logoPublicPath,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();

  if (!showOutro || outroDuration <= 0) {
    return null;
  }

  const timeSec = frame / fps;
  const totalSec = durationInFrames / fps;
  const outroStart = Math.max(0, totalSec - outroDuration);

  if (timeSec < outroStart) {
    return null;
  }

  const elapsed = timeSec - outroStart;
  const remaining = totalSec - timeSec;

  // Vào khung mượt 0.55s (Easing.out(Easing.cubic), translateY 14px -> 0)
  const enterProgress = interpolate(elapsed, [0, 0.55], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });

  // Hạ sáng nhẹ về 0.75 ở 0.35s cuối cho cảm giác loop tự nhiên
  const tailDim = interpolate(remaining, [0, 0.35], [0.75, 1.0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const opacity = enterProgress * tailDim;
  const translateY = interpolate(enterProgress, [0, 1], [14, 0]);
  const accent = OUTRO_ACCENT_BY_PRESET[presetId] || "#BAE6FD";

  return (
    <AbsoluteFill
      style={{
        pointerEvents: "none",
        paddingTop: 180,
        paddingBottom: 380,
        paddingLeft: 90,
        paddingRight: 90,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
      }}
    >
      <div
        style={{
          width: "100%",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          textAlign: "center",
          gap: 24,
          opacity,
          transform: `translate3d(0, ${translateY.toFixed(2)}px, 0)`,
          willChange: "transform, opacity",
        }}
      >
        {/* Lớp 1: Logo 44px (hoặc icon sóng âm SVG mảnh) + vạch nhấn ngang 56px */}
        <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 16 }}>
          {logoPublicPath ? (
            <Img
              src={staticFile(logoPublicPath)}
              style={{
                width: 44,
                height: 44,
                objectFit: "contain",
                borderRadius: 10,
                filter: "drop-shadow(0 4px 16px rgba(0,0,0,0.45))",
              }}
            />
          ) : (
            <svg width="44" height="44" viewBox="0 0 44 44" fill="none">
              <circle cx="22" cy="22" r="19" stroke={accent} strokeWidth="1.5" strokeOpacity="0.85" />
              <line x1="14" y1="18" x2="14" y2="26" stroke={accent} strokeWidth="2" strokeLinecap="round" />
              <line x1="19" y1="14" x2="19" y2="30" stroke={accent} strokeWidth="2" strokeLinecap="round" />
              <line x1="25" y1="16" x2="25" y2="28" stroke={accent} strokeWidth="2" strokeLinecap="round" />
              <line x1="30" y1="19" x2="30" y2="25" stroke={accent} strokeWidth="2" strokeLinecap="round" />
            </svg>
          )}
          <div
            style={{
              width: 56,
              height: 2,
              borderRadius: 99,
              backgroundColor: accent,
              opacity: 0.9,
              boxShadow: `0 0 12px ${accent}`,
            }}
          />
        </div>

        {/* Lớp 2: Dòng outro_text font Playfair Display 38px (maxWidth 76%, textWrap: balance) */}
        <div
          style={{
            maxWidth: "76%",
            fontFamily: "'Playfair Display', 'Be Vietnam Pro', serif",
            fontSize: 38,
            fontWeight: 400,
            lineHeight: 1.42,
            color: "#F8FAFC",
            textWrap: "balance",
            textShadow: "0 4px 22px rgba(0, 0, 0, 0.72)",
          }}
        >
          {outroText}
        </div>

        {/* Lớp 3: channel_handle font Be Vietnam Pro 28px giãn chữ 3px */}
        {channelHandle ? (
          <div
            style={{
              fontFamily: "'Be Vietnam Pro', sans-serif",
              fontSize: 28,
              fontWeight: 500,
              letterSpacing: "3px",
              color: accent,
              textShadow: "0 2px 14px rgba(0, 0, 0, 0.7)",
            }}
          >
            {channelHandle}
          </div>
        ) : null}
      </div>
    </AbsoluteFill>
  );
};
