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

  // Dải trầm-trung (chỉ số 1..18 -> 17 bin), phản chiếu đối xứng thành 34 thanh bo tròn (32..36)
  let bars: number[] = [];
  if (showVisualizer) {
    if (audioData) {
      const spectrum = visualizeAudio({
        fps,
        frame,
        audioData,
        numberOfSamples: 64,
        smoothing: true,
      });
      const half = spectrum.slice(1, 18); // 17 giá trị -> đối xứng thành 34 thanh
      const mirrored = [...half.slice().reverse(), ...half];
      const total = mirrored.length;

      bars = mirrored.map((amp, idx) => {
        // Đường cong hình chuông (bell curve) giúp tâm cao tự nhiên, hai mép dịu dần
        const normPos = (idx / Math.max(1, total - 1)) * 2 - 1; // -1..1
        const bell = Math.exp(-2.1 * normPos * normPos);
        const compressed = Math.pow(Math.max(0, Math.min(1, amp * 2.4)), 0.72);
        const heightPx = 4 + compressed * bell * 42; // 4px..46px
        return Math.min(46, Math.max(4, heightPx));
      });
    } else {
      bars = Array.from({ length: 34 }, () => 4);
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
      {/* Sóng nhạc đối xứng bo tròn (34 thanh, width 3px, gap 4px, borderRadius 999px) */}
      {showVisualizer ? (
        <div
          style={{
            height: 48,
            display: "flex",
            alignItems: "center",
            justifyContent: "flex-start",
            gap: 4,
          }}
        >
          {bars.map((h, idx) => (
            <div
              key={idx}
              style={{
                width: 3,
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
