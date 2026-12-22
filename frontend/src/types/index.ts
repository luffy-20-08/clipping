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
  useRange?: boolean;
  minDuration?: number;
  maxDuration?: number;
  template: TemplateType;
  subtitleStyle: SubtitleStyle;
  templates: TemplateType[];
  subtitleStyles: (SubtitleStyle | 'auto')[];
  fontSize: number;
  textColor?: string;
  highlightColor?: string;
  customColors?: boolean;
  chatLogPath?: string;
  chatFileId?: string;
  enableFaceTracking?: boolean;
  removeSilence?: boolean;
  enableProgressBar?: boolean;
  progressBarColor?: string;
  hookTitle?: string;
  ctaText?: string;
  pipCorner?: 'bottom_right' | 'bottom_left' | 'top_right' | 'top_left';
  facecamPosition?: 'auto' | 'top_left' | 'top_right' | 'bottom_left' | 'bottom_right';
  facecamRatio?: number;
  bgMusic?: boolean;
  sfxCuts?: boolean;
  musicMood?:
    | 'auto'
    | 'hype'
    | 'gaming'
    | 'suspense'
    | 'chill'
    | 'funny'
    | 'epic'
    | 'edm'
    | 'calm'
    | 'peaceful'
    | 'satisfying'
    | 'dreamy'
    | 'acoustic'
    | 'piano'
    | 'vice_city'
    | 'west_coast';
  sfxLevel?: 'light' | 'normal' | 'lots';
  profanityCensor?: boolean;
  reelAgent?: boolean;
  hookTeaser?: boolean;
  aiUpscale?: boolean;
  captionLanguage?: 'auto' | 'english' | 'hinglish';
  watermarkUrl?: string;
  customFontName?: string;
  maxQuality?: '720p' | '1080p' | 'Best';
  cookiesFromBrowser?: string;
  cookiesFile?: string;
}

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
  streamTime?: string;
  chatSpikeReason?: string;
  styleReason?: string;
  postTitle?: string;
  hookCaption?: string;
  altHooks?: string[];
  postDescription?: string;
  hashtags?: string[];
  thumbnailUrl?: string;
  editable?: boolean;
  editedAt?: string;
  agentNotes?: string[];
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

export type InsightsPlatform = 'youtube' | 'instagram';

export interface InsightsExtraState {
  state: 'ok' | 'reconnect' | 'api_disabled' | 'error';
  message?: string | null;
  enable_url?: string;
  permission?: string;
}

export interface InsightsItem {
  platform: InsightsPlatform;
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
  accounts?: InsightsPlatformData[];
}

export interface InsightsData {
  youtube: InsightsPlatformData;
  instagram: InsightsPlatformData;
  updated_at: string;
  cache_sec: number;
  cached: boolean;
}

// ---------------------------------------------------------------------------
// Agent-First Reels Intelligence, Training Readiness, Rules & Draft Publishing
// ---------------------------------------------------------------------------

export interface TrainingTargetItem {
  id: string;
  label: string;
  current: number;
  target: number;
  ideal_max?: number;
  met: boolean;
  note?: string;
}

export interface TrainingReadiness {
  counts: {
    posted_reels: number;
    local_reels: number;
    reels_with_48h_metrics: number;
    reels_missing_source_video: number;
    reels_missing_transcript: number;
  };
  details: {
    matched_local_reels: number;
    unlinked_sample_exports: number;
    analyzed_reels: number;
    total_known_reels: number;
    with_source_video: number;
    with_transcript: number;
    with_caption_and_time: number;
    has_high_low_mix: boolean;
    missing_source_ids: string[];
    missing_transcript_ids: string[];
  };
  progress_percent: number;
  targets: TrainingTargetItem[];
  samples_dir: string;
  samples_folders: { exports: string; sources: string; metadata: string };
  drop_instructions: string;
}

export interface FeatureGroupSummary {
  count?: number;
  analyzed_count?: number;
  sample_hooks?: string[];
  avg_hook_words?: number | null;
  avg_word_count?: number | null;
  avg_cuts_per_minute?: number | null;
  avg_length_seconds?: number | null;
  avg_caption_density?: number | null;
  avg_loudness_lufs?: number | null;
  /** Share of analyzed reels with music, 0 to 1. */
  music_present_rate?: number | null;
  avg_silence_ratio?: number | null;
}

export interface FeatureInsights {
  analyzed_count: number;
  total_reels: number;
  top?: FeatureGroupSummary;
  bottom?: FeatureGroupSummary;
  eligible_top?: FeatureGroupSummary;
  eligible_bottom?: FeatureGroupSummary;
}

export interface ReelsBriefRow {
  post_id: string;
  clip_id?: string | null;
  url?: string | null;
  title: string;
  hook_type?: string | null;
  caption_style?: string | null;
  hashtag_count?: number | null;
  duration_sec?: number | null;
  length_bucket?: string | null;
  published_at?: string | null;
  posting_hour?: number | null;
  age_hours?: number | null;
  eligible_48h?: boolean;
  views?: number | null;
  reach?: number | null;
  watch_time_sec?: number | null;
  avg_watch_sec?: number | null;
  shares?: number | null;
  saved?: number | null;
  comments?: number | null;
  performance_score?: number | null;
}

export interface ReelsPatternGroup {
  count?: number;
  common_hook_type?: string | null;
  avg_duration_sec?: number | null;
  common_length_bucket?: string | null;
  common_caption_style?: string | null;
  avg_hashtag_count?: number | null;
  common_posting_hours?: number[];
  common_posting_weekdays?: string[];
  avg_views?: number | null;
  avg_reach?: number | null;
  avg_watch_sec?: number | null;
  avg_shares?: number | null;
  avg_saved?: number | null;
  avg_comments?: number | null;
}

export interface RuleGate {
  min_eligible_reels: number;
  min_age_hours: number;
  eligible_count: number;
  total_count: number;
  unlocked: boolean;
  message: string;
}

export interface ReelsAnalyticsReport {
  generated_at: string;
  total_reels: number;
  eligible_48h_reels: number;
  rule_gate: RuleGate;
  top_reels: ReelsBriefRow[];
  bottom_reels: ReelsBriefRow[];
  patterns: {
    top: ReelsPatternGroup;
    bottom: ReelsPatternGroup;
    eligible_top?: ReelsPatternGroup;
    eligible_bottom?: ReelsPatternGroup;
  };
  feature_insights?: FeatureInsights | null;
  suggested_posting_time: string;
  csv_path?: string;
  db_path?: string;
}

export interface ReelsSyncResponse {
  instagram_state?: string | null;
  instagram_message?: string | null;
  instagram_analytics?: InsightsExtraState | null;
  token_health?: TokenHealth | null;
  synced_count: number;
  report: ReelsAnalyticsReport;
  rules?: {
    rules_path: string;
    unlocked: boolean;
    eligible_count: number;
    min_eligible_reels: number;
  };
  feature_insights?: FeatureInsights | null;
  training_readiness?: TrainingReadiness | null;
}

export interface ReelsAnalysisItem {
  post_id: string;
  clip_id?: string | null;
  title?: string | null;
  hook?: string | null;
  url?: string | null;
  published_at?: string | null;
  eligible_48h?: boolean;
  views?: number | null;
  reach?: number | null;
  likes?: number | null;
  comments?: number | null;
  shares?: number | null;
  saved?: number | null;
  avg_watch_sec?: number | null;
  performance_score?: number | null;
  local_file_path?: string | null;
  source_video_path?: string | null;
  file_origin?: string | null;
  hook_text?: string | null;
  transcript?: string | null;
  word_count?: number | null;
  cuts_per_minute?: number | null;
  length_seconds?: number | null;
  caption_density?: number | null;
  loudness_lufs?: number | null;
  music_present?: boolean | number | null;
  music_confidence?: number | null;
  silence_ratio?: number | null;
  language?: string | null;
  analyzed_at?: string | null;
  analysis_error?: string | null;
}

export interface ReelsAnalysisResponse {
  items?: ReelsAnalysisItem[];
  reels?: ReelsAnalysisItem[];
  analyzed_count?: number;
  total_reels?: number;
  feature_insights?: FeatureInsights | null;
}

export interface RunReelsAnalysisResponse {
  total_targets: number;
  analyzed: number;
  skipped: number;
  downloaded: number;
  failed: number;
  missing_media: number;
  feature_insights?: FeatureInsights | null;
}

export interface RuleItem {
  id: string;
  text: string;
}

export interface ReelsRulesResponse {
  rules_path: string;
  exists: boolean;
  content: string;
  approved_rules: string;
  approved_list?: RuleItem[];
  suggested_list?: RuleItem[];
  rule_gate: RuleGate;
}

export interface ReelDraftOption {
  index: number;
  label: string;
  style: string;
  caption: string;
  hashtags: string[];
  full_caption: string;
}

export interface ReelDraft {
  id: string;
  clip_id?: string | null;
  reel_path: string;
  title?: string | null;
  options: ReelDraftOption[];
  selected_option: number;
  approved_caption?: string | null;
  suggested_time?: string | null;
  suggested_hhmm?: string | null;
  suggested_reason?: string | null;
  approved_time?: string | null;
  status: 'draft' | 'approved' | 'publishing' | 'published' | 'failed' | 'rejected';
  account_id?: string | null;
  publish_status?: string | null;
  post_id?: string | null;
  permalink?: string | null;
  error?: string | null;
  created_at: string;
  approved_at?: string | null;
  published_at?: string | null;
}

export interface DraftsQuota {
  daily_cap: number;
  posts_today: number;
  remaining_today: number;
  api_limit?: { quota_usage: number; quota_total: number; quota_remaining: number } | null;
  api_limit_error?: string | null;
}

export interface PublishLogEntry {
  id: number;
  draft_id?: string | null;
  clip_id?: string | null;
  reel_path?: string | null;
  account_id?: string | null;
  caption_used?: string | null;
  suggested_time?: string | null;
  container_id?: string | null;
  post_id?: string | null;
  permalink?: string | null;
  publish_status?: string | null;
  result_status: string;
  error?: string | null;
  logged_at: string;
}

export interface ReelsDraftsResponse {
  drafts: ReelDraft[];
  quota: DraftsQuota;
  logs: PublishLogEntry[];
}

export type SocialPlatform = 'youtube' | 'instagram';

export interface ConnectedAccount {
  id: string;
  platform: SocialPlatform;
  name?: string | null;
  connected_at?: string | null;
  source?: string;
  token_health?: TokenHealth | null;
}

export interface SocialAccountStatus {
  connected: boolean;
  name?: string | null;
  connected_at?: string | null;
  has_client?: boolean;
  redirect_uri?: string;
  graph_version?: string;
  token_health?: TokenHealth | null;
  accounts?: ConnectedAccount[];
}

export type SocialAccountsResponse = Record<SocialPlatform, SocialAccountStatus>;

export interface PlatformPostResult {
  status: 'posted' | 'failed' | 'draft';
  platform?: SocialPlatform;
  account?: string;
  url?: string;
  draft_id?: string;
  note?: string | null;
  error?: string;
  at?: string;
}

export interface QueueItem {
  id: string;
  clip_id: string;
  clip_title: string;
  platforms: SocialPlatform[];
  accounts?: string[];
  title: string;
  caption: string;
  hashtags: string[];
  status: 'queued' | 'posting' | 'posted' | 'partial' | 'failed' | 'draft';
  approved_draft_id?: string | null;
  approved_at?: string | null;
  error?: string | null;
  added_at: string;
  posted_at?: string;
  results?: Record<string, PlatformPostResult | undefined>;
  campaign?: { id: string; title?: string; source_name?: string; url?: string | null } | null;
}

export interface QueueSchedule {
  enabled: boolean;
  times: string[];
  platforms: SocialPlatform[];
  accounts?: string[] | null;
  youtube_privacy: 'public' | 'unlisted' | 'private';
  queue_edits_by_default: boolean;
  draft_mode?: boolean;
}

export interface QueueState {
  items: QueueItem[];
  schedule: QueueSchedule;
  next_slot: string | null;
}

export interface PostQueueAddResponse {
  id?: string;
  draft_mode?: boolean;
  draft?: ReelDraft | null;
  queue_item?: QueueItem | null;
  status?: string;
}
