import { ClipOutput, ClipSettings as ClipSettingsType, TemplateCategory } from '@/types';
import { LibraryClipRecord } from '@/lib/api';
import { SUBTITLE_STYLE_COLORS } from '@/lib/registries';

export const BACKEND_URL = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';

export interface SelectedVideo {
  fileId?: string;
  filePath?: string;
  fileName: string;
  fileSize?: number;
}

export interface ToastNotice {
  id: string;
  type: 'success' | 'error' | 'info';
  title: string;
  message?: string;
}

export const TEMPLATE_CATEGORIES: { id: TemplateCategory; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'general', label: 'General' },
  { id: 'gaming', label: 'Gaming' },
  { id: 'podcast', label: 'Podcast' },
  { id: 'reaction', label: 'Reaction' },
];

export const MUSIC_STYLES: { id: NonNullable<ClipSettingsType['musicMood']>; label: string; hint: string }[] = [
  { id: 'auto', label: 'Auto', hint: 'Fits each clip' },
  { id: 'hype', label: 'Hype', hint: 'Trap beat' },
  { id: 'gaming', label: 'Gaming', hint: 'Chiptune' },
  { id: 'vice_city', label: 'Vice City', hint: 'Night drive' },
  { id: 'west_coast', label: 'West Coast', hint: 'Cruise beat' },
  { id: 'edm', label: 'EDM', hint: 'Club pulse' },
  { id: 'suspense', label: 'Suspense', hint: 'Tension' },
  { id: 'funny', label: 'Funny', hint: 'Bouncy' },
  { id: 'chill', label: 'Chill', hint: 'Lo-fi' },
  { id: 'epic', label: 'Epic', hint: 'Cinematic' },
  { id: 'calm', label: 'Calm', hint: 'Soft piano' },
  { id: 'peaceful', label: 'Peaceful', hint: 'Ambient' },
  { id: 'satisfying', label: 'Satisfying', hint: 'Marimba' },
  { id: 'dreamy', label: 'Dreamy', hint: 'Lush pads' },
  { id: 'acoustic', label: 'Acoustic', hint: 'Guitar' },
  { id: 'piano', label: 'Piano', hint: 'Solo keys' },
];

export const LENGTH_MIN = 10;
export const LENGTH_MAX = 120;
export const AUTO_LENGTH: [number, number] = [7, 30];
export const MAX_CLIPS = 30;

export const DEFAULT_SETTINGS: ClipSettingsType = {
  clipCount: 3,
  duration: 60,
  useRange: false,
  minDuration: 15,
  maxDuration: 60,
  template: 'auto',
  subtitleStyle: 'hormozi',
  templates: ['auto'],
  subtitleStyles: ['hormozi'],
  fontSize: 32,
  textColor: SUBTITLE_STYLE_COLORS.hormozi.text,
  highlightColor: SUBTITLE_STYLE_COLORS.hormozi.highlight,
  customColors: false,
  enableFaceTracking: true,
  removeSilence: true,
  enableProgressBar: false,
  progressBarColor: '#FFC20E',
  hookTitle: '',
  ctaText: 'FOLLOW FOR MORE',
  pipCorner: 'bottom_right',
  facecamPosition: 'auto',
  facecamRatio: 0.4,
  bgMusic: false,
  sfxCuts: false,
  musicMood: 'auto',
  sfxLevel: 'normal',
  profanityCensor: false,
  reelAgent: true,
  hookTeaser: true,
  aiUpscale: true,
  captionLanguage: 'auto',
  watermarkUrl: '',
  customFontName: '',
  maxQuality: '1080p',
  cookiesFromBrowser: 'none',
  cookiesFile: '',
};

export function failureAdvice(detail: string): string | undefined {
  const lower = detail.toLowerCase();
  if (/\b(age[- ]restricted|age[- ]verification|confirm your age|inappropriate for some users)\b/i.test(detail)) {
    return 'This video is age-restricted. Use a public video, or download it and choose the file instead.';
  }
  if (lower.includes('unavailable') || lower.includes('private')) {
    return 'Open the link in a private browser window. If it does not play there, use another link.';
  }
  if (lower.includes('geo') || lower.includes('country') || lower.includes('blocked')) {
    return 'This video is blocked in your country. Use another link or a video file.';
  }
  if (lower.includes('cuda') || lower.includes('nvidia') || lower.includes('cublas')) {
    return 'The graphics card could not be used. Close other heavy apps and try again. If it keeps failing, update the NVIDIA driver.';
  }
  if (lower.includes('ffmpeg')) {
    return 'Making the video failed. Try again, or try another layout. If it keeps failing, the reason is in the backend window.';
  }
  return undefined;
}

export function toClipOutput(c: LibraryClipRecord): ClipOutput {
  const abs = (u?: string) => (!u ? '' : u.startsWith('http') ? u : `${BACKEND_URL}${u}`);
  return {
    id: c.id,
    title: c.title || 'Clip',
    duration: typeof c.duration === 'number' ? c.duration : 60,
    highlightScore: c.highlight_score ?? 9.0,
    transcript: c.transcript || '',
    videoUrl: abs(c.video_url || `/api/clips/${c.id}/stream`) + (c.edited_at ? `?v=${encodeURIComponent(c.edited_at)}` : ''),
    downloadUrl: abs(c.download_url || `/api/clips/${c.id}/download`),
    template: c.template || 'auto',
    subtitleStyle: c.subtitle_style || 'hormozi',
    tokensUsed: c.tokens_used ?? 0,
    source: c.source || 'ai_highlight',
    low_quality_warning: c.low_quality_warning,
    streamTime: c.stream_time,
    chatSpikeReason: c.chat_spike?.reason,
    styleReason: c.style_reason,
    postTitle: c.post_title,
    hookCaption: c.hook_caption,
    altHooks: c.alt_hooks,
    postDescription: c.post_description,
    hashtags: c.hashtags,
    thumbnailUrl: c.thumbnail_url ? abs(c.thumbnail_url) + `?v=${encodeURIComponent((c.post_title || '') + (c.edited_at || ''))}` : undefined,
    editable: c.editable,
    editedAt: c.edited_at,
    agentNotes: c.agent_notes,
    campaign: c.campaign,
  };
}

/** '1:05:30', '65:30', '3930', '1h5m30s' -> seconds; '' -> null; NaN when unreadable. */
export function parseClock(value: string): number | null {
  const v = value.trim().toLowerCase();
  if (!v) return null;
  if (/[hms]/.test(v)) {
    const parts = [...v.matchAll(/(\d+(?:\.\d+)?)\s*([hms])/g)];
    if (!parts.length) return NaN;
    return parts.reduce((t, m) => t + Number(m[1]) * (m[2] === 'h' ? 3600 : m[2] === 'm' ? 60 : 1), 0);
  }
  if (!/^\d+(?:\.\d+)?(?::\d{1,2}(?:\.\d+)?){0,2}$/.test(v)) return NaN;
  return v.split(':').reduce((t, n) => t * 60 + Number(n), 0);
}

export function formatClock(sec: number): string {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`;
}
