import React, { useMemo } from "react";
import { Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { PresetStyle } from "../presets";
import { LyricLine, LyricMode, WordTiming } from "../types";

interface ChillWordLyricProps {
  lyrics: LyricLine[];
  mode: LyricMode;
  preset: PresetStyle;
}

interface ResolvedWindow {
  prev: LyricLine | null;
  prevEndedAt: number;
  current: LyricLine | null;
  currentEnd: number;
  next: LyricLine | null;
}

function resolveLyricsWindow(lyrics: LyricLine[], currentTime: number): ResolvedWindow {
  if (!lyrics || lyrics.length === 0) {
    return { prev: null, prevEndedAt: 0, current: null, currentEnd: 0, next: null };
  }

  for (let i = 0; i < lyrics.length; i++) {
    const line = lyrics[i];
    const prevLine = i > 0 ? lyrics[i - 1] : null;
    const nextLine = i + 1 < lyrics.length ? lyrics[i + 1] : null;

    const bridgeEnd = nextLine
      ? Math.min(line.end + 0.55, nextLine.start)
      : line.end + 0.85;
    const effectiveEnd = Math.max(line.end, bridgeEnd);

    if (currentTime >= line.start && currentTime < effectiveEnd) {
      return {
        prev: prevLine,
        prevEndedAt: prevLine ? prevLine.end : 0,
        current: line,
        currentEnd: effectiveEnd,
        next: nextLine,
      };
    }

    if (currentTime < line.start) {
      return {
        prev: prevLine,
        prevEndedAt: prevLine ? prevLine.end : 0,
        current: null,
        currentEnd: 0,
        next: line,
      };
    }
  }

  const last = lyrics[lyrics.length - 1];
  return {
    prev: last,
    prevEndedAt: last.end,
    current: null,
    currentEnd: 0,
    next: null,
  };
}

function fallbackWords(line: LyricLine): WordTiming[] {
  if (line.words && line.words.length > 0) {
    return line.words;
  }
  const tokens = line.text.trim().split(/\s+/).filter(Boolean);
  if (tokens.length === 0) return [];
  const totalChars = tokens.reduce((acc, t) => acc + Math.max(1, t.length), 0);
  const dur = Math.max(0.2, line.end - line.start);
  let cursor = line.start;
  return tokens.map((tok, idx) => {
    const wDur = dur * (Math.max(1, tok.length) / totalChars);
    const ws = cursor;
    const we = idx === tokens.length - 1 ? line.end : Math.min(line.end, cursor + wDur);
    cursor += wDur;
    return { word: tok, start: ws, end: Math.max(ws + 0.14, we) };
  });
}

export const ChillWordLyric: React.FC<ChillWordLyricProps> = ({ lyrics, mode, preset }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const currentTime = frame / fps;

  const { prev, prevEndedAt, current, currentEnd, next } = useMemo(
    () => resolveLyricsWindow(lyrics, currentTime),
    [lyrics, currentTime]
  );

  // Câu vừa qua mờ dần phía trên
  let prevOpacity = 0;
  let prevTranslateY = 0;
  if (prev) {
    const sincePrevEnd = currentTime - prevEndedAt;
    if (sincePrevEnd >= 0 && sincePrevEnd <= 1.35) {
      prevOpacity = interpolate(sincePrevEnd, [0, 1.35], [0.30, 0], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
        easing: Easing.out(Easing.quad),
      });
      prevTranslateY = interpolate(sincePrevEnd, [0, 1.35], [0, -14], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      });
    }
  }

  // Câu đang hát
  let activeLineOpacity = 0;
  let activeLineY = 14;
  let activeLineBlur = 8;
  if (current) {
    const elapsed = currentTime - current.start;
    const remaining = currentEnd - currentTime;
    const lineDur = Math.max(0.25, currentEnd - current.start);
    const enterDur = Math.min(0.36, Math.max(0.16, lineDur * 0.3));
    const exitDur = Math.min(0.22, Math.max(0.12, lineDur * 0.18));

    const enterP = interpolate(elapsed, [0, enterDur], [0, 1], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
      easing: Easing.out(Easing.cubic),
    });
    const exitP = interpolate(remaining, [0, exitDur], [0, 1], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
      easing: Easing.in(Easing.quad),
    });

    activeLineOpacity = Math.min(enterP, exitP);
    activeLineY = interpolate(enterP, [0, 1], [16, 0]) + interpolate(exitP, [0, 1], [-8, 0]);
    activeLineBlur =
      mode === "line-fade"
        ? Math.max(interpolate(enterP, [0, 1], [9, 0]), interpolate(exitP, [0, 1], [3, 0]))
        : interpolate(enterP, [0, 1], [4, 0]);
  }

  // Câu sắp tới hiện mờ 0.32 ở bên dưới, cỡ chữ nhỏ hơn 15%
  const nextFontSize = Math.round(preset.lyricFontSize * 0.85);
  const prevFontSize = Math.round(preset.lyricFontSize * 0.82);

  let nextOpacity = 0;
  let nextTranslateY = 8;
  if (next) {
    if (current) {
      const sinceCurrentStart = currentTime - current.start;
      const previewEnter = interpolate(sinceCurrentStart, [0.08, 0.48], [0, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
        easing: Easing.out(Easing.cubic),
      });
      nextOpacity = 0.32 * previewEnter;
      nextTranslateY = interpolate(previewEnter, [0, 1], [8, 0]);
    } else {
      const timeUntilNext = next.start - currentTime;
      if (timeUntilNext >= 0 && timeUntilNext <= 4.5) {
        const introFade = interpolate(timeUntilNext, [3.6, 4.5], [1, 0], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        });
        nextOpacity = 0.32 * introFade;
        nextTranslateY = interpolate(introFade, [0, 1], [8, 0]);
      }
    }
  }

  const currentWords = useMemo(() => (current ? fallbackWords(current) : []), [current]);

  return (
    <div
      style={{
        width: "100%",
        maxWidth: 858, // <= 80% của 1080px, nằm trọn trong Safe Zone TikTok
        display: "flex",
        flexDirection: "column",
        alignItems: "flex-start",
        justifyContent: "center",
        gap: 24,
      }}
    >
      {/* Câu vừa qua làm mờ dần bên trên */}
      <div style={{ minHeight: 72, display: "flex", alignItems: "flex-end", width: "100%" }}>
        {prev && prevOpacity > 0.005 ? (
          <div
            style={{
              fontFamily: preset.lyricFontFamily,
              fontSize: prevFontSize,
              fontWeight: 400,
              lineHeight: 1.4,
              letterSpacing: preset.lyricLetterSpacing,
              color: preset.activeTextColor,
              opacity: prevOpacity,
              transform: `translateY(${prevTranslateY.toFixed(2)}px)`,
              textAlign: "left",
              textWrap: "balance",
              textShadow: "0 2px 10px rgba(0, 0, 0, 0.5)",
            }}
          >
            {prev.text}
          </div>
        ) : null}
      </div>

      {/* Câu đang hát */}
      <div style={{ minHeight: 168, display: "flex", alignItems: "center", width: "100%" }}>
        {current ? (
          <div
            style={{
              fontFamily: preset.lyricFontFamily,
              fontSize: preset.lyricFontSize,
              fontWeight: preset.lyricFontWeight,
              lineHeight: preset.lyricLineHeight,
              letterSpacing: preset.lyricLetterSpacing,
              color: preset.activeTextColor,
              textAlign: "left",
              textWrap: "balance",
              opacity: activeLineOpacity,
              transform: `translateY(${activeLineY.toFixed(2)}px)`,
              filter: activeLineBlur > 0.05 ? `blur(${activeLineBlur.toFixed(2)}px)` : undefined,
              textShadow: mode === "line-fade" ? preset.lineFadeShadow : undefined,
            }}
          >
            {mode === "word-glow"
              ? currentWords.map((w, idx) => {
                  // Chưa hát: 0.50 | Đang hát: sáng dần lên 1.0 trong 0.22s, nhấc -2.5px, scale 1.04, glow dịu
                  // Đã hát: giữ sáng 0.95 với glow dịu một nửa
                  let wordOpacity = 0.50;
                  let wordY = 0;
                  let wordScale = 1;
                  let wordShadow = "0 4px 18px rgba(0, 0, 0, 0.85)";

                  if (currentTime < w.start) {
                    wordOpacity = 0.50;
                  } else if (currentTime <= w.end) {
                    const attack = interpolate(
                      currentTime - w.start,
                      [0, 0.22],
                      [0, 1],
                      {
                        extrapolateLeft: "clamp",
                        extrapolateRight: "clamp",
                        easing: Easing.out(Easing.cubic),
                      }
                    );
                    wordOpacity = interpolate(attack, [0, 1], [0.50, 1.0]);
                    wordY = interpolate(attack, [0, 1], [0, -2.5]);
                    wordScale = interpolate(attack, [0, 1], [1.0, 1.04]);
                    wordShadow = preset.activeGlowFull;
                  } else {
                    const settle = interpolate(
                      currentTime - w.end,
                      [0, 0.22],
                      [0, 1],
                      {
                        extrapolateLeft: "clamp",
                        extrapolateRight: "clamp",
                        easing: Easing.out(Easing.quad),
                      }
                    );
                    wordOpacity = interpolate(settle, [0, 1], [1.0, 0.95]);
                    wordY = interpolate(settle, [0, 1], [-2.5, 0]);
                    wordScale = interpolate(settle, [0, 1], [1.04, 1.0]);
                    wordShadow = preset.activeGlowSoft;
                  }

                  return (
                    <React.Fragment key={`${current.id}-w-${idx}`}>
                      <span
                        style={{
                          display: "inline-block",
                          opacity: wordOpacity,
                          transform: `translateY(${wordY.toFixed(2)}px) scale(${wordScale.toFixed(4)})`,
                          textShadow: wordShadow,
                          transformOrigin: "center bottom",
                        }}
                      >
                        {w.word}
                      </span>
                      {idx < currentWords.length - 1 ? " " : ""}
                    </React.Fragment>
                  );
                })
              : current.text}
          </div>
        ) : null}
      </div>

      {/* Câu sắp tới hiện mờ 0.32 ở bên dưới, cỡ chữ nhỏ hơn 15% */}
      <div style={{ minHeight: 96, display: "flex", alignItems: "flex-start", width: "100%" }}>
        {next && nextOpacity > 0.005 ? (
          <div
            style={{
              fontFamily: preset.lyricFontFamily,
              fontSize: nextFontSize,
              fontWeight: 400,
              lineHeight: 1.44,
              letterSpacing: preset.lyricLetterSpacing,
              color: preset.activeTextColor,
              opacity: nextOpacity,
              transform: `translateY(${nextTranslateY.toFixed(2)}px)`,
              textAlign: "left",
              textWrap: "balance",
              textShadow: "0 3px 14px rgba(0, 0, 0, 0.78)",
            }}
          >
            {next.text}
          </div>
        ) : null}
      </div>
    </div>
  );
};
