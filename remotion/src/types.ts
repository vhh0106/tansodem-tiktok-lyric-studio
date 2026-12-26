export type PresetId = "rainy-night" | "warm-sunset" | "minimal-film";
export type BgType = "image" | "video" | "gradient";
export type KenBurnsMode = "zoom-in" | "zoom-out" | "pan-left" | "pan-right";
export type AmbientFxType = "rain" | "bokeh" | "film-dust" | "none";
export type LyricMode = "word-glow" | "line-fade" | "code-editor";
export type WatermarkPosition = "bottom-safe" | "top-left";

export interface WordTiming {
  word: string;
  start: number;
  end: number;
}

export interface LyricLine {
  id: number;
  text: string;
  start: number;
  end: number;
  words: WordTiming[];
}

export interface CurrentJob {
  jobId: string;
  outputStem: string;
  songTitle: string;
  artist: string;
  showMetadata: boolean;
  preset: PresetId;
  mood_source?: string;
  image_query?: string;
  video_query?: string;
  fps: number;
  width: number;
  height: number;
  durationSec: number;
  audioTrimStartSec: number;
  audioPublicPath: string;
  bg_type: BgType;
  bgPublicPath: string;
  coverBgPublicPath?: string;
  bgDurationSec: number;
  bg_source?: string;
  bg_credit?: string;
  ken_burns: KenBurnsMode;
  bg_start_offset: number;
  bg_flip_x: boolean;
  ambient_fx: AmbientFxType;
  show_visualizer: boolean;
  lyric_mode: LyricMode;
  offset: number;
  lyricsSource: "align" | "transcribe" | "empty";
  lyrics: LyricLine[];
  // Series & Cover
  series_id?: string;
  episode?: number;
  series_badge?: string;
  show_series_badge?: boolean;
  requester?: string;
  export_cover?: boolean;
  cover_quote?: string;
  show_video_caption?: boolean;
  video_caption?: string;
  // Brand & Outro
  channel_handle?: string;
  has_logo?: boolean;
  logoPublicPath?: string;
  show_watermark?: boolean;
  watermark_position?: WatermarkPosition;
  watermark_opacity?: number;
  show_outro?: boolean;
  outro_duration?: number;
  outro_text?: string;
  // Performance / Draft flag
  is_draft?: boolean;
  [key: string]: unknown;
}
