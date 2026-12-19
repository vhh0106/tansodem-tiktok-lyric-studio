import React from "react";
import { useAudioData, visualizeAudio } from "@remotion/media-utils";
import { staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { PresetStyle } from "../presets";

interface ChillAudioVisualizerProps {
  audioPublicPath: string;
  showVisualizer: boolean;
  durationSec: number;
  preset: PresetStyle;
}

function formatTime(seconds: number): string {
  const clamped = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(clamped / 60);
  const secs = clamped % 60;
  return `${mins}:${secs.toString().padStart(2, "0")}`;
}

export const ChillAudioVisualizer: React.FC<ChillAudioVisualizerProps> = ({
  audioPublicPath,
  showVisualizer,
  durationSec,
  preset,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const timeSec = frame / fps;
  const progress = Math.min(1, Math.max(0, frame / Math.max(1, durationInFrames - 1)));

  const audioUrl = audioPublicPath ? staticFile(audioPublicPath) : "";
  const audioData = useAudioData(audioUrl);

  // Dải trầm-trung (28 bin -> đối xứng thành 56 thanh bo tròn trải đều 100% chiều rộng thanh tiến trình)
  const BAR_COUNT = 56;
  let bars: number[] = [];
  if (showVisualizer) {
    if (audioData) {
      const spectrum = visualizeAudio({
        fps,
        frame,
        audioData,
        numberOfSamples: 128,
        smoothing: true,
      });
      const half = spectrum.slice(1, 29); // 28 bin trầm-trung -> phản chiếu thành 56 thanh
      const mirrored = [...half.slice().reverse(), ...half];
      const total = mirrored.length;

      bars = mirrored.map((amp, idx) => {
        // Đường cong hình chuông dịu để tâm nổi bật mà hai mép vẫn nhấp nhô tự nhiên
        const normPos = (idx / Math.max(1, total - 1)) * 2 - 1; // -1..1
        const bell = 0.28 + 0.72 * Math.exp(-1.25 * normPos * normPos);
        const compressed = Math.pow(Math.max(0, Math.min(1, amp * 3.0)), 0.68);
        const heightPx = 6 + compressed * bell * 58; // 6px..64px
        return Math.min(64, Math.max(6, heightPx));
      });
    } else {
      bars = Array.from({ length: BAR_COUNT }, () => 6);
    }
  }

  return (
    <div
      style={{
        width: "100%",
        display: "flex",
        flexDirection: "column",
        gap: 16,
      }}
    >
      {/* Sóng nhạc đối xứng bo tròn trải đều 100% chiều rộng thanh tiến trình */}
      {showVisualizer ? (
        <div
          style={{
            width: "100%",
            height: 68,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
          }}
        >
          {bars.map((h, idx) => (
            <div
              key={idx}
              style={{
                width: 5,
                height: Number(h.toFixed(2)),
                borderRadius: 999,
                backgroundColor: preset.visualizerColor,
                boxShadow: preset.visualizerGlow,
              }}
            />
          ))}
        </div>
      ) : null}

      {/* Thanh tiến trình nhạc mảnh */}
      <div style={{ width: "100%", display: "flex", flexDirection: "column", gap: 10 }}>
        <div
          style={{
            width: "100%",
            height: 3,
            borderRadius: 999,
            backgroundColor: preset.progressTrackColor,
            overflow: "hidden",
          }}
        >
          <div
            style={{
              width: `${(progress * 100).toFixed(3)}%`,
              height: "100%",
              borderRadius: 999,
              backgroundColor: preset.accentColor,
              boxShadow: preset.progressGlow,
            }}
          />
        </div>

        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            fontFamily: preset.uiFontFamily,
            fontSize: 18,
            fontWeight: 300,
            letterSpacing: "0.06em",
            color: "rgba(255, 255, 255, 0.56)",
            textShadow: "0 1px 6px rgba(0, 0, 0, 0.6)",
          }}
        >
          <span>{formatTime(timeSec)}</span>
          <span>{formatTime(durationSec)}</span>
        </div>
      </div>
    </div>
  );
};
