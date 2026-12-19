import React, { useMemo } from "react";
import {
  AbsoluteFill,
  Easing,
  Img,
  Loop,
  OffthreadVideo,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { PresetStyle } from "../presets";
import { BgType, KenBurnsMode } from "../types";

interface KenBurnsBackgroundProps {
  bgType: BgType;
  bgPublicPath: string;
  bgDurationSec: number;
  durationSec: number;
  kenBurns: KenBurnsMode;
  bgStartOffset: number;
  bgFlipX: boolean;
  preset: PresetStyle;
}

export const KenBurnsBackground: React.FC<KenBurnsBackgroundProps> = ({
  bgType,
  bgPublicPath,
  bgDurationSec,
  durationSec,
  kenBurns,
  bgStartOffset,
  bgFlipX,
  preset,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const progress = Math.min(1, Math.max(0, frame / Math.max(1, durationInFrames - 1)));
  const eased = Easing.inOut(Easing.sin)(progress);

  // Tính transform Ken Burns an toàn tuyệt đối (scale luôn >= 1.02 và <= 1.15, translate không bao giờ lộ viền đen)
  const imageTransform = useMemo(() => {
    let scale = 1.06;
    let tx = 0;
    let ty = 0;

    if (kenBurns === "zoom-in") {
      scale = interpolate(eased, [0, 1], [1.02, 1.14]);
      ty = interpolate(eased, [0, 1], [0, -10]);
    } else if (kenBurns === "zoom-out") {
      scale = interpolate(eased, [0, 1], [1.15, 1.03]);
      ty = interpolate(eased, [0, 1], [-8, 6]);
    } else if (kenBurns === "pan-left") {
      scale = interpolate(eased, [0, 1], [1.10, 1.14]);
      tx = interpolate(eased, [0, 1], [28, -28]);
    } else {
      // pan-right
      scale = interpolate(eased, [0, 1], [1.10, 1.14]);
      tx = interpolate(eased, [0, 1], [-28, 28]);
    }

    return `translate3d(${tx.toFixed(2)}px, ${ty.toFixed(2)}px, 0) scale(${scale.toFixed(4)})`;
  }, [kenBurns, eased]);

  // Video nền zoom rất nhẹ & hỗ trợ lật ngang (bg_flip_x)
  const videoScale = interpolate(progress, [0, 1], [1.02, 1.07]);
  const flipSign = bgFlipX ? -1 : 1;
  const videoStyle: React.CSSProperties = {
    width: "100%",
    height: "100%",
    objectFit: "cover",
    transform: `scaleX(${flipSign}) scale(${videoScale.toFixed(4)})`,
    filter: preset.videoFilter,
  };

  const startFromFrames = Math.max(0, Math.floor((bgStartOffset || 0) * fps));
  const usableBgSec = Math.max(0, (bgDurationSec || 0) - (bgStartOffset || 0));
  const needsLoop = bgType === "video" && usableBgSec > 0 && usableBgSec < durationSec - 0.1;
  const bgLoopFrames = Math.max(1, Math.floor(Math.max(0.5, usableBgSec - 0.08) * fps));

  // Gradient động chill xoay góc & dịch chuyển tâm sáng tất định theo frame
  const gradAngle = 145 + Math.sin(progress * Math.PI * 2) * 18;
  const orb1X = 28 + Math.sin(progress * Math.PI * 2) * 14;
  const orb1Y = 24 + Math.cos(progress * Math.PI * 2) * 10;
  const orb2X = 74 + Math.cos(progress * Math.PI * 1.5) * 12;
  const orb2Y = 72 + Math.sin(progress * Math.PI * 1.5) * 10;

  return (
    <AbsoluteFill style={{ backgroundColor: "#05070B", overflow: "hidden" }}>
      {/* Nền ảnh + Ken Burns */}
      {bgType === "image" && bgPublicPath ? (
        <AbsoluteFill style={{ overflow: "hidden" }}>
          <Img
            src={staticFile(bgPublicPath)}
            style={{
              width: "100%",
              height: "100%",
              objectFit: "cover",
              transform: imageTransform,
              filter: preset.videoFilter,
            }}
          />
        </AbsoluteFill>
      ) : null}

      {/* Nền video + loop mượt + start offset + flip X */}
      {bgType === "video" && bgPublicPath ? (
        <AbsoluteFill style={{ overflow: "hidden" }}>
          {needsLoop ? (
            <Loop durationInFrames={bgLoopFrames}>
              <OffthreadVideo
                src={staticFile(bgPublicPath)}
                startFrom={startFromFrames}
                muted
                style={videoStyle}
              />
            </Loop>
          ) : (
            <OffthreadVideo
              src={staticFile(bgPublicPath)}
              startFrom={startFromFrames}
              muted
              style={videoStyle}
            />
          )}
        </AbsoluteFill>
      ) : null}

      {/* Nền chuyển sắc động dự phòng (không bao giờ lỗi) */}
      {bgType === "gradient" || !bgPublicPath ? (
        <AbsoluteFill
          style={{
            background: `linear-gradient(${gradAngle.toFixed(1)}deg, ${preset.gradientColors[0]} 0%, ${preset.gradientColors[1]} 52%, ${preset.gradientColors[2]} 100%)`,
          }}
        >
          <AbsoluteFill
            style={{
              background: `radial-gradient(circle at ${orb1X.toFixed(1)}% ${orb1Y.toFixed(1)}%, ${preset.particleGlow} 0%, rgba(0,0,0,0) 54%)`,
              opacity: 0.34,
            }}
          />
          <AbsoluteFill
            style={{
              background: `radial-gradient(circle at ${orb2X.toFixed(1)}% ${orb2Y.toFixed(1)}%, ${preset.particleGlow} 0%, rgba(0,0,0,0) 58%)`,
              opacity: 0.28,
            }}
          />
        </AbsoluteFill>
      ) : null}

      {/* Phủ lớp tối 38-42% + color tint nhẹ + gradient dọc + vignette 4 góc */}
      <AbsoluteFill style={{ backgroundColor: preset.overlayColor }} />
      <AbsoluteFill style={{ backgroundColor: preset.tintColor, mixBlendMode: "soft-light" }} />
      <AbsoluteFill style={{ background: preset.overlayGradient }} />
      <AbsoluteFill style={{ background: preset.vignetteBackground }} />
    </AbsoluteFill>
  );
};
