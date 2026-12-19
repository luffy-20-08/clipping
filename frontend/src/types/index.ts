export type TemplateType =
  | 'auto'
  | 'auto_crop'
  | 'blurred_bg'
  | 'split_screen'
  | 'stacked_podcast'
  | 'gameplay_facecam'
  | 'pip'
  | 'zoom_punch'
  | 'speaker_tracking'
  | 'top_title_bar'
  | 'cinematic_bars'
  | 'progress_bar'
  | 'reaction_stack'
  | 'multi_cam'
  | 'squad';

export type TemplateCategory = 'all' | 'general' | 'gaming' | 'podcast' | 'reaction';

export type SubtitleStyle =
  | 'hormozi'
  | 'beast_mode'
  | 'educational_pill'
  | 'dimmed_karaoke'
  | 'karaoke_glow'
  | 'typewriter'
  | 'comic_pop'
  | 'retro_yellow'
  | 'gradient_pop'
  | 'emoji_auto'
  | 'one_word'
  | 'sentence_box'
  | 'minimalist'
  | 'bold_neon'
  | 'streamer_phrase';

export interface ClipSettings {
  clipCount: number;
  duration: number | 'auto';
  /** Length range: each clip gets its own length between minDuration and maxDuration. */
  useRange?: boolean;
  minDuration?: number;
  maxDuration?: number;
  /** First concrete pick (used for display / single-pick compatibility). */
  template: TemplateType;
  subtitleStyle: SubtitleStyle;
  /** Ticked layouts: one = always that, several = best fit per clip, ['auto'] = best fit from all. */
  templates: TemplateType[];
  /** Ticked caption styles, same rules as templates. */
  subtitleStyles: (SubtitleStyle | 'auto')[];
  fontSize: number;
  textColor?: string;
  highlightColor?: string;
  /** True once the user picks a color; otherwise the subtitle style's own colors are used. */
  customColors?: boolean;
  chatLogPath?: string;
  chatFileId?: string;
  enableFaceTracking?: boolean;
  removeSilence?: boolean;
  // Advanced options
  enableProgressBar?: boolean;
  progressBarColor?: string;
  hookTitle?: string;
  ctaText?: string;
  pipCorner?: 'bottom_right' | 'bottom_left' | 'top_right' | 'top_left';
  /** Where the facecam sits in the source stream; 'auto' detects it per clip. */
  facecamPosition?: 'auto' | 'top_left' | 'top_right' | 'bottom_left' | 'bottom_right';
  facecamRatio?: number;
  bgMusic?: boolean;
  sfxCuts?: boolean;
  /** 'auto' = a style that fits each clip, or one fixed style. */
  musicMood?:
    | 'auto' | 'hype' | 'gaming' | 'suspense' | 'chill' | 'funny' | 'epic' | 'edm'
    | 'calm' | 'peaceful' | 'satisfying' | 'dreamy' | 'acoustic' | 'piano'
    | 'vice_city' | 'west_coast';
  sfxLevel?: 'light' | 'normal' | 'lots';
  profanityCensor?: boolean;
  /** Automatically polish new reels (peak-synced SFX, hook overlay, audio mood). */
  reelAgent?: boolean;
  /** Put a 1.2 s teaser of the clip's biggest moment at the start (backend pipeline/teaser.py). */
  hookTeaser?: boolean;
  /** Sharpen small webcams in facecam layouts with AI (backend pipeline/upscale.py). */
  aiUpscale?: boolean;
  /** auto: Hindi / Hinglish speech is captioned in Hinglish (Latin letters); english; hinglish. */
  captionLanguage?: 'auto' | 'english' | 'hinglish';
  watermarkUrl?: string;
  customFontName?: string;
  maxQuality?: '720p' | '1080p' | 'Best';
  cookiesFromBrowser?: string;
  cookiesFile?: string;
}

/** Live session stats sent by the backend with every update (job.live). */
export interface LiveStats {
  url: string;
  title: string;
  platform: string;
  phase: 'connecting' | 'recording' | 'finishing' | 'done' | 'failed' | string;
  started_at: number;
  ended_at: number | null;
  recorded_sec: number;
  chat_messages: number;
  chat_rate: number;
  chat_baseline: number;
  spikes_detected: number;
  spikes_waiting: number;
  clips_made: number;
  clips_failed: number;
  clip_seconds: number;
  clip_duration: number;
  min_clip_duration: number;
  activity: string;
  stop_reason: string;
  events: { at: number; stream_time: string; kind: string; text: string }[];
}

export interface ClipOutput {
  id: string;
  title: string;
  duration: number;
  highlightScore: number;
  transcript: string;
  videoUrl: string;
  downloadUrl: string;
  template: string;
  subtitleStyle: string;
  tokensUsed?: number;
  source?: 'ai_highlight' | 'chat_reaction' | string;
  low_quality_warning?: string;
  /** Live clips: when the chat spike happened, H:MM:SS into the recording. */
  streamTime?: string;
  /** Live clips: why chat counted as a spike, e.g. "'w' spammed by 37 viewers". */
  chatSpikeReason?: string;
  /** When several styles were ticked or Auto: what the clip looked like, e.g. "facecam overlay, hype moment". */
  styleReason?: string;
  /** Ready-to-post title (suspense hook), description (with hashtags) and thumbnail image. */
  postTitle?: string;
  /** Reel format: the hook caption burned into the clip, and 3 other options. */
  hookCaption?: string;
  altHooks?: string[];
  postDescription?: string;
  hashtags?: string[];
  thumbnailUrl?: string;
  /** The clip kept its original footage, so it can be edited (other layout, captions, music...). */
  editable?: boolean;
  editedAt?: string;
  agentNotes?: string[];
  /** Clipping campaign this clip was made for, with its rules checklist. */
  campaign?: {
    id: string;
    title?: string;
    source_name?: string;
    url?: string | null;
    rate_per_1k?: number | null;
    checks?: { rule: string; ok: boolean | null; note?: string }[];
  };
}

export interface JobStatus {
  jobId: string;
  status:
    | 'queued'
    | 'live_recording'
    | 'downloading'
    | 'extracting_audio'
    | 'transcribing'
    | 'detecting_highlights'
    | 'rendering'
    | 'completed'
    | 'failed';
  progress: number;
  stage: string;
  clips: ClipOutput[];
  tokensUsed?: number;
  tokensRemaining?: number;
  error?: string;
  errorMessage?: string;
}

export interface SystemStatus {
  ffmpegAvailable: boolean;
  hardwareAccel: string;
  device: string;
  ollamaAvailable: boolean;
}

export interface TokenStatus {
  tokens_remaining: number;
  total_allocated: number;
  tokens_used_total: number;
  jobs_processed: number;
}

/** GET /api/social/insights: one platform's numbers (tokens never included). */
export type InsightsPlatform = 'youtube' | 'instagram';

export interface InsightsExtraState {
  /** ok | reconnect (permission missing) | api_disabled (YouTube Analytics API off) | error */
  state: 'ok' | 'reconnect' | 'api_disabled' | 'error';
  message?: string | null;
  enable_url?: string;
  permission?: string;
}

export interface InsightsItem {
  platform: InsightsPlatform;
  /** connected account (channel / Instagram) the post is on */
  account_id?: string;
  account?: string | null;
  post_id: string;
  url?: string | null;
  title?: string | null;
  published_at?: string | null;
  thumbnail?: string | null;
  duration_sec?: number | null;
  privacy?: string | null;
  views?: number | null;
  likes?: number | null;
  comments?: number | null;
  shares?: number | null;
  saved?: number | null;
  reach?: number | null;
  watch_minutes?: number | null;
  watch_time_sec?: number | null;
  avg_view_sec?: number | null;
  avg_view_pct?: number | null;
  /** our library clip, when this post came from the post queue */
  clip_id?: string | null;
  clip_in_library?: boolean;
  hook?: string | null;
}

export interface TokenHealth {
  source?: string;
  host?: string;
  issued_at?: string | null;
  age_days?: number | null;
  expires_in_days?: number | null;
  max_age_days?: number;
  warn_threshold_days?: number;
  warning?: string | null;
  expired?: boolean;
  auto_refreshable?: boolean;
}

export interface InsightsPlatformData {
  connected: boolean;
  account_id?: string;
  name?: string | null;
  state: 'ok' | 'not_connected' | 'reconnect' | 'error';
  message?: string | null;
  totals: Record<string, number | null> | null;
  analytics: InsightsExtraState | null;
  token_health?: TokenHealth | null;
  items: InsightsItem[];
  /** one block per connected account (the top level adds them up) */
  accounts?: InsightsPlatformData[];
}

export interface InsightsData {
  youtube: InsightsPlatformData;
  instagram: InsightsPlatformData;
  updated_at: string;
  cache_sec: number;
  cached: boolean;
}
