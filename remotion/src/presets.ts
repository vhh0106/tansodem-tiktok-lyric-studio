import { AmbientFxType, PresetId } from "./types";

export interface PresetStyle {
  id: PresetId;
  label: string;
  defaultAmbientFx: AmbientFxType;
  lyricFontFamily: string;
  lyricFontSize: number;
  lyricFontWeight: number;
  lyricLineHeight: number;
  lyricLetterSpacing: string;
  uiFontFamily: string;
  artistFontFamily: string;
  artistFontStyle: "normal" | "italic";
  videoFilter: string;
  overlayColor: string;
  tintColor: string;
  overlayGradient: string;
  vignetteBackground: string;
  gradientColors: [string, string, string];
  activeTextColor: string;
  activeGlowFull: string;
  activeGlowSoft: string;
  lineFadeShadow: string;
  metaTitleColor: string;
  metaArtistColor: string;
  accentColor: string;
  visualizerColor: string;
  visualizerGlow: string;
  progressTrackColor: string;
  progressGlow: string;
  particleColor: string;
  particleGlow: string;
}

export const PRESETS: Record<PresetId, PresetStyle> = {
  "rainy-night": {
    id: "rainy-night",
    label: "Rainy Night",
    defaultAmbientFx: "rain",
    lyricFontFamily: "'Playfair Display', 'Be Vietnam Pro', serif",
    lyricFontSize: 46,
    lyricFontWeight: 600,
    lyricLineHeight: 1.44,
    lyricLetterSpacing: "0.01em",
    uiFontFamily: "'Be Vietnam Pro', sans-serif",
    artistFontFamily: "'Be Vietnam Pro', sans-serif",
    artistFontStyle: "normal",
    videoFilter: "saturate(0.82) contrast(1.06) brightness(0.92) hue-rotate(4deg)",
    overlayColor: "rgba(7, 14, 28, 0.42)",
    tintColor: "rgba(30, 64, 128, 0.14)",
    overlayGradient:
      "linear-gradient(180deg, rgba(6, 15, 34, 0.46) 0%, rgba(9, 20, 40, 0.14) 48%, rgba(5, 11, 24, 0.56) 100%)",
    vignetteBackground:
      "radial-gradient(ellipse at center, rgba(0,0,0,0) 40%, rgba(3, 8, 20, 0.64) 100%)",
    gradientColors: ["#081426", "#102845", "#0B1D36"],
    activeTextColor: "#F2F8FF",
    activeGlowFull:
      "0 0 24px rgba(147, 210, 255, 0.72), 0 0 10px rgba(186, 230, 253, 0.55), 0 2px 10px rgba(0, 0, 0, 0.72)",
    activeGlowSoft:
      "0 0 12px rgba(147, 210, 255, 0.34), 0 2px 10px rgba(0, 0, 0, 0.65)",
    lineFadeShadow:
      "0 4px 26px rgba(147, 197, 253, 0.40), 0 2px 12px rgba(0, 0, 0, 0.72)",
    metaTitleColor: "rgba(241, 245, 249, 0.92)",
    metaArtistColor: "rgba(186, 214, 252, 0.75)",
    accentColor: "#93C5FD",
    visualizerColor: "rgba(186, 224, 255, 0.88)",
    visualizerGlow: "0 0 10px rgba(125, 211, 252, 0.55)",
    progressTrackColor: "rgba(219, 234, 254, 0.18)",
    progressGlow: "0 0 12px rgba(147, 197, 253, 0.65)",
    particleColor: "rgba(205, 228, 255, 0.85)",
    particleGlow: "rgba(147, 197, 253, 0.55)",
  },
  "warm-sunset": {
    id: "warm-sunset",
    label: "Warm Sunset",
    defaultAmbientFx: "bokeh",
    lyricFontFamily: "'Cormorant Garamond', 'Be Vietnam Pro', serif",
    lyricFontSize: 54,
    lyricFontWeight: 600,
    lyricLineHeight: 1.36,
    lyricLetterSpacing: "0.015em",
    uiFontFamily: "'Be Vietnam Pro', sans-serif",
    artistFontFamily: "'Cormorant Garamond', 'Be Vietnam Pro', serif",
    artistFontStyle: "italic",
    videoFilter: "sepia(0.16) saturate(1.10) contrast(1.04) brightness(0.94)",
    overlayColor: "rgba(26, 14, 7, 0.38)",
    tintColor: "rgba(180, 96, 30, 0.12)",
    overlayGradient:
      "linear-gradient(180deg, rgba(40, 20, 9, 0.42) 0%, rgba(28, 16, 8, 0.12) 48%, rgba(20, 10, 5, 0.54) 100%)",
    vignetteBackground:
      "radial-gradient(ellipse at center, rgba(0,0,0,0) 38%, rgba(18, 9, 3, 0.62) 100%)",
    gradientColors: ["#25120A", "#572814", "#1F100C"],
    activeTextColor: "#FFFBF2",
    activeGlowFull:
      "0 0 24px rgba(251, 191, 36, 0.70), 0 0 10px rgba(253, 224, 155, 0.52), 0 2px 10px rgba(18, 9, 2, 0.72)",
    activeGlowSoft:
      "0 0 12px rgba(251, 191, 36, 0.34), 0 2px 10px rgba(18, 9, 2, 0.65)",
    lineFadeShadow:
      "0 4px 26px rgba(251, 191, 36, 0.36), 0 2px 12px rgba(18, 9, 2, 0.72)",
    metaTitleColor: "rgba(255, 251, 235, 0.92)",
    metaArtistColor: "rgba(253, 224, 155, 0.78)",
    accentColor: "#FCD34D",
    visualizerColor: "rgba(253, 224, 155, 0.88)",
    visualizerGlow: "0 0 10px rgba(251, 191, 36, 0.55)",
    progressTrackColor: "rgba(254, 243, 199, 0.18)",
    progressGlow: "0 0 12px rgba(251, 191, 36, 0.60)",
    particleColor: "rgba(254, 225, 160, 0.85)",
    particleGlow: "rgba(251, 191, 36, 0.55)",
  },
  "minimal-film": {
    id: "minimal-film",
    label: "Minimal Film",
    defaultAmbientFx: "film-dust",
    lyricFontFamily: "'Be Vietnam Pro', sans-serif",
    lyricFontSize: 42,
    lyricFontWeight: 500,
    lyricLineHeight: 1.48,
    lyricLetterSpacing: "-0.005em",
    uiFontFamily: "'Be Vietnam Pro', sans-serif",
    artistFontFamily: "'Cormorant Garamond', 'Be Vietnam Pro', serif",
    artistFontStyle: "italic",
    videoFilter: "saturate(0.74) contrast(1.10) brightness(0.92)",
    overlayColor: "rgba(12, 12, 14, 0.41)",
    tintColor: "rgba(240, 236, 228, 0.05)",
    overlayGradient:
      "linear-gradient(180deg, rgba(10, 10, 12, 0.44) 0%, rgba(12, 12, 14, 0.14) 50%, rgba(8, 8, 10, 0.56) 100%)",
    vignetteBackground:
      "radial-gradient(ellipse at center, rgba(0,0,0,0) 38%, rgba(0, 0, 0, 0.66) 100%)",
    gradientColors: ["#131316", "#252427", "#111114"],
    activeTextColor: "#FAF8F2",
    activeGlowFull:
      "0 0 22px rgba(255, 250, 238, 0.62), 0 0 10px rgba(255, 255, 255, 0.45), 0 2px 12px rgba(0, 0, 0, 0.78)",
    activeGlowSoft:
      "0 0 11px rgba(255, 250, 238, 0.28), 0 2px 10px rgba(0, 0, 0, 0.70)",
    lineFadeShadow:
      "0 4px 24px rgba(255, 250, 238, 0.26), 0 2px 14px rgba(0, 0, 0, 0.75)",
    metaTitleColor: "rgba(250, 248, 242, 0.92)",
    metaArtistColor: "rgba(218, 214, 206, 0.76)",
    accentColor: "#F3EFE6",
    visualizerColor: "rgba(245, 242, 234, 0.84)",
    visualizerGlow: "0 0 10px rgba(255, 250, 238, 0.42)",
    progressTrackColor: "rgba(255, 255, 255, 0.17)",
    progressGlow: "0 0 10px rgba(255, 250, 238, 0.45)",
    particleColor: "rgba(246, 243, 236, 0.78)",
    particleGlow: "rgba(255, 250, 238, 0.40)",
  },
};

export function getPreset(id: string): PresetStyle {
  if (id === "rainy-night" || id === "warm-sunset" || id === "minimal-film") {
    return PRESETS[id];
  }
  return PRESETS["rainy-night"];
}
