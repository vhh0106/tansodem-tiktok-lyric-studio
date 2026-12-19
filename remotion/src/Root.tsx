import React from "react";
import { Composition, Still } from "remotion";
import currentJobData from "./data/current_job.json";
import { TikTokCover } from "./TikTokCover";
import { TikTokLyricVideo } from "./TikTokLyricVideo";
import { CurrentJob } from "./types";

const fallbackJob = currentJobData as unknown as CurrentJob;

export const RemotionRoot: React.FC = () => {
  const defaultFps = fallbackJob.fps || 30;
  const defaultWidth = fallbackJob.width || 1080;
  const defaultHeight = fallbackJob.height || 1920;
  const defaultDuration = Math.max(
    defaultFps,
    Math.round((fallbackJob.durationSec || 10) * defaultFps)
  );

  return (
    <>
      <Composition
        id="TikTokLyric"
        component={TikTokLyricVideo}
        durationInFrames={defaultDuration}
        fps={defaultFps}
        width={defaultWidth}
        height={defaultHeight}
        defaultProps={fallbackJob}
        calculateMetadata={({ props }) => {
          const fps = Number(props.fps) || 30;
          const durSec = Number(props.durationSec) || 10;
          return {
            fps,
            width: Number(props.width) || 1080,
            height: Number(props.height) || 1920,
            durationInFrames: Math.max(fps, Math.round(durSec * fps)),
          };
        }}
      />

      <Still
        id="TikTokCover"
        component={TikTokCover}
        width={1080}
        height={1920}
        defaultProps={fallbackJob}
      />
    </>
  );
};
