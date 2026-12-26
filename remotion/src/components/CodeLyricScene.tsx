import React, { useMemo } from "react";
import { useAudioData, visualizeAudio } from "@remotion/media-utils";
import {
  AbsoluteFill,
  Easing,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { PresetStyle } from "../presets";
import { LyricLine, WordTiming } from "../types";

interface CodeLyricSceneProps {
  songTitle: string;
  artist: string;
  seriesBadge?: string;
  videoCaption?: string;
  lyrics: LyricLine[];
  audioPublicPath: string;
  preset: PresetStyle;
  mainContentOpacity: number;
  isDraft?: boolean;
}

interface SyntaxToken {
  text: string;
  color: string;
  italic?: boolean;
  bold?: boolean;
  glow?: boolean;
  /** Nếu là token thuộc phần lời bài hát, lưu khoảng thời gian gõ từng ký tự */
  typeStart?: number;
  typeEnd?: number;
}

interface RenderedCodeLine {
  lineNo: number;
  kind: "header" | "lyric" | "footer";
  lyricIndex: number;
  start: number;
  end: number;
  tokens: SyntaxToken[];
}

interface CodePalette {
  bgBase: string;
  bgGlow: string;
  keyword: string;
  obj: string;
  method: string;
  stringColor: string;
  stringGlow: string;
  comment: string;
  commentActive: string;
  punct: string;
  lineNum: string;
  activeRowBg: string;
  activeRowBorder: string;
  caretColor: string;
  caretGlow: string;
}

function getCodePalette(presetId: string): CodePalette {
  if (presetId === "warm-sunset") {
    return {
      bgBase: "#0B0807",
      bgGlow: "rgba(251, 191, 36, 0.14)",
      keyword: "#F472B6",
      obj: "#FB923C",
      method: "#FCD34D",
      stringColor: "#FFF7E6",
      stringGlow: "0 0 18px rgba(251, 191, 36, 0.55), 0 2px 10px rgba(0, 0, 0, 0.85)",
      comment: "#8C7B70",
      commentActive: "#E7D5C6",
      punct: "#786A62",
      lineNum: "rgba(253, 224, 155, 0.28)",
      activeRowBg: "rgba(251, 191, 36, 0.09)",
      activeRowBorder: "rgba(252, 211, 77, 0.55)",
      caretColor: "#FCD34D",
      caretGlow: "0 0 14px rgba(251, 191, 36, 0.9)",
    };
  }
  if (presetId === "minimal-film") {
    return {
      bgBase: "#08090B",
      bgGlow: "rgba(226, 232, 240, 0.11)",
      keyword: "#A78BFA",
      obj: "#F87171",
      method: "#93C5FD",
      stringColor: "#FAF8F2",
      stringGlow: "0 0 16px rgba(255, 250, 238, 0.48), 0 2px 10px rgba(0, 0, 0, 0.85)",
      comment: "#71717A",
      commentActive: "#D4D4D8",
      punct: "#63636B",
      lineNum: "rgba(244, 244, 245, 0.25)",
      activeRowBg: "rgba(255, 255, 255, 0.07)",
      activeRowBorder: "rgba(243, 239, 230, 0.55)",
      caretColor: "#FAF8F2",
      caretGlow: "0 0 12px rgba(255, 255, 255, 0.85)",
    };
  }
  // Default: rainy-night (Tokyo Night / GitHub Dark Neon — chuẩn style coder TikTok)
  return {
    bgBase: "#06080F",
    bgGlow: "rgba(56, 189, 248, 0.16)",
    keyword: "#C678DD",
    obj: "#FF7B72",
    method: "#79C0FF",
    stringColor: "#F0F6FC",
    stringGlow: "0 0 20px rgba(121, 192, 255, 0.62), 0 2px 12px rgba(0, 0, 0, 0.88)",
    comment: "#6E7681",
    commentActive: "#C9D1D9",
    punct: "#637282",
    lineNum: "rgba(121, 192, 255, 0.26)",
    activeRowBg: "rgba(56, 139, 253, 0.11)",
    activeRowBorder: "rgba(121, 192, 255, 0.65)",
    caretColor: "#58A6FF",
    caretGlow: "0 0 16px rgba(88, 166, 255, 0.95)",
  };
}

function stripVietnamese(str: string): string {
  return str
    .replace(/Đ/g, "D")
    .replace(/đ/g, "d")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "");
}

function toCamelCaseId(title: string, fallback = "tanSoDem"): string {
  const clean = stripVietnamese(title || "")
    .replace(/[^a-zA-Z0-9\s]+/g, " ")
    .trim();
  if (!clean) return fallback;
  const parts = clean.split(/\s+/).filter(Boolean).slice(0, 4);
  if (parts.length === 0) return fallback;
  return (
    parts[0].toLowerCase() +
    parts
      .slice(1)
      .map((w) => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase())
      .join("")
  );
}

function toSlugFile(title: string): string {
  const clean = stripVietnamese(title || "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
  return `${(clean || "tansodem_chill").slice(0, 28)}.ts`;
}

function fallbackWords(line: LyricLine): WordTiming[] {
  if (line.words && line.words.length > 0) {
    return line.words;
  }
  const tokens = line.text.trim().split(/\s+/).filter(Boolean);
  if (tokens.length === 0) return [];
  const totalChars = tokens.reduce((acc, t) => acc + Math.max(1, t.length), 0);
  const dur = Math.max(0.25, line.end - line.start);
  let cursor = line.start;
  return tokens.map((tok, idx) => {
    const wDur = dur * (Math.max(1, tok.length) / totalChars);
    const ws = cursor;
    const we = idx === tokens.length - 1 ? line.end : Math.min(line.end, cursor + wDur);
    cursor += wDur;
    return { word: tok, start: ws, end: Math.max(ws + 0.14, we) };
  });
}

function buildLyricWordTokens(
  line: LyricLine,
  color: string,
  italic = false,
  glow = true
): SyntaxToken[] {
  const words = fallbackWords(line);
  const result: SyntaxToken[] = [];
  for (let i = 0; i < words.length; i++) {
    const w = words[i];
    const suffixSpace = i < words.length - 1 ? " " : "";
    result.push({
      text: `${w.word}${suffixSpace}`,
      color,
      italic,
      bold: !italic,
      glow,
      typeStart: w.start,
      typeEnd: Math.max(w.start + 0.08, w.end),
    });
  }
  return result;
}

function buildCodeLines(
  songTitle: string,
  artist: string,
  lyrics: LyricLine[],
  palette: CodePalette
): RenderedCodeLine[] {
  const fnName = toCamelCaseId(songTitle, "guiNguoiCu");
  const lines: RenderedCodeLine[] = [];
  let lineNo = 1;

  // Dòng 1: Comment tên bài hát & ca sĩ
  const metaComment = artist ? `// ♫ ${songTitle || "Tần Số Đêm"} — ${artist}` : `// ♫ ${songTitle || "Tần Số Đêm"}`;
  lines.push({
    lineNo: lineNo++,
    kind: "header",
    lyricIndex: -1,
    start: 0,
    end: 0.4,
    tokens: [{ text: metaComment, color: palette.comment, italic: true }],
  });

  // Dòng 2: async function <songName>() {
  lines.push({
    lineNo: lineNo++,
    kind: "header",
    lyricIndex: -1,
    start: 0,
    end: 0.4,
    tokens: [
      { text: "async ", color: palette.keyword, bold: true },
      { text: "function ", color: palette.keyword, bold: true },
      { text: fnName, color: palette.method, bold: true },
      { text: "() {", color: palette.punct },
    ],
  });

  // 6 mẫu câu lệnh TypeScript tâm trạng xoay vòng tự nhiên
  const patterns: Array<
    (
      line: LyricLine,
      p: CodePalette,
      prefixStart: number,
      prefixEnd: number,
      suffixStart: number,
      suffixEnd: number
    ) => SyntaxToken[]
  > = [
    // 0: await anh.nhoVe("...")
    (ln, p, ps, pe, ss, se) => [
      { text: "  await ", color: p.keyword, typeStart: ps, typeEnd: pe },
      { text: "anh", color: p.obj, typeStart: ps, typeEnd: pe },
      { text: ".", color: p.punct, typeStart: ps, typeEnd: pe },
      { text: "vanChuaQuen", color: p.method, typeStart: ps, typeEnd: pe },
      { text: '("', color: p.punct, typeStart: ps, typeEnd: pe },
      ...buildLyricWordTokens(ln, p.stringColor, false, true),
      { text: '");', color: p.punct, typeStart: ss, typeEnd: se },
    ],
    // 1: // lời bài hát (comment cảm xúc giống clip TikTok @congabuon)
    (ln, p, ps, pe) => [
      { text: "  // ", color: p.comment, italic: true, typeStart: ps, typeEnd: pe },
      ...buildLyricWordTokens(ln, p.commentActive, true, false),
    ],
    // 2: tim.giuLai("...")
    (ln, p, ps, pe, ss, se) => [
      { text: "  tim", color: p.obj, typeStart: ps, typeEnd: pe },
      { text: ".", color: p.punct, typeStart: ps, typeEnd: pe },
      { text: "giuLai", color: p.method, typeStart: ps, typeEnd: pe },
      { text: '("', color: p.punct, typeStart: ps, typeEnd: pe },
      ...buildLyricWordTokens(ln, p.stringColor, false, true),
      { text: '");', color: p.punct, typeStart: ss, typeEnd: se },
    ],
    // 3: const kyUc = "...";
    (ln, p, ps, pe, ss, se) => [
      { text: "  const ", color: p.keyword, typeStart: ps, typeEnd: pe },
      { text: "kyUc", color: p.obj, typeStart: ps, typeEnd: pe },
      { text: ' = "', color: p.punct, typeStart: ps, typeEnd: pe },
      ...buildLyricWordTokens(ln, p.stringColor, false, true),
      { text: '";', color: p.punct, typeStart: ss, typeEnd: se },
    ],
    // 4: await demKhuya.langNghe("...")
    (ln, p, ps, pe, ss, se) => [
      { text: "  await ", color: p.keyword, typeStart: ps, typeEnd: pe },
      { text: "dem", color: p.obj, typeStart: ps, typeEnd: pe },
      { text: ".", color: p.punct, typeStart: ps, typeEnd: pe },
      { text: "langNghe", color: p.method, typeStart: ps, typeEnd: pe },
      { text: '("', color: p.punct, typeStart: ps, typeEnd: pe },
      ...buildLyricWordTokens(ln, p.stringColor, false, true),
      { text: '");', color: p.punct, typeStart: ss, typeEnd: se },
    ],
    // 5: // lời bài hát
    (ln, p, ps, pe) => [
      { text: "  // ", color: p.comment, italic: true, typeStart: ps, typeEnd: pe },
      ...buildLyricWordTokens(ln, p.commentActive, true, false),
    ],
  ];

  lyrics.forEach((ln, idx) => {
    const firstWordStart = ln.words && ln.words.length > 0 ? ln.words[0].start : ln.start;
    const prefixStart = Math.max(0, Math.min(ln.start, firstWordStart) - 0.14);
    const prefixEnd = Math.max(prefixStart + 0.08, firstWordStart);
    const suffixStart = Math.max(prefixEnd, ln.end - 0.04);
    const suffixEnd = ln.end + 0.08;

    const builder = patterns[idx % patterns.length];
    lines.push({
      lineNo: lineNo++,
      kind: "lyric",
      lyricIndex: idx,
      start: ln.start,
      end: ln.end,
      tokens: builder(ln, palette, prefixStart, prefixEnd, suffixStart, suffixEnd),
    });
  });

  // Dòng đóng hàm }
  const lastEnd = lyrics.length > 0 ? lyrics[lyrics.length - 1].end : 2.0;
  lines.push({
    lineNo: lineNo++,
    kind: "footer",
    lyricIndex: lyrics.length,
    start: lastEnd + 0.1,
    end: lastEnd + 0.6,
    tokens: [{ text: "}", color: palette.punct }],
  });

  return lines;
}

function sliceTypedTokens(
  tokens: SyntaxToken[],
  currentTime: number,
  showAll: boolean
): { rendered: Array<SyntaxToken & { visibleText: string }>; isTypingNow: boolean; hasStarted: boolean } {
  if (showAll) {
    return {
      rendered: tokens.map((t) => ({ ...t, visibleText: t.text })),
      isTypingNow: false,
      hasStarted: true,
    };
  }

  const rendered: Array<SyntaxToken & { visibleText: string }> = [];
  let isTypingNow = false;
  let hasStarted = false;

  for (const tok of tokens) {
    const ts = tok.typeStart ?? 0;
    const te = tok.typeEnd ?? ts + 0.1;

    if (currentTime < ts) {
      continue;
    }
    hasStarted = true;
    if (currentTime >= te || te <= ts) {
      rendered.push({ ...tok, visibleText: tok.text });
    } else {
      const ratio = Math.min(1, Math.max(0, (currentTime - ts) / (te - ts)));
      const chars = Math.max(1, Math.ceil(tok.text.length * ratio));
      rendered.push({ ...tok, visibleText: tok.text.slice(0, chars) });
      isTypingNow = true;
    }
  }

  return { rendered, isTypingNow, hasStarted };
}

const CodeLyricWithAudio: React.FC<CodeLyricSceneProps> = (props) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const audioData = useAudioData(staticFile(props.audioPublicPath));
  let bassPulse = 0;
  if (audioData) {
    const spec = visualizeAudio({
      fps,
      frame,
      audioData,
      numberOfSamples: 64,
      smoothing: true,
    });
    const avgBass = (spec[1] + spec[2] + spec[3] + spec[4]) / 4;
    bassPulse = Math.min(1, Math.pow(Math.max(0, avgBass * 2.8), 0.75));
  }
  return <CodeLyricCanvas {...props} bassPulse={bassPulse} />;
};

export const CodeLyricScene: React.FC<CodeLyricSceneProps> = (props) => {
  if (props.audioPublicPath) {
    return <CodeLyricWithAudio {...props} />;
  }
  return <CodeLyricCanvas {...props} bassPulse={0} />;
};

const CodeLyricCanvas: React.FC<CodeLyricSceneProps & { bassPulse: number }> = ({
  songTitle,
  artist,
  seriesBadge,
  videoCaption,
  lyrics,
  preset,
  mainContentOpacity,
  isDraft = false,
  bassPulse,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const currentTime = frame / fps;

  const palette = useMemo(() => getCodePalette(preset.id), [preset.id]);
  const fileName = useMemo(() => toSlugFile(songTitle), [songTitle]);
  const codeLines = useMemo(
    () => buildCodeLines(songTitle, artist, lyrics, palette),
    [songTitle, artist, lyrics, palette]
  );

  // Xác định chỉ số dòng code đang active
  let activeLineIdx = 2; // Dòng lyric đầu tiên (sau 2 dòng header)
  for (let i = 0; i < codeLines.length; i++) {
    const cl = codeLines[i];
    if (cl.kind !== "lyric") continue;
    const nextLyric = codeLines[i + 1];
    const nextStart = nextLyric && nextLyric.kind === "lyric" ? nextLyric.start : cl.end + 1.5;
    if (currentTime >= cl.start - 0.16 && currentTime < nextStart - 0.14) {
      activeLineIdx = i;
      break;
    }
    if (currentTime >= cl.start - 0.16) {
      activeLineIdx = i;
    }
  }

  // Nội suy mượt vị trí cuộn dọc
  const ROW_STEP = 118;
  let smoothIndex = activeLineIdx;
  if (activeLineIdx > 2 && activeLineIdx < codeLines.length) {
    const curLine = codeLines[activeLineIdx];
    const prevIdx = activeLineIdx - 1;
    const elapsedSinceEnter = currentTime - (curLine.start - 0.16);
    const scrollP = interpolate(elapsedSinceEnter, [0, 0.42], [0, 1], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
      easing: Easing.out(Easing.cubic),
    });
    smoothIndex = prevIdx + scrollP;
  }

  // Góc camera 3D nghiêng đặc trưng kiểu clip IT TikTok + chuyển động thở siêu mượt
  const rotX = 8.5 + Math.sin(currentTime * 0.45) * 1.1;
  const rotY = -10.5 + Math.cos(currentTime * 0.38) * 1.4;
  const rotZ = -3.2 + Math.sin(currentTime * 0.31) * 0.45;
  const camScale = 1.0 + bassPulse * 0.018;

  const caretBlinkOn = Math.sin(currentTime * 8.5) >= -0.25;
  const cleanCaption = (videoCaption || "").trim();
  const capEnter = interpolate(currentTime, [0.2, 0.8], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {/* Lớp phủ tối sâu kiểu IDE + ánh sáng nhịp bass phía sau dòng code đang gõ */}
      <AbsoluteFill
        style={{
          background: `radial-gradient(ellipse 85% 55% at 46% 50%, ${palette.bgGlow} 0%, ${palette.bgBase}E6 56%, ${palette.bgBase}F7 100%)`,
          opacity: 0.92 + bassPulse * 0.08,
        }}
      />

      {/* Khung cửa sổ Editor trên đầu (trong Safe Zone TikTok) */}
      <div
        style={{
          position: "absolute",
          top: 184,
          left: 64,
          right: 150,
          display: "flex",
          flexDirection: "column",
          gap: 14,
          opacity: mainContentOpacity,
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "12px 18px",
            borderRadius: 14,
            backgroundColor: "rgba(13, 17, 27, 0.82)",
            border: "1px solid rgba(148, 163, 184, 0.16)",
            boxShadow: "0 12px 32px rgba(0, 0, 0, 0.45)",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
            {/* Nút traffic lights kiểu macOS */}
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <div style={{ width: 12, height: 12, borderRadius: 99, backgroundColor: "#FF5F56" }} />
              <div style={{ width: 12, height: 12, borderRadius: 99, backgroundColor: "#FFBD2E" }} />
              <div style={{ width: 12, height: 12, borderRadius: 99, backgroundColor: "#27C93F" }} />
            </div>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                fontFamily: "'JetBrains Mono', monospace",
                fontSize: 20,
                color: "#E2E8F0",
              }}
            >
              <span
                style={{
                  padding: "2px 7px",
                  borderRadius: 5,
                  backgroundColor: "rgba(56, 189, 248, 0.2)",
                  color: palette.method,
                  fontSize: 15,
                  fontWeight: 600,
                }}
              >
                TS
              </span>
              <span>{fileName}</span>
              <span style={{ color: palette.caretColor, fontSize: 16 }}>●</span>
            </div>
          </div>

          {seriesBadge ? (
            <span
              style={{
                fontFamily: "'JetBrains Mono', monospace",
                fontSize: 16,
                fontWeight: 600,
                letterSpacing: "1.5px",
                color: palette.method,
                opacity: 0.85,
              }}
            >
              {seriesBadge}
            </span>
          ) : null}
        </div>

        {/* Caption liên quan đến bài hát hiển thị ngay trên video kiểu Coder Note */}
        {cleanCaption ? (
          <div
            style={{
              padding: "13px 18px",
              borderRadius: 12,
              backgroundColor: "rgba(13, 17, 27, 0.62)",
              border: "1px solid rgba(121, 192, 255, 0.16)",
              borderLeft: `3.5px solid ${palette.method}`,
              boxShadow: "0 8px 24px rgba(0, 0, 0, 0.36)",
              opacity: capEnter,
            }}
          >
            <div
              style={{
                fontFamily: "'Be Vietnam Pro', sans-serif",
                fontSize: 25,
                fontWeight: 400,
                lineHeight: 1.46,
                color: "rgba(240, 246, 252, 0.94)",
                textShadow: "0 2px 12px rgba(0, 0, 0, 0.78)",
                textWrap: "balance",
              }}
            >
              “{cleanCaption}”
            </div>
          </div>
        ) : null}
      </div>

      {/* Sân khấu Code 3D nghiêng (Focal Center gọn trong Safe Zone) */}
      <div
        style={{
          position: "absolute",
          top: cleanCaption ? 365 : 290,
          bottom: 470,
          left: 42,
          right: 76,
          overflow: "hidden",
          display: "flex",
          alignItems: "center",
          justifyContent: "flex-start",
          opacity: mainContentOpacity,
          WebkitMaskImage:
            "linear-gradient(180deg, rgba(0,0,0,0) 0%, rgba(0,0,0,1) 18%, rgba(0,0,0,1) 80%, rgba(0,0,0,0) 100%)",
          maskImage:
            "linear-gradient(180deg, rgba(0,0,0,0) 0%, rgba(0,0,0,1) 18%, rgba(0,0,0,1) 80%, rgba(0,0,0,0) 100%)",
        }}
      >
        <div
          style={{
            width: "92%",
            position: "relative",
            transform: `perspective(1200px) rotateX(${rotX.toFixed(2)}deg) rotateY(${rotY.toFixed(2)}deg) rotateZ(${rotZ.toFixed(2)}deg) scale(${camScale.toFixed(4)})`,
            transformOrigin: "30% 50%",
            willChange: "transform",
          }}
        >
          {codeLines.map((cl, idx) => {
            const delta = idx - smoothIndex;
            const absDelta = Math.abs(delta);
            // Ẩn các dòng quá xa khung hình để tối ưu tốc độ render
            if (absDelta > 4.6) return null;

            const isActive = idx === activeLineIdx;
            const isPast = idx < activeLineIdx;
            const isHeaderOrFooter = cl.kind !== "lyric";

            // Dòng header luôn hiện đầy đủ; dòng lyric đã qua hiện đầy đủ; dòng hiện tại gõ từng ký tự
            const showAll =
              cl.kind === "header" ||
              isPast ||
              (cl.kind === "footer" && currentTime >= cl.start);

            const { rendered, isTypingNow, hasStarted } = sliceTypedTokens(
              cl.tokens,
              currentTime,
              showAll
            );

            // Dòng sắp tới chưa tới giờ gõ: chỉ hiện rất mờ nếu là dòng kế tiếp
            const isImmediateNext = idx === activeLineIdx + 1 && cl.kind === "lyric";
            if (!hasStarted && !showAll && !isImmediateNext) {
              return null;
            }

            const yOffset = delta * ROW_STEP;
            const opacity = isActive
              ? 1
              : isImmediateNext && !hasStarted
              ? 0.22
              : Math.max(0.14, 1 - absDelta * 0.26);

            // Độ mờ ống kính (Depth-of-Field) cho dòng trên/dưới (tắt khi isDraft để render siêu tốc)
            const blurPx =
              isDraft || isActive ? 0 : Math.min(4.2, Math.max(0, (absDelta - 0.35) * 1.35));

            return (
              <div
                key={`code-ln-${cl.lineNo}`}
                style={{
                  position: "absolute",
                  left: 0,
                  right: 0,
                  top: "50%",
                  boxSizing: "border-box",
                  transform: `translateY(${(yOffset - 42).toFixed(2)}px)`,
                  display: "flex",
                  alignItems: "flex-start",
                  gap: 16,
                  padding: "13px 36px 13px 16px",
                  borderRadius: 10,
                  backgroundColor: isActive ? palette.activeRowBg : "transparent",
                  borderLeft: isActive
                    ? `3.5px solid ${palette.activeRowBorder}`
                    : "3.5px solid transparent",
                  boxShadow: isActive
                    ? "0 8px 28px rgba(0, 0, 0, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.06)"
                    : "none",
                  opacity,
                  filter: blurPx > 0.1 ? `blur(${blurPx.toFixed(2)}px)` : undefined,
                  willChange: "transform, opacity",
                }}
              >
                {/* Số dòng giống VS Code */}
                <span
                  style={{
                    minWidth: 30,
                    textAlign: "right",
                    fontFamily: "'JetBrains Mono', monospace",
                    fontSize: 19,
                    lineHeight: 1.55,
                    color: isActive ? palette.method : palette.lineNum,
                    userSelect: "none",
                    flexShrink: 0,
                    paddingTop: 3,
                  }}
                >
                  {String(cl.lineNo).padStart(2, "0")}
                </span>

                {/* Nội dung dòng code có tô màu cú pháp */}
                <div
                  style={{
                    flex: 1,
                    minWidth: 0,
                    fontFamily: "'JetBrains Mono', 'Be Vietnam Pro', monospace",
                    fontSize: isHeaderOrFooter ? 21 : 26,
                    lineHeight: 1.48,
                    letterSpacing: "-0.015em",
                    whiteSpace: cl.kind === "header" ? "nowrap" : "pre-wrap",
                    overflow: cl.kind === "header" ? "hidden" : "visible",
                    textOverflow: cl.kind === "header" ? "ellipsis" : "clip",
                    wordBreak: "break-word",
                  }}
                >
                  {(!hasStarted && isImmediateNext ? cl.tokens.slice(0, 4) : rendered).map(
                    (tok, tIdx) => {
                      const txt: string =
                        "visibleText" in tok ? String(tok.visibleText) : tok.text;
                      return (
                        <span
                          key={tIdx}
                          style={{
                            color: tok.color,
                            fontStyle: tok.italic ? "italic" : "normal",
                            fontWeight: tok.bold ? 600 : 400,
                            textShadow:
                              isActive && tok.glow
                                ? palette.stringGlow
                                : "0 2px 10px rgba(0, 0, 0, 0.72)",
                          }}
                        >
                          {txt}
                        </span>
                      );
                    }
                  )}

                  {/* Con trỏ nhấp nháy ngay đầu chữ đang gõ */}
                  {isActive && (isTypingNow || caretBlinkOn) ? (
                    <span
                      style={{
                        display: "inline-block",
                        width: 4,
                        height: 36,
                        marginLeft: 3,
                        verticalAlign: "-6px",
                        borderRadius: 2,
                        backgroundColor: palette.caretColor,
                        boxShadow: palette.caretGlow,
                      }}
                    />
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </AbsoluteFill>
  );
};
