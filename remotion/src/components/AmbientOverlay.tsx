import React, { useMemo } from "react";
import { AbsoluteFill, random, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { PresetStyle } from "../presets";
import { AmbientFxType } from "../types";

interface AmbientOverlayProps {
  fx: AmbientFxType;
  preset: PresetStyle;
  isDraft?: boolean;
}

interface RainDrop {
  id: number;
  x0: number;
  y0: number;
  length: number;
  width: number;
  speedY: number;
  opacity: number;
}

interface BokehOrb {
  id: number;
  x0: number;
  y0: number;
  size: number;
  speedY: number;
  swayAmp: number;
  swayFreq: number;
  phase: number;
  maxOpacity: number;
}

interface DustSpeck {
  id: number;
  x0: number;
  y0: number;
  size: number;
  speedY: number;
  swayAmp: number;
  swayFreq: number;
  phase: number;
  maxOpacity: number;
}

export const AmbientOverlay: React.FC<AmbientOverlayProps> = ({ fx, preset, isDraft = false }) => {
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const timeSec = frame / fps;

  // Giảm 50% số lượng hạt khi xuất nháp 720p (is_draft === true) để tối đa tốc độ render
  const rainCount = isDraft ? 34 : 68;
  const rainBokehCount = isDraft ? 4 : 8;
  const sunsetBokehCount = isDraft ? 11 : 22;
  const dustCount = isDraft ? 14 : 28;

  // 1. Rainy Night: vệt mưa chéo 12 độ + đốm bokeh viền mềm bằng radial-gradient (KHÔNG dùng filter: blur)
  const rainDrops = useMemo<RainDrop[]>(() => {
    const list: RainDrop[] = [];
    for (let i = 0; i < rainCount; i++) {
      const depth = random(`rain-depth-${i}`);
      list.push({
        id: i,
        x0: random(`rain-x-${i}`) * (width + 420) - 210,
        y0: random(`rain-y-${i}`) * (height + 200) - 100,
        length: 24 + depth * 54,
        width: 0.9 + depth * 0.95,
        speedY: 540 + depth * 700,
        opacity: 0.08 + depth * 0.19,
      });
    }
    return list;
  }, [rainCount, width, height]);

  const rainBokehs = useMemo<BokehOrb[]>(() => {
    const list: BokehOrb[] = [];
    for (let i = 0; i < rainBokehCount; i++) {
      list.push({
        id: i,
        x0: random(`rb-x-${i}`) * width,
        y0: random(`rb-y-${i}`) * height,
        size: 110 + random(`rb-s-${i}`) * 150,
        speedY: 4 + random(`rb-vy-${i}`) * 8,
        swayAmp: 10 + random(`rb-sa-${i}`) * 18,
        swayFreq: 0.2 + random(`rb-sf-${i}`) * 0.3,
        phase: random(`rb-ph-${i}`) * Math.PI * 2,
        maxOpacity: 0.12 + random(`rb-op-${i}`) * 0.14,
      });
    }
    return list;
  }, [rainBokehCount, width, height]);

  // 2. Warm Sunset: đốm sáng tròn mờ vàng ấm bằng radial-gradient (mix-blend-mode: screen)
  const sunsetBokehs = useMemo<BokehOrb[]>(() => {
    const list: BokehOrb[] = [];
    for (let i = 0; i < sunsetBokehCount; i++) {
      list.push({
        id: i,
        x0: random(`sb-x-${i}`) * width,
        y0: random(`sb-y-${i}`) * height,
        size: 56 + random(`sb-s-${i}`) * 124,
        speedY: 16 + random(`sb-vy-${i}`) * 28,
        swayAmp: 16 + random(`sb-sa-${i}`) * 30,
        swayFreq: 0.22 + random(`sb-sf-${i}`) * 0.42,
        phase: random(`sb-ph-${i}`) * Math.PI * 2,
        maxOpacity: 0.18 + random(`sb-op-${i}`) * 0.24,
      });
    }
    return list;
  }, [sunsetBokehCount, width, height]);

  // 3. Minimal Film: hạt bụi sáng mềm bằng radial-gradient + texture grain.png tĩnh (KHÔNG dùng SVG feTurbulence)
  const filmDust = useMemo<DustSpeck[]>(() => {
    const list: DustSpeck[] = [];
    for (let i = 0; i < dustCount; i++) {
      list.push({
        id: i,
        x0: random(`fd-x-${i}`) * width,
        y0: random(`fd-y-${i}`) * height,
        size: 5 + random(`fd-s-${i}`) * 9,
        speedY: 12 + random(`fd-vy-${i}`) * 22,
        swayAmp: 14 + random(`fd-sa-${i}`) * 26,
        swayFreq: 0.25 + random(`fd-sf-${i}`) * 0.45,
        phase: random(`fd-ph-${i}`) * Math.PI * 2,
        maxOpacity: 0.22 + random(`fd-op-${i}`) * 0.36,
      });
    }
    return list;
  }, [dustCount, width, height]);

  if (fx === "none") {
    return null;
  }

  if (fx === "rain") {
    const slantTan = Math.tan((12 * Math.PI) / 180);
    return (
      <AbsoluteFill style={{ pointerEvents: "none", overflow: "hidden" }}>
        {rainBokehs.map((b) => {
          const rawY = b.y0 - timeSec * b.speedY;
          const y = ((rawY % (height + 260)) + (height + 260)) % (height + 260) - 130;
          const x = b.x0 + Math.sin(timeSec * b.swayFreq + b.phase) * b.swayAmp;
          const pulse = 0.45 + 0.55 * Math.sin(timeSec * 0.8 + b.phase);
          return (
            <div
              key={`rb-${b.id}`}
              style={{
                position: "absolute",
                left: 0,
                top: 0,
                width: b.size,
                height: b.size,
                borderRadius: "50%",
                background: `radial-gradient(circle, rgba(186, 230, 253, 0.48) 0%, rgba(147, 197, 253, 0.16) 44%, rgba(147, 197, 253, 0) 72%)`,
                opacity: b.maxOpacity * pulse,
                transform: `translate3d(${(x - b.size / 2).toFixed(1)}px, ${(y - b.size / 2).toFixed(1)}px, 0)`,
                mixBlendMode: "screen",
                willChange: "transform, opacity",
              }}
            />
          );
        })}

        {rainDrops.map((d) => {
          const travelY = timeSec * d.speedY;
          const y = ((d.y0 + travelY) % (height + 220)) - 110;
          const x =
            (((d.x0 - travelY * slantTan) % (width + 420)) + (width + 420)) % (width + 420) - 210;
          return (
            <div
              key={`rd-${d.id}`}
              style={{
                position: "absolute",
                left: 0,
                top: 0,
                width: d.width,
                height: d.length,
                borderRadius: 99,
                background: `linear-gradient(180deg, rgba(210, 232, 255, 0) 0%, rgba(215, 236, 255, ${d.opacity.toFixed(3)}) 78%, rgba(240, 248, 255, ${(d.opacity * 1.15).toFixed(3)}) 100%)`,
                transform: `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0) rotate(12deg)`,
                willChange: "transform",
              }}
            />
          );
        })}
      </AbsoluteFill>
    );
  }

  if (fx === "bokeh") {
    return (
      <AbsoluteFill style={{ pointerEvents: "none", overflow: "hidden", mixBlendMode: "screen" }}>
        {sunsetBokehs.map((b) => {
          const rawY = b.y0 - timeSec * b.speedY;
          const y = ((rawY % (height + 240)) + (height + 240)) % (height + 240) - 120;
          const x = b.x0 + Math.sin(timeSec * b.swayFreq + b.phase) * b.swayAmp;
          const pulse = 0.5 + 0.5 * Math.sin(timeSec * (0.65 + b.swayFreq) + b.phase);
          return (
            <div
              key={`sb-${b.id}`}
              style={{
                position: "absolute",
                left: 0,
                top: 0,
                width: b.size,
                height: b.size,
                borderRadius: "50%",
                background: `radial-gradient(circle, rgba(254, 240, 199, 0.72) 0%, rgba(251, 191, 36, 0.28) 42%, rgba(251, 191, 36, 0) 74%)`,
                opacity: b.maxOpacity * pulse,
                transform: `translate3d(${(x - b.size / 2).toFixed(1)}px, ${(y - b.size / 2).toFixed(1)}px, 0)`,
                willChange: "transform, opacity",
              }}
            />
          );
        })}
      </AbsoluteFill>
    );
  }

  // Minimal Film: dùng texture tĩnh grain.png dịch backgroundPosition tất định theo frame (siêu nhẹ)
  const grainStep = Math.floor(frame / 2);
  const grainOffsetX = Math.floor(random(`gx-${grainStep}`) * 256);
  const grainOffsetY = Math.floor(random(`gy-${grainStep}`) * 256);

  return (
    <AbsoluteFill style={{ pointerEvents: "none", overflow: "hidden" }}>
      <AbsoluteFill
        style={{
          backgroundImage: `url('${staticFile("fx/grain.png")}')`,
          backgroundRepeat: "repeat",
          backgroundPosition: `${grainOffsetX}px ${grainOffsetY}px`,
          opacity: 0.085,
          mixBlendMode: "overlay",
          willChange: "background-position",
        }}
      />

      {filmDust.map((p) => {
        const rawY = p.y0 - timeSec * p.speedY;
        const y = ((rawY % (height + 60)) + (height + 60)) % (height + 60) - 30;
        const x = p.x0 + Math.sin(timeSec * p.swayFreq + p.phase) * p.swayAmp;
        const twinkle = 0.45 + 0.55 * Math.sin(timeSec * (0.7 + p.swayFreq) + p.phase * 1.4);
        return (
          <div
            key={`fd-${p.id}`}
            style={{
              position: "absolute",
              left: 0,
              top: 0,
              width: p.size,
              height: p.size,
              borderRadius: "50%",
              background: `radial-gradient(circle, ${preset.particleColor} 0%, ${preset.particleGlow} 40%, rgba(255,255,255,0) 74%)`,
              opacity: p.maxOpacity * twinkle,
              transform: `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0)`,
              willChange: "transform, opacity",
            }}
          />
        );
      })}
    </AbsoluteFill>
  );
};
