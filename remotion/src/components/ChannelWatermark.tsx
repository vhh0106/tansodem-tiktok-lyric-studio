import React from "react";
import { AbsoluteFill, Img, interpolate, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { WatermarkPosition } from "../types";

interface ChannelWatermarkProps {
  channelHandle: string;
  showWatermark: boolean;
  position: WatermarkPosition;
  opacity: number;
  logoPublicPath?: string;
  showOutro: boolean;
  outroDuration: number;
}

export const ChannelWatermark: React.FC<ChannelWatermarkProps> = ({
  channelHandle,
  showWatermark,
  position,
  opacity,
  logoPublicPath,
  showOutro,
  outroDuration,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();

  if (!showWatermark || !channelHandle) {
    return null;
  }

  const timeSec = frame / fps;
  const totalSec = durationInFrames / fps;
  const baseOpacity = Math.min(0.65, Math.max(0.15, opacity || 0.38));

  // Hiện dịu trong 0.6s đầu
  const fadeIn = interpolate(timeSec, [0, 0.6], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // Tự mờ về 0 trong 0.4s ngay khi Outro bắt đầu để không lặp tên kênh 2 lần
  let fadeOut = 1;
  if (showOutro && outroDuration > 0 && totalSec > outroDuration + 0.5) {
    const outroStart = totalSec - outroDuration;
    const hideStart = Math.max(0.6, outroStart - 0.15);
    const hideEnd = hideStart + 0.4;
    fadeOut = interpolate(timeSec, [hideStart, hideEnd], [1, 0], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
  } else {
    const endFadeStart = Math.max(0.6, totalSec - 0.5);
    fadeOut = interpolate(timeSec, [endFadeStart, totalSec], [1, 0], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
  }

  const finalOpacity = baseOpacity * fadeIn * fadeOut;
  if (finalOpacity <= 0.004) {
    return null;
  }

  const isTopLeft = position === "top-left";

  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <div
        style={{
          position: "absolute",
          ...(isTopLeft
            ? { top: 175, left: 58 }
            : { bottom: 342, left: 0, right: 0, display: "flex", justifyContent: "center" }),
          opacity: finalOpacity,
          willChange: "opacity, transform",
        }}
      >
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 8,
            fontFamily: "'Be Vietnam Pro', sans-serif",
            fontSize: 22,
            fontWeight: 400,
            letterSpacing: "2px",
            color: "#FFFFFF",
            textShadow: "0 2px 10px rgba(0, 0, 0, 0.65)",
          }}
        >
          {logoPublicPath ? (
            <Img
              src={staticFile(logoPublicPath)}
              style={{
                width: 24,
                height: 24,
                objectFit: "contain",
                borderRadius: 6,
              }}
            />
          ) : null}
          <span>{channelHandle}</span>
        </div>
      </div>
    </AbsoluteFill>
  );
};
