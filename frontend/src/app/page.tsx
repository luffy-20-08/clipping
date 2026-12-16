'use client';

import React, { useState, useEffect, useRef, useCallback, useSyncExternalStore } from 'react';
import MomentsInput, { EMPTY_MOMENTS, momentsPayload, type MomentsValue } from '@/components/MomentsInput';
import { motion, AnimatePresence, type Variants } from 'framer-motion';
import {
  Radio,
  Video,
  Film,
  LayoutTemplate,
  Settings2,
  Upload,
  FolderOpen,
  FileVideo,
  FileText,
  Globe,
  Link2,
  Zap,
  Cpu,
  HardDrive,
  Coins,
  PlusCircle,
  RefreshCw,
  CheckCircle2,
  X,
  Sliders,
  Clock,
  ScanFace,
  Scissors,
  Layers,
  Type,
  AlertCircle,
  ShieldCheck,
  Check,
  Terminal,
  Sparkles,
  Sun,
  Moon,
  Menu,
  ChevronRight,
  ChevronDown,
  ChevronUp,
  Music,
  Play,
  Volume2,
  ShieldAlert,
  Image as ImageIcon,
  Clapperboard,
  ExternalLink,
  History,
  Send,
  Trash2,
  TrendingUp,
  Megaphone,
} from 'lucide-react';
import {
  getSystemStatus,
  getTokenStatus,
  refillTokens,
  uploadVideoFile,
  uploadLogoFile,
  logoPreviewUrl,
  registerLocalPath,
  stopLiveJob,
  listLiveSessions,
  listVideoJobs,
  cancelVideoJob,
  type VideoJobRecord,
  getLibrary,
  deleteLibraryClip,
  deleteAllLibraryClips,
  openClipsFolder,
  type LibraryClipRecord,
  testBrowserCookies,
  type CookieTestResult,
} from '@/lib/api';
import {
  ClipSettings as ClipSettingsType,
  JobStatus,
  LiveStats,
  ClipOutput,
  SystemStatus,
  TokenStatus,
  TemplateType,
  TemplateCategory,
  SubtitleStyle,
} from '@/types';
import {
  TEMPLATE_REGISTRY,
  SUBTITLE_REGISTRY,
  SUBTITLE_STYLE_COLORS,
  SUBTITLE_FONTS,
  captionFontFaces,
  fontLabel,
  TemplateDefinition,
  SubtitleDefinition,
} from '@/lib/registries';
import ProgressBar from '@/components/ProgressBar';
import Celebrate from '@/components/Celebrate';
import SmoothSlider from '@/components/SmoothSlider';
import ThumbnailStudio from '@/components/ThumbnailStudio';
import AutoPost from '@/components/AutoPost';
import Insights from '@/components/Insights';
import Campaigns, { rulesSummary, type CampaignPick } from '@/components/Campaigns';
import ClipEditor from '@/components/ClipEditor';
import StudioEditor from '@/components/StudioEditor';
import CompletedSessions from '@/components/CompletedSessions';
import LiveStreams, { isRunning, type LiveSessionItem } from '@/components/LiveStreams';
import VideoJobs, { VideoJobCard, isVideoRunning, type VideoJobItem } from '@/components/VideoJobs';
import OutputGallery from '@/components/OutputGallery';
import SettingsModal from '@/components/SettingsModal';
import { Skeleton } from '@/components/ui/skeleton';

const BACKEND_URL = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';

/** Backend clip record (job updates or the Clips library) -> gallery clip. */
const subscribeTheme = (onChange: () => void) => {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
  return () => observer.disconnect();
};
const readIsDark = () => !document.documentElement.classList.contains('light');

/** Plain next step for a failed video (shown under the error). */
function failureAdvice(detail: string): string | undefined {
  const lower = detail.toLowerCase();
  if (/\b(age[- ]restricted|age[- ]verification|confirm your age|inappropriate for some users)\b/i.test(detail))
    return 'Age-restricted stream: Please provide a public stream URL or local video file.';
  if (lower.includes('unavailable') || lower.includes('private')) return 'Stream is private or unavailable. Verify the URL is publicly viewable.';
  if (lower.includes('geo') || lower.includes('country') || lower.includes('blocked')) return 'Geo-restricted video: Stream is blocked in this region.';
  if (lower.includes('cuda') || lower.includes('nvidia') || lower.includes('cublas')) return 'GPU CUDA error: Verify NVIDIA GPU drivers or CUDA toolkit.';
  if (lower.includes('ffmpeg')) return 'FFmpeg rendering error: Check video encoding parameters or codecs.';
  return undefined;
}

function toClipOutput(c: LibraryClipRecord): ClipOutput {
  const abs = (u?: string) => (!u ? '' : u.startsWith('http') ? u : `${BACKEND_URL}${u}`);
  return {
    id: c.id,
    title: c.title || 'Clip',
    duration: typeof c.duration === 'number' ? c.duration : 60,
    highlightScore: c.highlight_score ?? 9.0,
    transcript: c.transcript || '',
    // edited clips keep their URL, so bust the browser cache with the edit time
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
    campaign: c.campaign,
  };
}

type NavTab = 'dashboard' | 'live' | 'videos' | 'my-clips' | 'campaigns' | 'posting' | 'insights' | 'thumbnails' | 'templates' | 'settings';

interface SelectedVideo {
  fileId?: string;
  filePath?: string;
  fileName: string;
  fileSize?: number;
}

interface ToastNotice {
  id: string;
  type: 'success' | 'error' | 'info';
  title: string;
  message?: string;
}

const TEMPLATE_CATEGORIES: { id: TemplateCategory; label: string }[] = [
  { id: 'all', label: 'All Templates' },
  { id: 'general', label: 'General' },
  { id: 'gaming', label: 'Gaming' },
  { id: 'podcast', label: 'Podcast' },
  { id: 'reaction', label: 'Reaction' },
];

/** Music styles in the sound library (backend pipeline/sound_library.py MOODS). */
const MUSIC_STYLES: { id: NonNullable<ClipSettingsType['musicMood']>; label: string; hint: string }[] = [
  { id: 'auto', label: 'Auto', hint: 'Fits each clip' },
  { id: 'hype', label: 'Hype', hint: 'Trap beat' },
  { id: 'gaming', label: 'Gaming', hint: 'Chiptune' },
  { id: 'vice_city', label: 'Vice City', hint: 'GTA night drive' },
  { id: 'west_coast', label: 'West Coast', hint: 'GTA cruise' },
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

/** Clip length slider bounds (seconds) and what Auto means: each clip 7-30 s as its moment needs
 *  (short-form practice: hook in the first second, end on the payoff, about 7-30 s). */
const LENGTH_MIN = 10;
const LENGTH_MAX = 120;
const AUTO_LENGTH: [number, number] = [7, 30];

/** Most clips one job can ask for (the backend accepts up to 50). */
const MAX_CLIPS = 30;

const DEFAULT_SETTINGS: ClipSettingsType = {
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
  progressBarColor: '#2E7D32',
  hookTitle: '',
  ctaText: 'FOLLOW FOR MORE',
  pipCorner: 'bottom_right',
  facecamPosition: 'auto',
  facecamRatio: 0.40,
  bgMusic: false,
  sfxCuts: false,
  musicMood: 'auto',
  sfxLevel: 'normal',
  profanityCensor: false,
  watermarkUrl: '',
  customFontName: '',
  maxQuality: '1080p',
  cookiesFromBrowser: 'none',
  cookiesFile: '',
};

// Subtle animation variants
const pageTransitionVariants: Variants = {
  hidden: { opacity: 0, y: 14 },
  show: {
    opacity: 1,
    y: 0,
    transition: { duration: 0.45, ease: [0.22, 1, 0.36, 1] },
  },
  exit: { opacity: 0, y: -8, transition: { duration: 0.2, ease: 'easeIn' } },
};

const cardStaggerVariants: Variants = {
  hidden: { opacity: 0 },
  show: {
    opacity: 1,
    transition: {
      staggerChildren: 0.08,
      delayChildren: 0.04,
    },
  },
};

const cardItemVariants: Variants = {
  hidden: { opacity: 0, y: 16 },
  show: {
    opacity: 1,
    y: 0,
    transition: { type: 'spring', stiffness: 300, damping: 24 },
  },
};

/** '1:05:30', '65:30', '3930', '1h5m30s' -> seconds; '' -> null; NaN when it can't be read. */
function parseClock(value: string): number | null {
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

function formatClock(sec: number): string {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`;
}

export default function App() {
  const [activeNav, setActiveNav] = useState<NavTab>('dashboard');
  // The theme lives on <html> (set before paint by layout.tsx); this just follows it.
  const isDarkMode = useSyncExternalStore(subscribeTheme, readIsDark, () => true);
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false);

  // Video Ingestion Mode & Sources (Link or Upload)
  const [videoInputMode, setVideoInputMode] = useState<'link' | 'vod' | 'upload'>('link');
  // Past stream: clip only part of a long broadcast (h:mm:ss), optionally from its chat replay.
  const [vodStart, setVodStart] = useState('');
  const [vodEnd, setVodEnd] = useState('');
  const [vodChat, setVodChat] = useState(true);
  // Live streams: clip the streamer's own reactions too, not only chat spikes.
  const [liveReactions, setLiveReactions] = useState(true);
  // Reel format (backend pipeline/reel_format.py): the user's fixed stream-clip spec.
  const [reelFormat, setReelFormat] = useState(true);
  // Clip-worthy moments the user picked (typed times or screenshots), see components/MomentsInput.tsx.
  const [moments, setMoments] = useState<MomentsValue>(EMPTY_MOMENTS);
  const [videoUrl, setVideoUrl] = useState('');
  // Clipping campaign the next clips are made for (Campaigns page). Kept across reloads.
  const [activeCampaign, setActiveCampaignState] = useState<CampaignPick | null>(null);
  const setActiveCampaign = useCallback((c: CampaignPick | null) => {
    setActiveCampaignState(c);
    try {
      if (c) localStorage.setItem('autoshorts-campaign', JSON.stringify(c));
      else localStorage.removeItem('autoshorts-campaign');
    } catch {
      // localStorage may be unavailable
    }
  }, []);
  useEffect(() => {
    const t = window.setTimeout(() => {
      try {
        const raw = localStorage.getItem('autoshorts-campaign');
        if (raw) setActiveCampaignState(JSON.parse(raw));
      } catch {
        // ignore a broken saved value
      }
    }, 0);
    return () => window.clearTimeout(t);
  }, []);
  const [selectedVideo, setSelectedVideo] = useState<SelectedVideo | null>(null);
  const [localPathInput, setLocalPathInput] = useState('');
  const [isDragging, setIsDragging] = useState(false);

  // Upload state
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [isRegisteringPath, setIsRegisteringPath] = useState(false);

  // Settings
  const [settings, setSettings] = useState<ClipSettingsType>(DEFAULT_SETTINGS);
  const [templateCategory, setTemplateCategory] = useState<TemplateCategory>('all');
  const [isAdvancedOpen, setIsAdvancedOpen] = useState(false);

  // Multi-Provider AI Highlight Engine State
  const [isSettingsModalOpen, setIsSettingsModalOpen] = useState(false);
  const [aiProvider, setAiProvider] = useState<string>('local');
  const [apiKey, setApiKey] = useState<string>('');

  // Processing state
  const [isProcessing, setIsProcessing] = useState(false);
  const [activeJob, setActiveJob] = useState<JobStatus | null>(null);
  const [outputClips, setOutputClips] = useState<ClipOutput[]>([]);
  const [errorMessage, setErrorMessage] = useState<{
    message: string;
    actionable?: string;
  } | null>(null);
  // Settings -> YouTube sign-in: result of the Test button, and a short highlight after "Fix it".
  const [cookieTest, setCookieTest] = useState<CookieTestResult | 'busy' | null>(null);
  const [cookieHighlight, setCookieHighlight] = useState(false);
  const openYouTubeSignIn = () => {
    setActiveNav('settings');
    setCookieHighlight(true);
    // The settings page mounts after the dashboard's exit transition: the card's ref scrolls to
    // itself when it appears (or right away when Settings is already open).
    const card = document.getElementById('youtube-sign-in');
    if (card) card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    else scrollToSignInRef.current = true;
    setTimeout(() => setCookieHighlight(false), 5000);
  };
  const scrollToSignInRef = useRef(false);
  const signInCardRef = (el: HTMLDivElement | null) => {
    if (el && scrollToSignInRef.current) {
      scrollToSignInRef.current = false;
      setTimeout(() => el.scrollIntoView({ behavior: 'smooth', block: 'center' }), 100);
    }
  };

  // Toast notifications
  const [toasts, setToasts] = useState<ToastNotice[]>([]);

  // Statuses
  const [sysStatus, setSysStatus] = useState<SystemStatus | null>(null);
  const [tokenStatus, setTokenStatus] = useState<TokenStatus | null>(null);
  const [isRefreshingStatus, setIsRefreshingStatus] = useState(false);
  const [isRefillingTokens, setIsRefillingTokens] = useState(false);
  const [isInitialLoading, setIsInitialLoading] = useState(true);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const logoInputRef = useRef<HTMLInputElement>(null);
  const [logoUploading, setLogoUploading] = useState(false);
  const [logoError, setLogoError] = useState<string | null>(null);
  const [logoPreviewFailed, setLogoPreviewFailed] = useState(false);

  const handleLogoPick = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setLogoError(null);
    setLogoUploading(true);
    try {
      const { filePath } = await uploadLogoFile(file);
      setLogoPreviewFailed(false);
      setSettings((s) => ({ ...s, watermarkUrl: filePath }));
    } catch (err) {
      setLogoError(err instanceof Error ? err.message : 'Failed to upload logo');
    } finally {
      setLogoUploading(false);
    }
  };
  const eventSourceRef = useRef<EventSource | null>(null);
  const isSubmittingRef = useRef<boolean>(false);
  const [libraryClips, setLibraryClips] = useState<ClipOutput[]>([]);
  const [libraryFolder, setLibraryFolder] = useState<string>('');
  /** Loads every saved clip from the Clips folder (kept across restarts until the user deletes them). */
  const refreshLibrary = async () => {
    try {
      const lib = await getLibrary();
      setLibraryClips(lib.clips.map(toClipOutput));
      setLibraryFolder(lib.folder);
    } catch {
      // backend offline: the header status already explains how to start it
    }
  };

  // Load the saved clips on start and whenever My Clips is opened.
  useEffect(() => {
    let cancelled = false;
    getLibrary()
      .then((lib) => {
        if (cancelled) return;
        setLibraryClips(lib.clips.map(toClipOutput));
        setLibraryFolder(lib.folder);
      })
      .catch(() => undefined); // backend offline: the header status explains how to start it
    return () => {
      cancelled = true;
    };
  }, [activeNav]);

  /** Pickers show the first ticked style's own colors unless the user chose custom colors. */
  const styleColorsFor = (style: SubtitleStyle) => SUBTITLE_STYLE_COLORS[style] ?? SUBTITLE_STYLE_COLORS.hormozi;

  /** Dropdown: use exactly one style (or Auto). Resets colors to that style's own. */
  const selectSubtitleStyle = (style: SubtitleStyle | 'auto') => {
    const first: SubtitleStyle = style === 'auto' ? 'hormozi' : style;
    const colors = styleColorsFor(first);
    setSettings((prev) => ({
      ...prev,
      subtitleStyles: [style],
      subtitleStyle: first,
      textColor: colors.text,
      highlightColor: colors.highlight,
      customColors: false,
    }));
  };

  /** "Use style colors": drop custom colors, keep the ticked styles. */
  const resetStyleColors = () => {
    const colors = styleColorsFor(settings.subtitleStyle);
    setSettings((prev) => ({ ...prev, textColor: colors.text, highlightColor: colors.highlight, customColors: false }));
  };

  /**
   * Card click: Auto is exclusive; any other card toggles in/out of the mix. Removing the last
   * pick falls back to Auto. One pick = always used, several = best fit per clip.
   */
  const togglePick = <T extends string>(current: T[], id: T): T[] => {
    if (id === 'auto') return ['auto' as T];
    const picks = current.filter((x) => x !== 'auto');
    const next = picks.includes(id) ? picks.filter((x) => x !== id) : [...picks, id];
    return next.length ? next : ['auto' as T];
  };

  const toggleTemplate = (id: TemplateType) => {
    setSettings((prev) => {
      const templates = togglePick(prev.templates, id);
      return { ...prev, templates, template: templates[0] };
    });
  };

  const toggleSubtitleStyle = (id: SubtitleStyle | 'auto') => {
    setSettings((prev) => {
      const subtitleStyles = togglePick(prev.subtitleStyles, id);
      const first = (subtitleStyles.find((x) => x !== 'auto') as SubtitleStyle | undefined) ?? 'hormozi';
      const colors = styleColorsFor(first);
      return {
        ...prev,
        subtitleStyles,
        subtitleStyle: first,
        ...(prev.customColors ? {} : { textColor: colors.text, highlightColor: colors.highlight }),
      };
    });
  };

  const pickModeLabel = (picks: string[], noun: string) =>
    picks.includes('auto')
      ? `Auto: each clip gets the best-fitting ${noun} from all of them.`
      : picks.length === 1
      ? `Fixed: every clip uses this ${noun}. Tick more to let each clip get the best fit, or pick Auto.`
      : `Mix of ${picks.length}: each clip gets whichever of your ${picks.length} picks fits it best.`;
  const sessionIdRef = useRef<string>("");
  const [liveSessions, setLiveSessions] = useState<LiveSessionItem[]>([]);
  const [selectedLiveId, setSelectedLiveId] = useState<string | null>(null);
  // Normal videos run on their own too (Videos page): several at once, the form is free right away.
  const [videoJobs, setVideoJobs] = useState<VideoJobItem[]>([]);
  const [selectedVideoId, setSelectedVideoId] = useState<string | null>(null);
  const videoPollRef = useRef<Map<string, () => void>>(new Map());
  // Finished videos the user cleared from the list (the backend still lists them until it restarts).
  const hiddenVideosRef = useRef<Set<string>>(new Set());
  // Music style preview: one shared player; which style is playing.
  const previewAudioRef = useRef<HTMLAudioElement | null>(null);
  const [playingMood, setPlayingMood] = useState<string | null>(null);
  // Clip open in the editor (Edit button on a clip card).
  const [editingClip, setEditingClip] = useState<ClipOutput | null>(null);
  // Studio: the clip opened with its layers apart (captions, texts, pictures, music, sounds, crop).
  const [studioClip, setStudioClip] = useState<ClipOutput | null>(null);
  const openClipEditor = (clip: ClipOutput, mode: 'edit' | 'studio' = 'edit') => {
    if (mode === 'studio') {
      setEditingClip(null);
      setStudioClip(clip);
    } else setEditingClip(clip);
  };
  /** Delete all clips: 0 = closed, 1 = first question, 2 = "are you sure?" */
  const [deleteAllStep, setDeleteAllStep] = useState<0 | 1 | 2>(0);
  const [deletingAll, setDeletingAll] = useState(false);
  // Caption style whose moving preview is showing (hover, or tap on touch screens).
  const [previewSub, setPreviewSub] = useState<string | null>(null);
  // Bumped when clips finish: plays a small confetti burst.
  const [celebrate, setCelebrate] = useState(0);
  // One poller per live session (not an EventSource: each open SSE holds one of the browser's
  // 6 connections to the backend, and with several sessions clip videos stalled waiting for one).
  const liveEsRef = useRef<Map<string, { close: () => void }>>(new Map());

  useEffect(() => {
    if (typeof window !== 'undefined') {
      let sid = sessionStorage.getItem('autoshorts_session_id');
      if (!sid) {
        sid = `sess_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`;
        sessionStorage.setItem('autoshorts_session_id', sid);
      }
      sessionIdRef.current = sid;
    }
  }, []);

  const isJobInFlight =
    isProcessing ||
    (activeJob !== null &&
      activeJob.status !== 'completed' &&
      activeJob.status !== 'failed');

  const toastSeqRef = useRef(0);
  const addToast = (type: 'success' | 'error' | 'info', title: string, message?: string) => {
    toastSeqRef.current += 1;
    const id = `toast-${toastSeqRef.current}`;
    setToasts((prev) => [...prev, { id, type, title, message }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3500);
  };

  /** Flips light/dark, remembers it, and lets colours glide for a moment instead of snapping. */
  const toggleTheme = () => {
    const root = document.documentElement;
    const next = root.classList.contains('light') ? 'dark' : 'light';
    root.classList.add('theme-switching');
    root.classList.remove('dark', 'light');
    root.classList.add(next);
    try {
      localStorage.setItem('autoshorts-theme', next);
    } catch {
      // private mode: the choice just isn't remembered
    }
    window.setTimeout(() => root.classList.remove('theme-switching'), 400);
  };

  const fetchStatus = async () => {
    setIsRefreshingStatus(true);
    try {
      const [s, t] = await Promise.all([getSystemStatus(), getTokenStatus()]);
      // Tokens answered, so the backend is up: a slow hardware probe keeps the last good status.
      setSysStatus((prev) => (s.device === 'Backend Offline' && prev && prev.device !== 'Offline' ? prev : s));
      setTokenStatus(t);
    } catch {
      setSysStatus({
        ffmpegAvailable: true,
        hardwareAccel: 'CPU',
        device: 'Offline',
        ollamaAvailable: false,
      });
      setErrorMessage({
        message: 'The local backend is not running. Start it in a terminal; this page reconnects by itself.',
        actionable: 'cd backend; .\\venv\\Scripts\\python.exe run.py',
      });
    } finally {
      setIsRefreshingStatus(false);
      setIsInitialLoading(false);
    }
  };

  const handleRefill = async () => {
    setIsRefillingTokens(true);
    try {
      const updated = await refillTokens();
      setTokenStatus(updated);
      addToast('success', 'Token Quota Refilled', '+50,000 free local tokens added to your balance.');
    } catch {
      addToast('error', 'Backend Unreachable', 'Could not connect to localhost:8000.');
    } finally {
      setIsRefillingTokens(false);
    }
  };

  useEffect(() => {
    const t = window.setTimeout(() => {
      try {
        const savedProvider = localStorage.getItem('autoshorts_ai_provider');
        const savedKey = localStorage.getItem('autoshorts_api_key');
        if (savedProvider) setAiProvider(savedProvider);
        if (savedKey) setApiKey(savedKey);
      } catch {
        // localStorage may not be available during SSR
      }
      fetchStatus();
    }, 0);
    const interval = setInterval(fetchStatus, 15000);
    return () => {
      window.clearTimeout(t);
      clearInterval(interval);
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
      }
    };
  }, []);

  const handleFileUpload = async (file: File) => {
    setErrorMessage(null);
    setUploadProgress(0);
    try {
      const result = await uploadVideoFile(file, (percent) => {
        setUploadProgress(percent);
      });
      setSelectedVideo({
        fileId: result.fileId,
        filePath: result.filePath,
        fileName: file.name,
        fileSize: file.size,
      });
      addToast('success', 'Video Staged', `${file.name} ready for AI processing.`);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'File upload failed';
      setErrorMessage({
        message: msg.includes('Failed to fetch')
          ? 'Local backend offline. Please run uvicorn main:app in your terminal.'
          : `Upload failed: ${msg}`,
        actionable: 'Verify local backend is running at http://localhost:8000',
      });
      setSelectedVideo(null);
    } finally {
      setUploadProgress(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleRegisterLocalPath = async () => {
    if (!localPathInput.trim()) {
      addToast('info', 'Empty Path', 'Please enter an absolute file path on disk.');
      return;
    }
    setErrorMessage(null);
    setIsRegisteringPath(true);
    try {
      const result = await registerLocalPath(localPathInput.trim());
      setSelectedVideo({
        fileId: result.fileId,
        filePath: result.filePath,
        fileName: localPathInput.split(/[\\/]/).pop() || 'local_video.mp4',
      });
      addToast('success', 'Path Registered', 'Zero-copy local video linked successfully.');
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Invalid local path';
      setErrorMessage({
        message: `File path verification failed: ${msg}`,
        actionable: 'Ensure the file exists on disk and is a valid video format (.mp4, .mkv, .mov).',
      });
      setSelectedVideo(null);
    } finally {
      setIsRegisteringPath(false);
    }
  };

  /** Follows one live session (polled every 4 s) until it finishes; new clips pop up as they render. */
  const watchLiveSession = (jobId: string, url: string, title = '', startedAt = 0) => {
    if (liveEsRef.current.has(jobId)) return;
    setLiveSessions((prev) =>
      prev.some((s) => s.jobId === jobId)
        ? prev
        : [
            {
              jobId,
              url,
              title,
              stage: 'Recording live and watching chat...',
              status: 'live_recording',
              clips: [],
              stopping: false,
              startedAt,
              live: null,
            },
            ...prev,
          ]
    );
    let seen = -1; // the first poll is the current state: no toast for clips that already existed
    let stopped = false;
    const es = {
      close: () => {
        stopped = true;
        clearInterval(timer); // defined below; close() only runs after the first poll
      },
    };
    liveEsRef.current.set(jobId, es);
    const handle = (d: {
      status?: string;
      stage?: string;
      clips?: LibraryClipRecord[];
      error_message?: string;
      error?: string;
      live?: LiveStats | null;
    }) => {
      const clips = (d.clips || []).map(toClipOutput);
      if (seen >= 0 && clips.length > seen) {
        const newest = clips[clips.length - 1];
        setCelebrate((n) => n + 1);
        addToast(
          'success',
          'New live clip',
          `Chat spike${newest.streamTime ? ` at ${newest.streamTime}` : ''}: ${newest.chatSpikeReason || newest.title}`
        );
        setOutputClips((prev) => [...prev.filter((c) => !clips.some((n) => n.id === c.id)), ...clips]);
        void refreshLibrary();
      }
      seen = clips.length;
      setLiveSessions((prev) =>
        prev.map((s) =>
          s.jobId === jobId
            ? {
                ...s,
                stage: d.stage || s.stage,
                status: d.status || s.status,
                clips,
                live: d.live ?? s.live,
                title: s.title || d.live?.title || '',
                startedAt: s.startedAt || (d.live?.started_at ?? 0) * 1000,
                error: d.status === 'failed' ? d.error_message || d.error || undefined : undefined,
                stopping: d.status === 'live_recording' ? s.stopping : false,
              }
            : s
        )
      );
      if (d.status === 'live_recording') return;
      // completed / failed: the session is over (it stays listed under Finished) and its clips are in the library
      es.close();
      liveEsRef.current.delete(jobId);
      void refreshLibrary();
      if (d.status === 'failed') {
        addToast('error', 'Live session ended with an error', d.error_message || d.error || d.stage || 'See the backend log.');
      } else {
        addToast('success', 'Live session finished', d.stage || `${clips.length} clips saved`);
      }
    };
    const poll = async () => {
      if (stopped) return;
      try {
        const r = await fetch(`${BACKEND_URL}/api/jobs/${jobId}`);
        if (r.status === 404 && !stopped) {
          // The backend restarted: this session is over. Its clips are saved, and the startup
          // recovery merges its recording into the Clips folder.
          es.close();
          liveEsRef.current.delete(jobId);
          setLiveSessions((prev) =>
            prev.map((s) =>
              s.jobId === jobId
                ? { ...s, status: 'completed', stopping: false, stage: 'Ended when the backend restarted. Its clips are in My Clips.' }
                : s
            )
          );
          void refreshLibrary();
          return;
        }
        if (r.ok && !stopped) handle(await r.json());
      } catch {
        // backend busy or offline: try again on the next tick
      }
    };
    const timer = setInterval(poll, 4000);
    void poll();
  };

  /**
   * Follows one normal video job (polled every 3 s) until it finishes. A link that turns out
   * to be live right now is handed to the Live Streams panel instead.
   */
  const watchVideoJob = (jobId: string, item: Omit<VideoJobItem, 'status' | 'progress' | 'stage' | 'clips'> & Partial<VideoJobItem>) => {
    if (videoPollRef.current.has(jobId) || liveEsRef.current.has(jobId)) return;
    setVideoJobs((prev) =>
      prev.some((v) => v.jobId === jobId)
        ? prev
        : [{ status: 'queued', progress: 2, stage: 'Starting...', clips: [], ...item }, ...prev]
    );
    let stopped = false;
    let seen = -1;
    const stop = () => {
      stopped = true;
      clearInterval(timer);
      videoPollRef.current.delete(jobId);
    };
    videoPollRef.current.set(jobId, stop);
    const poll = async () => {
      if (stopped) return;
      let d: { status?: string; progress?: number; stage?: string; clips?: LibraryClipRecord[]; error_message?: string | null; error?: string | null };
      try {
        const r = await fetch(`${BACKEND_URL}/api/jobs/${jobId}`);
        if (r.status === 404) {
          stop();
          setVideoJobs((prev) =>
            prev.map((v) =>
              v.jobId === jobId && isVideoRunning(v)
                ? { ...v, status: 'failed', error: 'Stopped when the backend restarted. Clips made before that are in My Clips.' }
                : v
            )
          );
          return;
        }
        if (!r.ok) return;
        d = await r.json();
      } catch {
        return; // backend busy or offline: try again on the next tick
      }
      if (stopped) return;
      if (d.status === 'live_recording') {
        stop();
        setVideoJobs((prev) => prev.filter((v) => v.jobId !== jobId));
        watchLiveSession(jobId, item.source, item.title);
        setSelectedLiveId(jobId);
        setActiveNav('live');
        addToast('success', 'Live session started', 'That link is live right now: it is recorded and clipped from chat on the Live Streams page.');
        return;
      }
      const clips = (d.clips || []).map(toClipOutput);
      if (seen >= 0 && clips.length > seen) void refreshLibrary();
      seen = clips.length;
      const err = d.status === 'failed' ? d.error_message || d.error || 'Video processing pipeline interrupted.' : undefined;
      setVideoJobs((prev) =>
        prev.map((v) =>
          v.jobId === jobId
            ? { ...v, status: d.status || v.status, progress: typeof d.progress === 'number' ? d.progress : v.progress, stage: d.stage || v.stage, clips, error: err }
            : v
        )
      );
      if (d.status === 'cancelled') {
        stop();
        setVideoJobs((prev) => prev.map((v) => (v.jobId === jobId ? { ...v, cancelling: false } : v)));
        void refreshLibrary();
        return;
      }
      if (d.status === 'completed') {
        stop();
        void refreshLibrary();
        if (clips.length > 0) {
          setOutputClips(clips);
          setCelebrate((n) => n + 1);
          addToast('success', 'Your clips are ready!', `${item.title || 'Video'}: ${clips.length} shorts made. They are in My Clips too.`);
        }
      } else if (d.status === 'failed' && err) {
        stop();
        setErrorMessage({ message: err, actionable: failureAdvice(err) });
        addToast('error', `${item.title || 'A video'} failed`, err);
      }
    };
    const timer = setInterval(poll, 3000);
    void poll();
  };

  /** Cancel on the Videos page / dashboard strip. Clips already made stay in My Clips. */
  const handleCancelVideo = async (jobId: string) => {
    const v = videoJobs.find((x) => x.jobId === jobId);
    if (!window.confirm(`Cancel "${v?.title || v?.source || 'this video'}"?

Clips it already made stay in My Clips.`)) return;
    setVideoJobs((prev) => prev.map((x) => (x.jobId === jobId ? { ...x, cancelling: true } : x)));
    try {
      await cancelVideoJob(jobId);
      setVideoJobs((prev) =>
        prev.map((x) =>
          x.jobId === jobId ? { ...x, status: 'cancelled', cancelling: false, stage: 'Cancelled. Clips finished before that are in My Clips.' } : x
        )
      );
      videoPollRef.current.get(jobId)?.();
      void refreshLibrary();
      addToast('info', 'Video cancelled', 'Clips it already made stay in My Clips.');
    } catch (e) {
      setVideoJobs((prev) => prev.map((x) => (x.jobId === jobId ? { ...x, cancelling: false } : x)));
      addToast('error', 'Could not cancel', e instanceof Error ? e.message : String(e));
    }
  };

  /** Plays a short sample of a music style; clicking the playing one again stops it. */
  const playMusicPreview = (mood: string) => {
    const audio = previewAudioRef.current ?? (previewAudioRef.current = new Audio());
    if (mood === 'auto' || playingMood === mood) {
      audio.pause();
      setPlayingMood(null);
      return;
    }
    audio.pause();
    audio.src = `${BACKEND_URL}/api/previews/music/${mood}`;
    audio.currentTime = 0;
    audio.volume = 0.8;
    audio.onended = () => setPlayingMood(null);
    setPlayingMood(mood);
    audio.play().catch(() => {
      setPlayingMood(null);
      addToast('error', 'Could not play the preview', 'Check that the backend is running, then try again.');
    });
  };
  const stopMusicPreview = () => {
    previewAudioRef.current?.pause();
    setPlayingMood(null);
  };
  const captionPreviewUrl = (style: string) => {
    const q = settings.customColors
      ? `?text_color=${encodeURIComponent(settings.textColor || '')}&highlight_color=${encodeURIComponent(settings.highlightColor || '')}`
      : '';
    return `${BACKEND_URL}/api/previews/captions/${style}${q}`;
  };

  const handleStopLive = async (jobId: string) => {
    setLiveSessions((prev) => prev.map((s) => (s.jobId === jobId ? { ...s, stopping: true } : s)));
    try {
      await stopLiveJob(jobId);
      addToast('success', 'Stopping live session', 'Finishing pending clips; the stream recording is deleted once they are saved.');
    } catch (e) {
      setLiveSessions((prev) => prev.map((s) => (s.jobId === jobId ? { ...s, stopping: false } : s)));
      addToast('error', 'Could not stop', e instanceof Error ? e.message : String(e));
    }
  };

  // Videos keep running on the backend across page reloads and other tabs: pick them up.
  useEffect(() => {
    const fromRecord = (r: VideoJobRecord): VideoJobItem => ({
      jobId: r.job_id,
      title: r.title || r.file_name || r.url,
      source: r.url || r.file_name,
      isLink: Boolean(r.url),
      status: r.status,
      progress: r.progress,
      stage: r.stage,
      clips: (r.clips || []).map(toClipOutput),
      startedAt: r.started_at * 1000,
      error: r.status === 'failed' ? r.error_message || r.error || undefined : undefined,
    });
    const sync = async () => {
      try {
        const rows = (await listVideoJobs()).filter((r) => !hiddenVideosRef.current.has(r.job_id));
        setVideoJobs((prev) => {
          const next = prev.map((v) => {
            const r = rows.find((x) => x.job_id === v.jobId);
            return r && r.title ? { ...v, title: r.title } : v;
          });
          for (const r of rows) if (!next.some((v) => v.jobId === r.job_id)) next.push(fromRecord(r));
          return next.sort((a, b) => b.startedAt - a.startedAt);
        });
        for (const r of rows) {
          if (!['completed', 'failed', 'cancelled'].includes(r.status)) watchVideoJob(r.job_id, fromRecord(r));
        }
      } catch {
        // backend offline: the next sync picks them up
      }
    };
    void sync();
    const timer = setInterval(sync, 20000);
    const polls = videoPollRef.current;
    return () => {
      clearInterval(timer);
      polls.forEach((stop) => stop());
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Live sessions keep running on the backend across page reloads and other tabs: pick them up.
  // Stop a playing music sample when leaving the page.
  useEffect(() => () => previewAudioRef.current?.pause(), []);

  useEffect(() => {
    const sync = async () => {
      try {
        const sessions = await listLiveSessions();
        for (const s of sessions) {
          if (s.status === 'live_recording') watchLiveSession(s.job_id, s.url, s.title, s.started_at * 1000);
        }
        setLiveSessions((prev) => {
          const next = prev.map((v) => {
            const r = sessions.find((s) => s.job_id === v.jobId);
            if (!r) return v;
            return {
              ...v,
              title: r.title || v.title,
              startedAt: v.startedAt || r.started_at * 1000,
              live: v.live ?? r.live ?? null,
            };
          });
          for (const r of sessions) {
            if (r.status === 'live_recording' || next.some((v) => v.jobId === r.job_id)) continue;
            next.push({
              jobId: r.job_id,
              url: r.url,
              title: r.title,
              stage: r.stage,
              status: r.status,
              clips: (r.clips || []).map(toClipOutput),
              stopping: false,
              startedAt: r.started_at * 1000,
              live: r.live ?? null,
              error: r.error_message || undefined,
            });
          }
          return next.sort((a, b) => b.startedAt - a.startedAt);
        });
      } catch {
        // backend offline: the status poller already reports it
      }
    };
    void sync();
    const timer = setInterval(sync, 20000);
    const feeds = liveEsRef.current;
    return () => {
      clearInterval(timer);
      feeds.forEach((es) => es.close());
      feeds.clear();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleProcess = async () => {
    // Synchronous debounce guard & active job check: prevent rapid multi-clicks or duplicate submissions
    if (isSubmittingRef.current || isJobInFlight) {
      console.warn('Job submission blocked: request already pending or job currently in flight.');
      return;
    }

    const trimmedUrl = videoUrl.trim();
    if (!selectedVideo && !trimmedUrl) {
      addToast('error', 'No Video Provided', 'Please paste a video link or upload a file.');
      return;
    }

    const isVod = videoInputMode === 'vod';
    const reelOn = reelFormat && videoInputMode !== 'upload';
    const vodFrom = isVod ? parseClock(vodStart) : null;
    const vodTo = isVod ? parseClock(vodEnd) : null;
    if (isVod) {
      if (!trimmedUrl) {
        addToast('error', 'No Stream Link', 'Paste the link of the past stream (YouTube, Twitch or Kick).');
        return;
      }
      if (Number.isNaN(vodFrom) || Number.isNaN(vodTo)) {
        addToast('error', 'Time Not Understood', 'Write times as hours:minutes:seconds, for example 1:05:30.');
        return;
      }
      if (vodFrom !== null && vodTo !== null && vodTo <= vodFrom + 10) {
        addToast('error', 'End Too Early', 'The end time must be at least 10 seconds after the start time.');
        return;
      }
    }

    if (moments.shots.some((s) => s.status === 'uploading')) {
      addToast('error', 'Screenshots Still Uploading', 'Wait a moment for your screenshots to finish uploading, then start again.');
      return;
    }

    isSubmittingRef.current = true;
    setErrorMessage(null);
    setIsProcessing(true);

    const payload = {
      session_id: sessionIdRef.current || undefined,
      url: trimmedUrl || undefined,
      video_url: trimmedUrl || undefined,
      file_id: selectedVideo?.fileId,
      file_path: selectedVideo?.filePath,
      clip_count: settings.clipCount,
      // Reel format: 10-25 s clips whatever the length setting says.
      duration: reelOn ? 25 : settings.useRange ? (settings.maxDuration ?? 60) : settings.duration === 'auto' ? 60 : settings.duration,
      min_duration: reelOn ? 10 : settings.useRange ? (settings.minDuration ?? 15) : settings.duration === 'auto' ? AUTO_LENGTH[0] : undefined,
      max_duration: reelOn ? 25 : settings.useRange ? (settings.maxDuration ?? 60) : settings.duration === 'auto' ? AUTO_LENGTH[1] : undefined,
      template: settings.templates.length === 1 ? settings.templates[0] : 'auto',
      template_id: settings.templates.length === 1 ? settings.templates[0] : 'auto',
      templates: settings.templates,
      subtitle_style: settings.subtitleStyle,
      subtitle_style_id: settings.subtitleStyle,
      subtitle_styles: settings.subtitleStyles,
      font_size: settings.fontSize,
      // Only custom picks are sent; otherwise each subtitle style keeps its own colors.
      text_color: settings.customColors ? settings.textColor : undefined,
      highlight_color: settings.customColors ? settings.highlightColor : undefined,
      use_ollama: true,
      enable_face_tracking: settings.enableFaceTracking ?? true,
      remove_silence: settings.removeSilence ?? true,
      enable_progress_bar: settings.enableProgressBar ?? false,
      progress_bar_color: settings.progressBarColor || '#2E7D32',
      hook_title: settings.hookTitle?.trim() || undefined,
      cta_text: settings.ctaText?.trim() || undefined,
      pip_corner: settings.pipCorner || 'bottom_right',
      facecam_position: settings.facecamPosition || 'auto',
      facecam_ratio: settings.facecamRatio || 0.40,
      bg_music: settings.bgMusic ?? false,
      sfx_cuts: settings.sfxCuts ?? false,
      music_mood: settings.musicMood ?? 'auto',
      sfx_level: settings.sfxLevel ?? 'normal',
      profanity_censor: settings.profanityCensor ?? false,
      hook_teaser: settings.hookTeaser ?? true,
      ai_upscale: settings.aiUpscale ?? true,
      caption_language: settings.captionLanguage ?? 'auto',
      watermark_path: settings.watermarkUrl?.trim() || undefined,
      custom_font_path: settings.customFontName?.trim() || undefined,
      max_quality: settings.maxQuality || '1080p',
      cookies_from_browser: settings.cookiesFromBrowser || 'none',
      cookies_file: settings.cookiesFile?.trim() || undefined,
      ai_provider: aiProvider !== 'local' ? aiProvider : undefined,
      api_key: aiProvider !== 'local' && apiKey ? apiKey : undefined,
      vod_start: isVod && vodFrom ? vodFrom : undefined,
      campaign_id: activeCampaign?.id || undefined,
      vod_end: isVod && vodTo ? vodTo : undefined,
      use_chat_replay: isVod ? vodChat : undefined,
      live_reactions: liveReactions,
      reel_format: reelOn,
      ...momentsPayload(moments),
    };

    console.log('[AutoShorts] Submitting process job with payload:', payload);

    try {
      const response = await fetch(`${BACKEND_URL}/api/process`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(sessionIdRef.current ? { 'X-Session-ID': sessionIdRef.current } : {}),
        },
        body: JSON.stringify(payload),
      });

      if (!response.ok) {
        const errJson = await response.json().catch(() => ({}));
        const detailMsg = errJson.detail || `Server responded with HTTP ${response.status}`;
        throw new Error(detailMsg);
      }

      const data = await response.json();
      const jobId = data.job_id || data.jobId;

      if (!jobId) throw new Error('Backend failed to return a valid job ID.');
      if (liveEsRef.current.has(jobId)) {
        // The backend returns the running job for an identical request.
        addToast('info', 'Already recording this stream', 'It is in Live sessions below.');
        setIsProcessing(false);
        return;
      }

      // Every video runs on its own (Videos page), so the form is free for the next one.
      watchVideoJob(jobId, {
        jobId,
        title: trimmedUrl ? '' : selectedVideo?.fileName || '',
        source: trimmedUrl || selectedVideo?.fileName || 'Video',
        isLink: Boolean(trimmedUrl),
        startedAt: Date.now(),
        stage: trimmedUrl ? 'Checking the link...' : 'Queued for processing',
      });
      setActiveJob(null);
      setVideoUrl('');
      setSelectedVideo(null);
      setMoments(EMPTY_MOMENTS);
      setIsProcessing(false);
      addToast(
        'success',
        'Video added',
        videoJobs.some(isVideoRunning)
          ? 'It runs alongside your other videos (two at a time). Follow it on the Videos page, or add another.'
          : 'Follow it on the Videos page, or add another video right away.'
      );
    } catch (err: unknown) {
      const rawMsg = err instanceof Error ? err.message : 'Unknown connection error';
      const isConnectionErr =
        rawMsg.includes('Failed to fetch') ||
        rawMsg.includes('NetworkError') ||
        rawMsg.includes('connect');

      const userNotice = isConnectionErr
        ? 'Error: Cannot connect to local backend. Is FastAPI running?'
        : `Generation failed: ${rawMsg}`;

      setErrorMessage({
        message: userNotice,
        actionable: 'cd backend && uvicorn main:app --reload --port 8000',
      });
      addToast('error', 'Backend Unreachable', userNotice);
      setActiveJob(null);
      setIsProcessing(false);
      isSubmittingRef.current = false;
    } finally {
      isSubmittingRef.current = false;
    }
  };

  const handleReset = () => {
    if (eventSourceRef.current) eventSourceRef.current.close();
    setActiveJob(null);
    setOutputClips([]);
    setSelectedVideo(null);
    setVideoUrl('');
    setSettings(DEFAULT_SETTINGS);
    setErrorMessage(null);
  };

  /**
   * Permanent delete, only ever on the user's click: removes the video from the Clips folder
   * after a confirmation. Clips are never deleted automatically.
   */
  const handleDeleteClip = async (id: string) => {
    const clip = [...libraryClips, ...outputClips].find((c) => c.id === id);
    const ok = window.confirm(
      `Delete "${clip?.title || 'this clip'}" permanently?

The video file will be removed from your Clips folder. This cannot be undone.`
    );
    if (!ok) return;
    try {
      await deleteLibraryClip(id);
      setOutputClips((prev) => prev.filter((c) => c.id !== id));
      setLibraryClips((prev) => prev.filter((c) => c.id !== id));
      addToast('success', 'Clip deleted', 'The video was removed from your Clips folder.');
    } catch (e) {
      addToast('error', 'Delete failed', e instanceof Error ? e.message : String(e));
    }
  };

  /** Second confirmation answered yes: delete every clip in My Clips. */
  const handleDeleteAllClips = async () => {
    setDeletingAll(true);
    try {
      const r = await deleteAllLibraryClips();
      setOutputClips([]);
      await refreshLibrary();
      const extra = [
        r.kept_live ? `${r.kept_live} clip${r.kept_live === 1 ? '' : 's'} of a live session still recording were kept.` : '',
        r.failed.length ? `${r.failed.length} could not be deleted (close any player or folder using them and try again).` : '',
      ].filter(Boolean).join(' ');
      addToast(r.failed.length ? 'error' : 'success', `Deleted ${r.deleted} clip${r.deleted === 1 ? '' : 's'}`, extra || 'Your Clips folder is empty now.');
    } catch (e) {
      addToast('error', 'Could not delete the clips', e instanceof Error ? e.message : String(e));
    } finally {
      setDeletingAll(false);
      setDeleteAllStep(0);
    }
  };

  const isBackendReady =
    sysStatus && sysStatus.device !== 'Backend Offline' && sysStatus.device !== 'Offline';
  const remainingTokens = tokenStatus?.tokens_remaining ?? 50000;

  return (
    <div className="min-h-screen flex text-slate-100 dark:text-slate-100 font-sans selection:bg-violet-500/30 selection:text-white relative">
      {/* Caption styles' display fonts, so card samples look like the real captions */}
      <style>{captionFontFaces(BACKEND_URL)}</style>
      <Celebrate trigger={celebrate} />
      <AnimatePresence>
        {editingClip && (
          <ClipEditor
            key={editingClip.id}
            clip={editingClip}
            apiBase={BACKEND_URL}
            musicStyles={MUSIC_STYLES}
            onClose={() => setEditingClip(null)}
            onOpenStudio={() => openClipEditor(editingClip, 'studio')}
            notify={addToast}
            onDone={async (id) => {
              setEditingClip(null);
              setCelebrate((n) => n + 1);
              await refreshLibrary();
              // clips shown from the current job get the fresh version from the library too
              setOutputClips((prev) => prev.map((c) => (c.id === id ? { ...c, videoUrl: c.videoUrl.split('?')[0] + `?v=${Date.now()}` } : c)));
            }}
          />
        )}
      </AnimatePresence>
      <AnimatePresence>
        {studioClip && (
          <StudioEditor
            key={studioClip.id}
            clip={studioClip}
            apiBase={BACKEND_URL}
            onClose={() => setStudioClip(null)}
            notify={addToast}
            onDone={async (id) => {
              setStudioClip(null);
              setCelebrate((n) => n + 1);
              await refreshLibrary();
              setOutputClips((prev) => prev.map((c) => (c.id === id ? { ...c, videoUrl: c.videoUrl.split('?')[0] + `?v=${Date.now()}` } : c)));
            }}
          />
        )}
      </AnimatePresence>
      {/* Toast Notification Container */}
      <div className="fixed top-5 right-5 z-50 flex flex-col gap-2.5 max-w-sm pointer-events-none">
        <AnimatePresence>
          {toasts.map((t) => (
            <motion.div
              key={t.id}
              initial={{ opacity: 0, x: 24, scale: 0.95 }}
              animate={{ opacity: 1, x: 0, scale: 1 }}
              exit={{ opacity: 0, x: 20, scale: 0.9 }}
              transition={{ duration: 0.2 }}
              className="pointer-events-auto bg-slate-900/95 border border-slate-700/80 rounded-xl p-4 shadow-2xl backdrop-blur-xl flex items-start gap-3"
            >
              <div className="mt-0.5">
                {t.type === 'success' && <CheckCircle2 className="w-4 h-4 text-emerald-400" />}
                {t.type === 'error' && <AlertCircle className="w-4 h-4 text-rose-400" />}
                {t.type === 'info' && <Sparkles className="w-4 h-4 text-cyan-400" />}
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-xs font-bold text-white">{t.title}</p>
                {t.message && <p className="text-[11px] text-slate-400 mt-0.5">{t.message}</p>}
              </div>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>

      {/* Mobile Drawer Overlay */}
      <AnimatePresence>
        {isMobileSidebarOpen && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={() => setIsMobileSidebarOpen(false)}
            className="fixed inset-0 bg-black/60 backdrop-blur-xs z-40 md:hidden"
          />
        )}
      </AnimatePresence>

      {/* 1. Sidebar (Clean, Spacious Navigation) */}
      <aside
        className={`fixed md:sticky top-0 h-screen z-50 flex flex-col justify-between shrink-0 transition-transform duration-300 w-64 lg:w-72 bg-slate-900 border-r border-slate-800 p-6 ${
          isMobileSidebarOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'
        }`}
      >
        <div className="space-y-6">
          {/* Logo / Brand */}
          <div className="flex items-center justify-between pb-4 border-b border-slate-800">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl bg-blue-600 text-white flex items-center justify-center shadow-md">
                <Video className="w-5 h-5" />
              </div>
              <div>
                <span className="text-base font-extrabold text-white tracking-tight block">
                  AutoShorts AI
                </span>
                <span className="text-[11px] font-mono text-cyan-400 font-semibold tracking-wide">
                  100% Local Studio
                </span>
              </div>
            </div>

            <button
              onClick={() => setIsMobileSidebarOpen(false)}
              className="p-2 rounded-xl text-slate-400 hover:text-white hover:bg-slate-800 md:hidden cursor-pointer"
              aria-label="Close menu"
            >
              <X className="w-5 h-5" />
            </button>
          </div>

          {/* Navigation Links */}
          <nav className="space-y-1.5">
            {[
              { id: 'dashboard', label: 'Dashboard', icon: Zap },
              { id: 'live', label: 'Live Streams', icon: Radio, count: liveSessions.filter(isRunning).length, live: true },
              { id: 'videos', label: 'Videos', icon: Clapperboard, count: videoJobs.filter(isVideoRunning).length },
              { id: 'my-clips', label: 'My Clips', icon: Film, count: libraryClips.length },
              { id: 'campaigns', label: 'Campaigns', icon: Megaphone },
              { id: 'posting', label: 'Posting', icon: Send },
              { id: 'insights', label: 'Insights', icon: TrendingUp },
              { id: 'templates', label: 'Templates', icon: LayoutTemplate },
              { id: 'settings', label: 'Settings', icon: Settings2 },
            ].map((item) => {
              const Icon = item.icon;
              const isActive = activeNav === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => {
                    setActiveNav(item.id as NavTab);
                    if (item.id === 'live') setSelectedLiveId(null);
                    if (item.id === 'videos') setSelectedVideoId(null);
                    setIsMobileSidebarOpen(false);
                  }}
                  className={`relative w-full flex items-center justify-between px-3.5 py-2.5 rounded-xl text-xs font-semibold transition-colors duration-200 cursor-pointer ${
                    isActive ? 'text-slate-50' : 'text-slate-400 hover:text-slate-100 hover:bg-slate-950/50'
                  }`}
                >
                  {isActive && (
                    <motion.span
                      layoutId="nav-active"
                      className="absolute inset-0 rounded-xl bg-blue-600/15 border border-blue-500/40"
                      transition={{ type: 'spring', stiffness: 520, damping: 38 }}
                    />
                  )}
                  <div className="relative z-10 flex items-center gap-3">
                    <Icon
                      className={`w-4 h-4 transition-colors ${
                        isActive ? 'text-blue-400' : 'text-slate-400'
                      }`}
                    />
                    <span>{item.label}</span>
                  </div>
                  {item.count && 'live' in item ? (
                    <span className="relative z-10 flex items-center gap-1.5 text-[11px] font-mono px-2 py-0.5 rounded-xl bg-emerald-500/15 text-emerald-300 border border-emerald-500/35 font-bold">
                      <span className="w-1.5 h-1.5 rounded-xl bg-emerald-400 animate-pulse" />
                      {item.count}
                    </span>
                  ) : item.count ? (
                    <span className="relative z-10 text-[11px] font-mono px-2 py-0.5 rounded-xl bg-blue-500/15 text-blue-300 border border-blue-500/30 font-bold">
                      {item.count}
                    </span>
                  ) : null}
                </button>
              );
            })}
          </nav>
        </div>

        {/* Sidebar Bottom: AI Engine & Privacy Cards */}
        <div className="space-y-3 pt-4 border-t border-slate-800">
          {/* AI Highlight Engine Quick Selector */}
          <div className="p-4 bg-slate-950/60 border border-slate-800 rounded-xl space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider flex items-center gap-1.5">
                <Sparkles className="w-3.5 h-3.5 text-blue-400" />
                <span>Moment finder</span>
              </span>
              <button
                onClick={() => setIsSettingsModalOpen(true)}
                className="text-[11px] text-blue-400 hover:text-blue-300 font-bold transition flex items-center gap-0.5 cursor-pointer"
              >
                <span>Config</span>
                <ChevronRight className="w-3 h-3" />
              </button>
            </div>
            <button
              onClick={() => setIsSettingsModalOpen(true)}
              className="w-full text-left px-3 py-2.5 bg-slate-900 hover:bg-slate-800/80 border border-slate-800 rounded-xl flex items-center justify-between transition cursor-pointer group"
            >
              <div className="min-w-0 pr-2">
                <p className="text-xs font-bold text-white truncate group-hover:text-blue-400 transition-colors">
                  {aiProvider === 'gemini'
                    ? 'Google Gemini AI'
                    : aiProvider === 'openai'
                    ? 'OpenAI (GPT-4o)'
                    : aiProvider === 'anthropic'
                    ? 'Claude 3.5 Haiku'
                    : aiProvider === 'groq'
                    ? 'Groq LPU (Llama 3.3)'
                    : 'Built-in (offline)'}
                </p>
                <p className="text-[10px] text-slate-400 truncate mt-0.5">
                  {aiProvider === 'local' ? 'Free, runs on this PC' : 'Using your API key'}
                </p>
              </div>
              <span
                className={`w-2 h-2 rounded-xl shrink-0 ${
                  aiProvider === 'local' ? 'bg-emerald-400' : 'bg-blue-400 animate-pulse'
                }`}
              />
            </button>
          </div>

          {/* 100% Private & Offline Status */}
          <div className="p-4 bg-slate-950/60 border border-slate-800 rounded-xl space-y-1.5">
            <div className="flex items-center gap-2 text-xs font-bold text-white">
              <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0" />
              <span>Private by design</span>
            </div>
            <p className="text-[11px] text-slate-400 leading-relaxed">
              Your videos never leave this PC. No cloud, no tracking, no fees.
            </p>
          </div>
        </div>
      </aside>

      {/* 2. Main Content Canvas */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Navigation & Status Bar */}
        <header className="sticky top-0 z-30 h-16 bg-slate-900/85 backdrop-blur-xl border-b border-slate-800 px-6 md:px-10 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <button
              onClick={() => setIsMobileSidebarOpen(true)}
              className="p-2 rounded-xl bg-slate-950/70 text-slate-300 hover:text-white border border-slate-800 md:hidden cursor-pointer"
              aria-label="Open menu"
            >
              <Menu className="w-4 h-4" />
            </button>
            <div className="flex items-center gap-2 text-xs text-slate-400 font-medium">
              <span>AutoShorts</span>
              <span className="text-slate-600">/</span>
              <span className="text-white capitalize font-bold">
                {activeNav === 'my-clips' ? 'My Clips' : activeNav === 'live' ? 'Live Streams' : activeNav === 'videos' ? 'Videos' : activeNav === 'thumbnails' ? 'Thumbnail Maker' : activeNav === 'posting' ? 'Posting' : activeNav === 'insights' ? 'Insights' : activeNav === 'campaigns' ? 'Campaigns' : activeNav}
              </span>
            </div>
          </div>

          {/* Technical Status Badges with Tooltips & Dots */}
          <div className="flex items-center gap-2.5 text-xs">
            {isInitialLoading ? (
              <div className="flex items-center gap-2">
                <Skeleton className="w-24 h-8 rounded-xl" />
                <Skeleton className="w-28 h-8 rounded-xl" />
              </div>
            ) : (
              <>
                {/* One plain status pill: details on hover */}
                {(() => {
                  const gpu = Boolean(sysStatus?.hardwareAccel && sysStatus.hardwareAccel !== 'CPU');
                  const ok = Boolean(isBackendReady && sysStatus?.ffmpegAvailable);
                  const label = !isBackendReady
                    ? 'Backend offline'
                    : !sysStatus?.ffmpegAvailable
                    ? 'FFmpeg missing'
                    : gpu
                    ? 'Ready · GPU'
                    : 'Ready · CPU';
                  return (
                    <div
                      title={`Backend: ${isBackendReady ? 'running' : 'not reachable'} · ${gpu ? 'NVIDIA GPU speeds things up' : 'no GPU, using the CPU (slower)'} · FFmpeg: ${sysStatus?.ffmpegAvailable ? 'found' : 'missing'}`}
                      className="hidden sm:flex items-center gap-2 px-3 py-1.5 rounded-xl bg-slate-950/70 border border-slate-800 text-slate-200 text-[11px] font-semibold"
                    >
                      <span className="relative flex w-2 h-2">
                        {ok && <span className="absolute inset-0 rounded-xl bg-emerald-400 animate-ping opacity-60" />}
                        <span
                          className={`relative w-2 h-2 rounded-xl ${
                            ok ? 'bg-emerald-400' : isBackendReady ? 'bg-amber-400' : 'bg-rose-500'
                          }`}
                        />
                      </span>
                      <span>{label}</span>
                    </div>
                  );
                })()}

                {/* Token Balance Pill */}
                <div className="flex items-center gap-2 px-3.5 py-1.5 rounded-xl bg-slate-950/70 border border-slate-800 text-slate-200 text-xs">
                  <Coins className="w-3.5 h-3.5 text-amber-400" />
                  <span className="font-mono font-bold text-white">
                    {remainingTokens.toLocaleString()}
                  </span>
                  <span className="text-slate-400 text-[11px]">Tokens</span>
                  <button
                    onClick={handleRefill}
                    disabled={isRefillingTokens}
                    title="Refill 50,000 tokens for free"
                    className="ml-1 pl-2 border-l border-slate-800 text-blue-400 hover:text-blue-300 font-bold transition flex items-center gap-1 cursor-pointer"
                  >
                    <PlusCircle className="w-3.5 h-3.5" />
                    <span>{isRefillingTokens ? '...' : '+50k'}</span>
                  </button>
                </div>

                {/* Dark / Light Mode Toggle */}
                <button
                  onClick={toggleTheme}
                  title={isDarkMode ? 'Switch to light mode' : 'Switch to dark mode'}
                  aria-label={isDarkMode ? 'Switch to light mode' : 'Switch to dark mode'}
                  className="p-2 rounded-xl bg-slate-950/70 hover:bg-slate-800 border border-slate-800 text-slate-300 hover:text-white transition cursor-pointer overflow-hidden"
                >
                  <AnimatePresence mode="wait" initial={false}>
                    <motion.span
                      key={isDarkMode ? 'sun' : 'moon'}
                      className="block"
                      initial={{ rotate: -90, scale: 0.4, opacity: 0 }}
                      animate={{ rotate: 0, scale: 1, opacity: 1 }}
                      exit={{ rotate: 90, scale: 0.4, opacity: 0 }}
                      transition={{ duration: 0.22 }}
                    >
                      {isDarkMode ? <Sun className="w-4 h-4 text-amber-400" /> : <Moon className="w-4 h-4 text-blue-500" />}
                    </motion.span>
                  </AnimatePresence>
                </button>

                {/* Refresh Status */}
                <button
                  onClick={fetchStatus}
                  disabled={isRefreshingStatus}
                  title="Refresh system status"
                  aria-label="Refresh system status"
                  className="p-2 rounded-xl bg-slate-950/70 hover:bg-slate-800 border border-slate-800 text-slate-300 hover:text-white transition cursor-pointer"
                >
                  <RefreshCw
                    className={`w-4 h-4 ${isRefreshingStatus ? 'animate-spin' : ''}`}
                  />
                </button>
              </>
            )}
          </div>
        </header>

        {/* Main View Area */}
        <main className="flex-1 overflow-y-auto p-6 md:p-10 max-w-6xl w-full mx-auto space-y-8">
          <AnimatePresence mode="wait">
            {/* VIEW 1: DASHBOARD */}
            {activeNav === 'dashboard' && (
              <motion.div
                key="dashboard"
                variants={pageTransitionVariants}
                initial="hidden"
                animate="show"
                exit="exit"
                className="space-y-8"
              >
                {/* Hero Header with Aligned 2-Step Stepper */}
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 md:p-8 space-y-6">
                  <motion.div
                    className="space-y-2.5 max-w-3xl"
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.35, ease: 'easeOut' }}
                  >
                    <h1 className="text-2xl md:text-3xl font-extrabold text-white tracking-tight">
                      Turn long videos into <span className="text-fresh">ready-to-post Shorts</span>
                    </h1>
                    <p className="text-sm text-slate-400 leading-relaxed">
                      Paste a link or upload a file. AutoShorts finds the best moments, frames them for vertical
                      screens, and adds captions. Live streams get clipped while they run — all locally on your PC.
                    </p>
                  </motion.div>

                  {/* 2-Step Progress Stepper Bar */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div
                      className={`flex items-center gap-3.5 px-4 py-3.5 rounded-xl border transition ${
                        selectedVideo || videoUrl.trim()
                          ? 'bg-emerald-500/10 border-emerald-500/35 text-white'
                          : 'bg-blue-500/10 border-blue-500/35 text-white'
                      }`}
                    >
                      <div
                        className={`w-7 h-7 rounded-xl font-mono font-bold text-xs flex items-center justify-center shrink-0 ${
                          selectedVideo || videoUrl.trim()
                            ? 'bg-emerald-600 text-white'
                            : 'bg-blue-600 text-white'
                        }`}
                      >
                        1
                      </div>
                      <div className="min-w-0">
                        <span className="block text-xs font-bold truncate">Add a video</span>
                        <span className="block text-[11px] text-slate-400 truncate">Link, past stream, or local file</span>
                      </div>
                    </div>

                    <div
                      className={`flex items-center gap-3.5 px-4 py-3.5 rounded-xl border transition ${
                        selectedVideo || videoUrl.trim()
                          ? 'bg-cyan-500/10 border-cyan-500/35 text-white'
                          : 'bg-slate-950/50 border-slate-800 text-slate-400'
                      }`}
                    >
                      <div
                        className={`w-7 h-7 rounded-xl font-mono font-bold text-xs flex items-center justify-center shrink-0 ${
                          selectedVideo || videoUrl.trim()
                            ? 'bg-cyan-600 text-white'
                            : 'bg-slate-800 text-slate-400'
                        }`}
                      >
                        2
                      </div>
                      <div className="min-w-0">
                        <span className="block text-xs font-bold truncate">Pick a style &amp; create</span>
                        <span className="block text-[11px] text-slate-400 truncate">Length, framing, captions &amp; audio</span>
                      </div>
                    </div>
                  </div>
                </div>

                {/* Contextual Actionable Error Banner */}
                {errorMessage && (
                  <motion.div
                    initial={{ opacity: 0, y: -10 }}
                    animate={{ opacity: 1, y: 0 }}
                    className="p-5 bg-rose-500/10 border border-rose-500/30 rounded-xl text-xs text-rose-300 space-y-2.5 shadow-xl"
                  >
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2.5 font-bold text-sm">
                        <AlertCircle className="w-4 h-4 text-rose-400 shrink-0" />
                        <span>{errorMessage.message}</span>
                      </div>
                      <div className="flex items-center gap-3 ml-4 shrink-0">
                        {/not a bot|cookies/i.test(errorMessage.message) && (
                          <button
                            onClick={() => {
                              setErrorMessage(null);
                              openYouTubeSignIn();
                            }}
                            className="px-3 py-1.5 rounded-xl bg-violet-600 text-white hover:bg-violet-500 font-bold cursor-pointer"
                          >
                            Fix it
                          </button>
                        )}
                        <button
                          onClick={() => setErrorMessage(null)}
                          className="text-rose-400 hover:text-white font-bold cursor-pointer"
                        >
                          Dismiss
                        </button>
                      </div>
                    </div>
                    {errorMessage.actionable && (
                      <div className="flex items-center gap-2 p-2.5 bg-slate-950/70 border border-rose-500/20 rounded-xl font-mono text-[11px] text-slate-200">
                        <Terminal className="w-3.5 h-3.5 text-cyan-400 shrink-0" />
                        <span>{errorMessage.actionable}</span>
                      </div>
                    )}
                  </motion.div>
                )}

                {/* Live sessions: each stream records on its own until it ends or Stop is pressed */}
                {liveSessions.some(isRunning) && (
                  <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-4">
                    <div className="space-y-1">
                      <span className="text-base font-bold text-slate-100 flex items-center gap-2">
                        <span className="w-2 h-2 rounded-xl bg-emerald-400 animate-pulse" />
                        Live sessions ({liveSessions.filter(isRunning).length})
                      </span>
                      <p className="text-xs text-slate-400 leading-relaxed">
                        Each stream is recorded on its own, and whenever its chat goes wild that moment becomes a short.
                        Paste another live link below to clip more streams at the same time.
                      </p>
                    </div>
                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                      {liveSessions.filter(isRunning).map((s) => (
                        <div
                          key={s.jobId}
                          className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-slate-950/60 border border-slate-800 rounded-xl p-4"
                        >
                          <div
                            className="min-w-0 space-y-1 cursor-pointer"
                            onClick={() => {
                              setSelectedLiveId(s.jobId);
                              setActiveNav('live');
                            }}
                          >
                            <p className="text-sm font-semibold text-slate-100 truncate">{s.title || s.url}</p>
                            <p className="text-xs text-slate-400 truncate">{s.stage}</p>
                            <p className="text-[11px] font-mono text-slate-500">
                              {s.clips.length} clip{s.clips.length === 1 ? '' : 's'} · started{' '}
                              {s.startedAt ? new Date(s.startedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : 'just now'}
                            </p>
                          </div>
                          <button
                            onClick={() => void handleStopLive(s.jobId)}
                            disabled={s.stopping}
                            className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-60 text-white text-xs font-semibold transition cursor-pointer shrink-0"
                          >
                            {s.stopping ? 'Stopping...' : 'Stop & finish'}
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Videos being clipped: each runs on its own, more can be added below */}
                {videoJobs.some(isVideoRunning) && (
                  <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-4">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                      <div className="space-y-1">
                        <span className="text-base font-bold text-slate-100 flex items-center gap-2">
                          <Clapperboard className="w-4 h-4 text-blue-400" />
                          Videos in progress ({videoJobs.filter(isVideoRunning).length})
                        </span>
                        <p className="text-xs text-slate-400">Add more below any time. Two are clipped at once; the rest wait their turn.</p>
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedVideoId(null);
                          setActiveNav('videos');
                        }}
                        className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-white text-xs font-semibold transition cursor-pointer shrink-0 self-start sm:self-auto"
                      >
                        Open Videos
                      </button>
                    </div>
                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                      {videoJobs.filter(isVideoRunning).map((v) => (
                        <VideoJobCard
                          key={v.jobId}
                          v={v}
                          compact
                          onCancel={(id) => void handleCancelVideo(id)}
                          onOpen={() => {
                            setSelectedVideoId(v.jobId);
                            setActiveNav('videos');
                          }}
                        />
                      ))}
                    </div>
                  </div>
                )}

                {/* Progressive Multi-Step Loading State */}
                {activeJob && (
                  <div className="space-y-6">
                    <ProgressBar
                      job={activeJob}
                      onRetry={handleProcess}
                      onCancel={() => {
                        // A live session keeps recording on the backend unless told to stop.
                        if (activeJob.status === 'live_recording') {
                          stopLiveJob(activeJob.jobId).catch(() => undefined);
                        }
                        if (eventSourceRef.current) eventSourceRef.current.close();
                        setActiveJob(null);
                      }}
                    />

                    {/* Meaningful Skeleton Preview for Rendering Clips */}
                    {activeJob.status !== 'completed' && activeJob.status !== 'failed' && activeJob.status !== 'live_recording' && (
                      <div className="space-y-3 pt-2">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-semibold text-slate-400">
                            Rendering {settings.clipCount} Vertical Shorts in Background...
                          </span>
                          <span className="text-xs font-mono text-cyan-400 font-bold">
                            {Math.round(activeJob.progress)}%
                          </span>
                        </div>
                        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                          {Array.from({ length: Math.min(settings.clipCount, 6) }).map((_, i) => (
                            <div
                              key={i}
                              className="bg-slate-900/60 border border-slate-800 rounded-xl p-4 space-y-3 shadow-xl"
                            >
                              <Skeleton className="aspect-[9/16] w-full rounded-xl" />
                              <Skeleton className="h-4 w-3/4 rounded-xl" />
                              <Skeleton className="h-3 w-1/2 rounded-xl" />
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* Completed Output Gallery */}
                {outputClips.length > 0 && (
                  <OutputGallery
                    clips={outputClips}
                    onReset={handleReset}
                    onDeleteClip={handleDeleteClip}
                    onEditClip={openClipEditor}
                  />
                )}

                {/* 3-Step Workflow Canvas */}
                {(!activeJob || activeJob.status === 'completed' || activeJob.status === 'failed') && (
                  <motion.div
                    variants={cardStaggerVariants}
                    initial="hidden"
                    animate="show"
                    className="space-y-8"
                  >
                    {/* Step 1: Video Source Card */}
                    <motion.section
                      variants={cardItemVariants}
                      className="bg-slate-900 border border-slate-800 rounded-xl p-6 md:p-8 space-y-6"
                    >
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-800">
                        <div>
                          <h2 className="text-base font-bold text-white flex items-center gap-2">
                            <span>1. Add your video</span>
                          </h2>
                          <p className="text-xs text-slate-400 mt-1">
                            Paste a YouTube, Twitch or Kick link (live streams work too) or upload a video from your PC.
                          </p>
                        </div>
                        {selectedVideo ? (
                          <span className="text-xs font-bold px-3 py-1.5 rounded-xl bg-emerald-500/10 text-emerald-400 border border-emerald-500/25 flex items-center gap-1.5 self-start sm:self-auto">
                            <CheckCircle2 className="w-3.5 h-3.5" /> Video File Ready
                          </span>
                        ) : videoUrl.trim() ? (
                          <span className="text-xs font-bold px-3 py-1.5 rounded-xl bg-blue-500/10 text-blue-300 border border-blue-500/25 flex items-center gap-1.5 self-start sm:self-auto">
                            <Globe className="w-3.5 h-3.5 text-cyan-400" /> Online Stream Attached
                          </span>
                        ) : null}
                      </div>

                      {/* Campaign the clips are made for (picked on the Campaigns page) */}
                      {activeCampaign ? (
                        <div className="flex flex-wrap items-center gap-3 p-4 rounded-xl border border-amber-500/35 bg-amber-500/10">
                          <Megaphone className="w-4 h-4 text-amber-400 shrink-0" />
                          <div className="min-w-0 flex-1">
                            <p className="text-xs font-bold text-amber-100 truncate">
                              Clipping for: {activeCampaign.title}{' '}
                              <span className="font-normal text-amber-300">({activeCampaign.source_name})</span>
                            </p>
                            <p className="text-[11px] text-amber-200/80 truncate">
                              {rulesSummary(activeCampaign.rules).join(' · ') || 'No length or hashtag rules'}
                              {activeCampaign.rules.min_sec || activeCampaign.rules.max_sec ? ' · clip length is kept inside the campaign range' : ''}
                            </p>
                          </div>
                          <button type="button" onClick={() => setActiveNav('campaigns')} className="text-xs font-semibold text-amber-300 hover:text-white cursor-pointer">
                            Change
                          </button>
                          <button type="button" onClick={() => setActiveCampaign(null)} className="p-1.5 rounded-xl text-amber-300 hover:text-white hover:bg-amber-500/20 cursor-pointer" aria-label="Stop clipping for this campaign" title="Stop clipping for this campaign">
                            <X className="w-4 h-4" />
                          </button>
                        </div>
                      ) : (
                        <button type="button" onClick={() => setActiveNav('campaigns')} className="flex items-center gap-2 text-xs text-slate-400 hover:text-amber-300 cursor-pointer">
                          <Megaphone className="w-3.5 h-3.5" /> Clipping for a paid campaign? Pick it on Campaigns and the clips follow its rules.
                        </button>
                      )}

                      {/* Mode Toggle Switch: Paste Link vs Past Stream vs Upload File */}
                      <div className="grid grid-cols-3 gap-2 p-1.5 bg-slate-950/80 rounded-xl w-full sm:w-fit border border-slate-800">
                        <button
                          type="button"
                          onClick={() => setVideoInputMode('link')}
                          className={`flex items-center justify-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition cursor-pointer ${
                            videoInputMode === 'link'
                              ? 'bg-blue-600 text-white shadow-sm'
                              : 'text-slate-400 hover:text-white'
                          }`}
                        >
                          <Link2 className="w-3.5 h-3.5" />
                          <span>Paste Link</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setVideoInputMode('vod');
                            if (selectedVideo) setSelectedVideo(null);
                          }}
                          title="Clip part of a stream that already ended, starting at the time you choose"
                          className={`flex items-center justify-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition cursor-pointer ${
                            videoInputMode === 'vod'
                              ? 'bg-blue-600 text-white shadow-sm'
                              : 'text-slate-400 hover:text-white'
                          }`}
                        >
                          <History className="w-3.5 h-3.5" />
                          <span>Past Stream</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => setVideoInputMode('upload')}
                          className={`flex items-center justify-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition cursor-pointer ${
                            videoInputMode === 'upload'
                              ? 'bg-blue-600 text-white shadow-sm'
                              : 'text-slate-400 hover:text-white'
                          }`}
                        >
                          <Upload className="w-3.5 h-3.5" />
                          <span>Upload File</span>
                        </button>
                      </div>

                      {/* Mode 1: Paste Link (YouTube, Twitch, Kick); also the link field of Past Stream */}
                      {(videoInputMode === 'link' || videoInputMode === 'vod') && (
                        <div className="space-y-5">
                          {/* Platform Badges with Muted Icons */}
                          <div className="flex flex-wrap items-center gap-2.5 text-xs text-slate-400">
                            <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider mr-1">
                              Supported:
                            </span>
                            <div className="flex items-center gap-1.5 px-3 py-1 rounded-xl bg-slate-950/70 border border-slate-800 text-slate-300 text-[11px] font-medium">
                              <svg className="w-3.5 h-3.5 text-red-500 fill-current" viewBox="0 0 24 24">
                                <path d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z"/>
                              </svg>
                              <span>YouTube</span>
                            </div>
                            <div className="flex items-center gap-1.5 px-3 py-1 rounded-xl bg-slate-950/70 border border-slate-800 text-slate-300 text-[11px] font-medium">
                              <svg className="w-3.5 h-3.5 text-purple-400 fill-current" viewBox="0 0 24 24">
                                <path d="M11.571 4.714h1.715v5.143H11.57zm4.715 0H18v5.143h-1.714zM6 0L1.714 4.286v15.428h5.143V24l4.286-4.286h3.428L22.286 12V0zm14.571 11.143l-3.428 3.428h-3.429l-3 3v-3H6.857V1.714h13.714z"/>
                              </svg>
                              <span>Twitch VOD</span>
                            </div>
                            <div className="flex items-center gap-1.5 px-3 py-1 rounded-xl bg-slate-950/70 border border-slate-800 text-slate-300 text-[11px] font-medium">
                              <svg className="w-3.5 h-3.5 text-emerald-400 fill-current" viewBox="0 0 24 24">
                                <path d="M2.5 0v24h6.5v-7.5h2.5L16.5 24h6L14.5 12.5 21.5 0h-6L11.5 7.5H9V0H2.5z"/>
                              </svg>
                              <span>Kick</span>
                            </div>
                          </div>

                          {/* Link Input Field */}
                          <div className="relative flex items-center">
                            <div className="absolute left-4 text-slate-400 pointer-events-none">
                              <Globe className="w-4 h-4 text-blue-400" />
                            </div>
                            <input
                              type="url"
                              value={videoUrl}
                              onChange={(e) => {
                                setVideoUrl(e.target.value);
                                if (selectedVideo) setSelectedVideo(null);
                              }}
                              placeholder={videoInputMode === 'vod' ? 'Paste the link of a past stream (YouTube, Twitch or Kick)' : 'Paste a YouTube, Twitch, or Kick video link'}
                              className="w-full bg-slate-950/80 border border-slate-800 focus:border-blue-500 rounded-xl pl-11 pr-12 py-3.5 text-xs text-white placeholder:text-slate-500 transition"
                            />
                            {videoUrl.trim() && (
                              <button
                                type="button"
                                onClick={() => setVideoUrl('')}
                                className="absolute right-3 p-1.5 text-slate-400 hover:text-white hover:bg-slate-800 rounded-xl transition cursor-pointer"
                                title="Clear URL"
                              >
                                <X className="w-4 h-4" />
                              </button>
                            )}
                          </div>

                          {videoUrl.trim() && (
                            <div className="p-3.5 bg-blue-500/10 border border-blue-500/25 rounded-xl flex items-center justify-between text-xs">
                              <div className="flex items-center gap-2.5 text-blue-300 font-medium min-w-0 pr-3">
                                <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                                <span className="truncate">Target: {videoUrl.trim()}</span>
                              </div>
                              <span className="text-[10px] font-mono px-2.5 py-0.5 rounded-xl bg-blue-500/20 text-blue-300 border border-blue-500/30 font-bold shrink-0">
                                Ready to fetch
                              </span>
                            </div>
                          )}

                          <div className={`grid grid-cols-1 ${videoInputMode === 'link' ? 'md:grid-cols-2' : ''} gap-4`}>
                            {videoInputMode === 'link' && (
                              <button
                                type="button"
                                onClick={() => setLiveReactions((v) => !v)}
                                className={`w-full flex items-center justify-between gap-4 p-4 rounded-xl border text-left transition cursor-pointer ${
                                  liveReactions
                                    ? 'bg-blue-500/10 border-blue-500/45'
                                    : 'bg-slate-950/50 border-slate-800 hover:border-slate-700'
                                }`}
                                title="Besides chat spikes, the app listens to the stream: when the streamer shouts, laughs or reacts to something new (&quot;no way!&quot;, &quot;is that Miami?!&quot;), it clips from a few seconds before until the reaction is over."
                              >
                                <span className="min-w-0 space-y-1">
                                  <span className="block text-xs font-semibold text-white">Live streams: clip reactions</span>
                                  <span className="block text-[11px] text-slate-400 leading-relaxed">
                                    Shouts, laughs and &quot;no way!&quot; moments, even when chat stays quiet.
                                  </span>
                                </span>
                                <span className={`relative w-10 h-6 rounded-xl transition shrink-0 ${liveReactions ? 'bg-blue-600' : 'bg-slate-700'}`}>
                                  <span className={`absolute top-1 w-4 h-4 rounded-xl bg-white shadow transition-all ${liveReactions ? 'left-5' : 'left-1'}`} />
                                </span>
                              </button>
                            )}

                            <button
                              type="button"
                              onClick={() => setReelFormat((v) => !v)}
                              className={`w-full flex items-center justify-between gap-4 p-4 rounded-xl border text-left transition cursor-pointer ${
                                reelFormat
                                  ? 'bg-blue-500/10 border-blue-500/45'
                                  : 'bg-slate-950/50 border-slate-800 hover:border-slate-700'
                              }`}
                              title="10-25 s clips that start 1-2 s before the peak; facecam on top and gameplay below; a 'Bro ... 😭' hook caption in the middle; word-by-word subtitles; punch-in zoom and a boom on the payoff."
                            >
                              <span className="min-w-0 space-y-1">
                                <span className="block text-xs font-semibold text-white">Reel format</span>
                                <span className="block text-[11px] text-slate-400 leading-relaxed">
                                  Split screen, &quot;Bro ... 😭&quot; hook, punch-in &amp; boom, 10–25 s, title + tags.
                                </span>
                              </span>
                              <span className={`relative w-10 h-6 rounded-xl transition shrink-0 ${reelFormat ? 'bg-blue-600' : 'bg-slate-700'}`}>
                                <span className={`absolute top-1 w-4 h-4 rounded-xl bg-white shadow transition-all ${reelFormat ? 'left-5' : 'left-1'}`} />
                              </span>
                            </button>
                          </div>
                        </div>
                      )}

                      {/* Past Stream: where to start (and stop), plus chat replay */}
                      {videoInputMode === 'vod' && (() => {
                        const from = parseClock(vodStart);
                        const to = parseClock(vodEnd);
                        const bad = Number.isNaN(from) || Number.isNaN(to);
                        const tooShort = !bad && from !== null && to !== null && to <= from + 10;
                        const isYouTube = /(youtube\.com|youtu\.be)/i.test(videoUrl);
                        return (
                          <div className="p-4 bg-slate-950/60 border border-slate-800 rounded-xl space-y-4">
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                              <label className="space-y-1.5 block">
                                <span className="text-[11px] font-semibold text-slate-300 flex items-center gap-1.5">
                                  <Clock className="w-3.5 h-3.5 text-violet-400" /> Start at
                                </span>
                                <input
                                  type="text"
                                  inputMode="numeric"
                                  value={vodStart}
                                  onChange={(e) => setVodStart(e.target.value)}
                                  placeholder="0:00:00"
                                  title="Hours:minutes:seconds into the stream, e.g. 1:05:30. Empty = from the beginning."
                                  className="w-full bg-slate-950/80 border border-slate-800 focus:border-violet-500 focus:ring-1 focus:ring-violet-500 rounded-xl px-3.5 py-2.5 text-[11px] font-mono text-white placeholder:text-slate-500 transition"
                                />
                              </label>
                              <label className="space-y-1.5 block">
                                <span className="text-[11px] font-semibold text-slate-300 flex items-center gap-1.5">
                                  <Clock className="w-3.5 h-3.5 text-violet-400" /> Stop at <span className="text-slate-500 font-normal">(optional)</span>
                                </span>
                                <input
                                  type="text"
                                  inputMode="numeric"
                                  value={vodEnd}
                                  onChange={(e) => setVodEnd(e.target.value)}
                                  placeholder="to the end"
                                  title="Hours:minutes:seconds into the stream. Empty = to the end."
                                  className="w-full bg-slate-950/80 border border-slate-800 focus:border-violet-500 focus:ring-1 focus:ring-violet-500 rounded-xl px-3.5 py-2.5 text-[11px] font-mono text-white placeholder:text-slate-500 transition"
                                />
                              </label>
                            </div>
                            <p className={`text-[11px] ${bad || tooShort ? 'text-rose-400' : 'text-slate-400'}`}>
                              {bad
                                ? 'Write times as hours:minutes:seconds, for example 1:05:30.'
                                : tooShort
                                  ? 'Stop at must be at least 10 seconds after Start at.'
                                  : `Only this part is downloaded and clipped: ${formatClock(from ?? 0)} to ${to !== null ? formatClock(to) : 'the end'}${to !== null ? ` (${formatClock(to - (from ?? 0))} long)` : ''}.`}
                            </p>
                            <button
                              type="button"
                              onClick={() => setVodChat((v) => !v)}
                              className="w-full flex items-center justify-between gap-3 text-left cursor-pointer"
                              title="YouTube keeps the chat of past live streams. Clips then start 5 s before chat goes wild and end when it calms, like live clipping."
                            >
                              <span className="min-w-0">
                                <span className="block text-xs font-semibold text-white">Find moments from the chat replay</span>
                                <span className="block text-[11px] text-slate-400">
                                  {isYouTube || !videoUrl.trim()
                                    ? 'Clips where chat went wild. If there is no replay, it uses the talk and audio.'
                                    : 'Only YouTube keeps chat replays. Twitch and Kick past streams are clipped from the talk and audio.'}
                                </span>
                              </span>
                              <span className={`relative w-10 h-6 rounded-full transition shrink-0 ${vodChat ? 'bg-violet-600' : 'bg-slate-700'}`}>
                                <span className={`absolute top-1 w-4 h-4 rounded-full bg-white shadow transition-all ${vodChat ? 'left-5' : 'left-1'}`} />
                              </span>
                            </button>
                          </div>
                        );
                      })()}

                      {/* Mode 2: Upload File / Local Path */}
                      {videoInputMode === 'upload' && (
                        <div className="space-y-4">
                          {selectedVideo ? (
                            <div className="p-4 bg-slate-950/80 border border-slate-800 rounded-xl flex items-center justify-between">
                              <div className="flex items-center gap-3.5 min-w-0">
                                <div className="w-10 h-10 rounded-xl bg-violet-500/15 text-violet-400 flex items-center justify-center shrink-0 border border-violet-500/20">
                                  <FileVideo className="w-5 h-5" />
                                </div>
                                <div className="min-w-0">
                                  <p className="text-sm font-bold text-white truncate">
                                    {selectedVideo.fileName}
                                  </p>
                                  <p className="text-xs text-slate-400 font-mono truncate">
                                    {selectedVideo.filePath || (selectedVideo.fileSize ? `${(selectedVideo.fileSize / (1024 * 1024)).toFixed(1)} MB` : 'Local Video')}
                                  </p>
                                </div>
                              </div>
                              <button
                                type="button"
                                onClick={() => setSelectedVideo(null)}
                                className="p-2 text-slate-400 hover:text-white hover:bg-slate-800 rounded-lg transition cursor-pointer ml-4"
                              >
                                <X className="w-4 h-4" />
                              </button>
                            </div>
                          ) : (
                            <>
                              <div
                                onClick={() => fileInputRef.current?.click()}
                                onDragOver={(e) => {
                                  e.preventDefault();
                                  setIsDragging(true);
                                }}
                                onDragLeave={() => setIsDragging(false)}
                                onDrop={(e) => {
                                  e.preventDefault();
                                  setIsDragging(false);
                                  if (e.dataTransfer.files?.[0]) handleFileUpload(e.dataTransfer.files[0]);
                                }}
                                className={`rounded-xl p-10 md:p-12 text-center cursor-pointer transition-all duration-200 border-2 border-dashed ${
                                  isDragging
                                    ? 'border-emerald-500 bg-emerald-500/10'
                                    : 'border-slate-700/80 hover:border-violet-500/80 bg-slate-950/40 hover:bg-violet-500/5'
                                }`}
                              >
                                <input
                                  ref={fileInputRef}
                                  type="file"
                                  accept="video/*,.mp4,.mov,.mkv,.webm"
                                  className="hidden"
                                  onChange={(e) => {
                                    if (e.target.files?.[0]) handleFileUpload(e.target.files[0]);
                                  }}
                                />
                                <div className="w-12 h-12 rounded-xl bg-violet-500/10 border border-violet-500/20 text-violet-400 flex items-center justify-center mx-auto mb-3 shadow-md">
                                  <Upload className="w-6 h-6" />
                                </div>
                                <p className="text-sm font-bold text-white">
                                  Click to select or drop video file here
                                </p>
                                <p className="text-xs text-slate-400 mt-1">
                                  MP4, MOV, MKV, WebM (up to 4K resolution)
                                </p>
                                {uploadProgress !== null && (
                                  <div className="mt-4 max-w-xs mx-auto">
                                    <div className="w-full bg-slate-800 h-2 rounded-full overflow-hidden">
                                      <div
                                        className="bg-blue-600 h-full transition-all duration-300"
                                        style={{ width: `${uploadProgress}%`, transition: 'width 600ms cubic-bezier(0.22, 1, 0.36, 1)' }}
                                      />
                                    </div>
                                    <span className="text-xs text-cyan-400 mt-1.5 block font-mono font-bold">
                                      Uploading {uploadProgress}%
                                    </span>
                                  </div>
                                )}
                              </div>

                              {/* Local Disk Path Option */}
                              <div className="pt-2">
                                <div className="flex items-center gap-2 text-xs text-slate-400 mb-2">
                                  <FolderOpen className="w-3.5 h-3.5 text-cyan-400" />
                                  <span>Or enter local file path on disk:</span>
                                </div>
                                <div className="flex gap-2.5">
                                  <input
                                    type="text"
                                    value={localPathInput}
                                    onChange={(e) => setLocalPathInput(e.target.value)}
                                    placeholder="e.g. C:\Videos\raw_podcast.mp4"
                                    className="flex-1 bg-slate-950/80 border border-slate-800 focus:border-violet-500 focus:ring-1 focus:ring-violet-500 rounded-xl px-4 py-2.5 text-xs text-white placeholder:text-slate-500"
                                  />
                                  <button
                                    type="button"
                                    onClick={handleRegisterLocalPath}
                                    disabled={isRegisteringPath || !localPathInput.trim()}
                                    className="px-4 py-2.5 bg-slate-800 hover:bg-violet-600 text-white rounded-xl text-xs font-bold transition disabled:opacity-50 cursor-pointer"
                                  >
                                    {isRegisteringPath ? 'Verifying...' : 'Set Path'}
                                  </button>
                                </div>
                              </div>
                            </>
                          )}
                        </div>
                      )}

                      {/* Clip-worthy moments: typed times or screenshots, for any non-live video */}
                      <MomentsInput value={moments} onChange={setMoments} isLink={videoInputMode !== 'upload'} />
                    </motion.section>

                    {/* Step 2: Clip Settings & Action Bar */}
                    <motion.div
                      variants={cardStaggerVariants}
                      initial="hidden"
                      animate="show"
                      className="space-y-8"
                    >
                      <motion.section
                        variants={cardItemVariants}
                        className="bg-slate-900 border border-slate-800 rounded-xl p-6 md:p-8 space-y-8"
                      >
                        <div className="space-y-1 pb-4 border-b border-slate-800">
                          <h2 className="text-base font-bold text-white">
                            2. Choose how your clips look
                          </h2>
                          <p className="text-xs text-slate-400">
                            How many clips, how long, the layout, and the caption style. The defaults work well, so you can skip this.
                          </p>
                        </div>

                            {/* Clip Count & Duration Cards */}
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-6 items-stretch">
                              <div className="p-5 rounded-xl bg-slate-950/50 border border-slate-800 flex flex-col justify-between space-y-5">
                                <div className="space-y-4">
                                  <div className="flex justify-between items-center text-xs">
                                    <span className="font-bold text-slate-200 flex items-center gap-2">
                                      <Sliders className="w-4 h-4 text-blue-400" />
                                      <span>Number of Clips</span>
                                    </span>
                                    <span className="font-mono font-bold text-cyan-400 px-2.5 py-0.5 rounded-xl bg-cyan-500/10 border border-cyan-500/25 flex items-center gap-1">
                                      <AnimatePresence mode="popLayout" initial={false}>
                                        <motion.span
                                          key={settings.clipCount}
                                          initial={{ y: -8, opacity: 0 }}
                                          animate={{ y: 0, opacity: 1 }}
                                          exit={{ y: 8, opacity: 0 }}
                                          transition={{ duration: 0.15 }}
                                          className="inline-block"
                                        >
                                          {settings.clipCount}
                                        </motion.span>
                                      </AnimatePresence>
                                      {settings.clipCount === 1 ? 'Clip' : 'Clips'}
                                    </span>
                                  </div>
                                  <SmoothSlider
                                    min={1}
                                    max={MAX_CLIPS}
                                    value={settings.clipCount}
                                    onChange={(clipCount) => setSettings({ ...settings, clipCount })}
                                    marks={[1, 10, 20, 30]}
                                    label="Number of clips"
                                  />
                                </div>
                                <p className="text-[11px] text-slate-400 leading-relaxed pt-1">
                                  {settings.clipCount > 15
                                    ? 'Lots of clips: works best on long videos (an hour or more). Each clip takes about a minute to make.'
                                    : 'The best moments first. Longer videos naturally yield more highlights.'}
                                </p>
                              </div>

                              <div className="p-5 rounded-xl bg-slate-950/50 border border-slate-800 flex flex-col justify-between space-y-5">
                                <div className="space-y-4">
                                  <div className="flex justify-between items-center text-xs">
                                    <span className="font-bold text-slate-200 flex items-center gap-2">
                                      <Clock className="w-4 h-4 text-blue-400" />
                                      <span>Clip length</span>
                                    </span>
                                    <span className="font-mono font-bold text-cyan-400 px-2.5 py-0.5 rounded-xl bg-cyan-500/10 border border-cyan-500/25">
                                      {settings.useRange
                                        ? `${settings.minDuration ?? 15}-${settings.maxDuration ?? 60}s`
                                        : settings.duration === 'auto'
                                        ? `Auto · ${AUTO_LENGTH[0]}-${AUTO_LENGTH[1]}s`
                                        : `${settings.duration}s`}
                                    </span>
                                  </div>
                                  {/* Mode: one length, Auto (each clip as long as its moment), or a min-max range */}
                                  <div className="grid grid-cols-3 gap-2 p-1 bg-slate-900 rounded-xl border border-slate-800">
                                    {(
                                      [
                                        { id: 'fixed', label: 'Fixed' },
                                        { id: 'auto', label: 'Auto' },
                                        { id: 'range', label: 'Range' },
                                      ] as const
                                    ).map((m) => {
                                      const mode = settings.useRange ? 'range' : settings.duration === 'auto' ? 'auto' : 'fixed';
                                      return (
                                        <button
                                          key={m.id}
                                          type="button"
                                          onClick={() =>
                                            setSettings(
                                              m.id === 'range'
                                                ? { ...settings, useRange: true }
                                                : m.id === 'auto'
                                                ? { ...settings, useRange: false, duration: 'auto' }
                                                : {
                                                    ...settings,
                                                    useRange: false,
                                                    duration: typeof settings.duration === 'number' ? settings.duration : 60,
                                                  }
                                            )
                                          }
                                          className={`relative py-2 rounded-xl text-xs font-bold transition-colors cursor-pointer ${
                                            mode === m.id
                                              ? 'text-white'
                                              : 'text-slate-400 hover:text-white'
                                          }`}
                                        >
                                          {mode === m.id && (
                                            <motion.span
                                              layoutId="length-mode"
                                              className="absolute inset-0 rounded-xl bg-blue-600"
                                              transition={{ type: 'spring', stiffness: 500, damping: 36 }}
                                            />
                                          )}
                                          <span className="relative">{m.label}</span>
                                        </button>
                                      );
                                    })}
                                  </div>

                                  <AnimatePresence mode="wait" initial={false}>
                                    {!settings.useRange && settings.duration !== 'auto' && (
                                      <motion.div
                                        key="fixed"
                                        initial={{ opacity: 0, y: 6 }}
                                        animate={{ opacity: 1, y: 0 }}
                                        exit={{ opacity: 0, y: -6 }}
                                        transition={{ duration: 0.18 }}
                                      >
                                        <SmoothSlider
                                          min={LENGTH_MIN}
                                          max={LENGTH_MAX}
                                          step={5}
                                          value={typeof settings.duration === 'number' ? settings.duration : 60}
                                          onChange={(duration) => setSettings({ ...settings, duration })}
                                          marks={[10, 30, 60, 90, 120]}
                                          formatMark={(m) => `${m}s`}
                                          label="Clip length in seconds"
                                        />
                                      </motion.div>
                                    )}
                                    {!settings.useRange && settings.duration === 'auto' && (
                                      <motion.p
                                        key="auto"
                                        className="text-xs text-slate-400 leading-relaxed p-3 rounded-xl bg-slate-900/70 border border-slate-800"
                                        initial={{ opacity: 0, y: 6 }}
                                        animate={{ opacity: 1, y: 0 }}
                                        exit={{ opacity: 0, y: -6 }}
                                        transition={{ duration: 0.18 }}
                                      >
                                        Each clip automatically matches its moment length, between {AUTO_LENGTH[0]} and {AUTO_LENGTH[1]} seconds.
                                      </motion.p>
                                    )}
                                    {settings.useRange && (
                                      <motion.div
                                        key="range"
                                        className="space-y-4"
                                        initial={{ opacity: 0, y: 6 }}
                                        animate={{ opacity: 1, y: 0 }}
                                        exit={{ opacity: 0, y: -6 }}
                                        transition={{ duration: 0.18 }}
                                      >
                                        {(
                                          [
                                            { key: 'minDuration', label: 'Shortest', def: 15 },
                                            { key: 'maxDuration', label: 'Longest', def: 60 },
                                          ] as const
                                        ).map((f) => (
                                          <div key={f.key} className="space-y-1.5">
                                            <div className="flex justify-between items-center text-[11px]">
                                              <span className="text-slate-300 font-semibold">{f.label}</span>
                                              <span className="font-mono font-bold text-cyan-400">{settings[f.key] ?? f.def}s</span>
                                            </div>
                                            <SmoothSlider
                                              min={LENGTH_MIN}
                                              max={LENGTH_MAX}
                                              step={5}
                                              value={settings[f.key] ?? f.def}
                                              onChange={(v) => {
                                                const next = { ...settings, [f.key]: v };
                                                if (f.key === 'minDuration' && v > (next.maxDuration ?? 60)) next.maxDuration = v;
                                                if (f.key === 'maxDuration' && v < (next.minDuration ?? 15)) next.minDuration = v;
                                                setSettings(next);
                                              }}
                                              label={`${f.label} clip in seconds`}
                                              compact
                                            />
                                          </div>
                                        ))}
                                      </motion.div>
                                    )}
                                  </AnimatePresence>
                                </div>
                                <p className="text-[11px] text-slate-400 leading-relaxed pt-1">
                                  {settings.useRange
                                    ? `Starts on the strongest hook line and finishes naturally between ${settings.minDuration ?? 15}s and ${settings.maxDuration ?? 60}s.`
                                    : 'Target clip length; pauses and hook openings adjust naturally around it.'}
                                </p>
                              </div>
                            </div>

                            {/* Templates Grid with Category Filters & Clean Previews */}
                            <div className="space-y-5 pt-6 border-t border-slate-800">
                              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                                <div>
                                  <span className="text-xs font-bold text-slate-100 flex items-center gap-2">
                                    <Layers className="w-4 h-4 text-blue-400" />
                                    <span>Visual 9:16 Template</span>
                                  </span>
                                  <p className="text-[11px] text-slate-400 mt-1 pl-6">
                                    Target 1080×1920 layout mode tailored for your content type.
                                  </p>
                                </div>

                                {/* Category Filters */}
                                <div className="flex flex-wrap items-center gap-1.5 p-1 bg-slate-950/80 rounded-xl border border-slate-800 self-start sm:self-auto">
                                  {TEMPLATE_CATEGORIES.map((cat) => {
                                    const isCatActive = templateCategory === cat.id;
                                    return (
                                      <button
                                        key={cat.id}
                                        type="button"
                                        onClick={() => setTemplateCategory(cat.id)}
                                        className={`px-3 py-1.5 rounded-xl text-[11px] font-bold transition cursor-pointer ${
                                          isCatActive
                                            ? 'bg-blue-600 text-white shadow-sm'
                                            : 'text-slate-400 hover:text-white hover:bg-slate-900'
                                        }`}
                                      >
                                        {cat.label}
                                      </button>
                                    );
                                  })}
                                </div>
                              </div>

                              <p className="text-[11px] font-mono text-slate-400">
                                {pickModeLabel(settings.templates, 'layout')}
                              </p>

                              {/* Templates Cards Grid */}
                              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5 max-h-[540px] overflow-y-auto p-1 pr-2">
                                {TEMPLATE_REGISTRY.filter((t) =>
                                  templateCategory === 'all' ? true : t.category === templateCategory
                                ).map((tmpl) => {
                                  const isSelected = settings.templates.includes(tmpl.id);
                                  const inMix = isSelected && settings.templates.length > 1;
                                  return (
                                    <div
                                      key={tmpl.id}
                                      onClick={() => toggleTemplate(tmpl.id)}
                                      className={`lift rounded-xl border overflow-hidden transition-all duration-200 cursor-pointer flex flex-col justify-between group ${
                                        isSelected
                                          ? 'bg-blue-500/10 border-blue-500 ring-1 ring-blue-500/35'
                                          : 'bg-slate-950/50 border-slate-800 hover:border-slate-700 hover:bg-slate-900/60'
                                      }`}
                                    >
                                      <div className="p-4 pb-0">
                                        <div className="w-full h-32 rounded-xl overflow-hidden border border-slate-800 relative">
                                          {tmpl.preview}
                                        </div>
                                      </div>
                                      <div className="p-4 space-y-2">
                                        <div className="flex items-center justify-between gap-2">
                                          <span className="text-xs font-bold text-white truncate group-hover:text-blue-400 transition-colors">
                                            {tmpl.name}
                                          </span>
                                          <span className="text-[10px] font-mono px-2 py-0.5 rounded-xl bg-slate-800 text-slate-300 shrink-0">
                                            {tmpl.tag}
                                          </span>
                                        </div>
                                        <p className="text-[11px] text-slate-400 leading-relaxed line-clamp-2">
                                          {tmpl.desc}
                                        </p>
                                        <div className="pt-2 flex items-center justify-between">
                                          <span
                                            className={`text-[10px] font-mono px-2.5 py-0.5 rounded-xl font-bold ${
                                              isSelected
                                                ? 'bg-blue-600 text-white'
                                                : 'bg-slate-800 text-slate-400 group-hover:text-slate-200'
                                            }`}
                                          >
                                            {isSelected ? (inMix ? 'In mix' : tmpl.id === 'auto' ? 'Auto' : 'Always used') : tmpl.id === 'auto' ? 'Use Auto' : 'Add'}
                                          </span>
                                          {isSelected && <Check className="w-4 h-4 text-cyan-400" />}
                                        </div>
                                      </div>
                                    </div>
                                  );
                                })}
                              </div>
                            </div>

                            {/* Subtitles & Typography */}
                            <div className="space-y-5 pt-6 border-t border-slate-800">
                              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                                <div>
                                  <div className="flex items-center gap-2">
                                    <Type className="w-4 h-4 text-blue-400" />
                                    <span className="text-xs font-bold text-slate-100">
                                      Subtitles &amp; Typography
                                    </span>
                                    <span className="text-[10px] px-2.5 py-0.5 rounded-xl bg-emerald-500/10 text-emerald-400 font-semibold border border-emerald-500/25">
                                      {SUBTITLE_REGISTRY.length} Styles · Zero Overlap
                                    </span>
                                  </div>
                                  <p className="text-[11px] text-slate-400 mt-1 pl-6">
                                    Hover a style (or tap it) to watch how the captions move in a clip.
                                  </p>
                                </div>

                                {/* Template Dropdown */}
                                <div className="flex items-center gap-2">
                                  <label htmlFor="subtitle-template-select" className="text-xs text-slate-400 font-medium whitespace-nowrap">
                                    Select Style:
                                  </label>
                                  <select
                                    id="subtitle-template-select"
                                    value={
                                      settings.subtitleStyles.includes('auto')
                                        ? 'auto'
                                        : settings.subtitleStyles.length > 1
                                        ? 'mix'
                                        : settings.subtitleStyle
                                    }
                                    onChange={(e) =>
                                      e.target.value !== 'mix' && selectSubtitleStyle(e.target.value as SubtitleStyle | 'auto')
                                    }
                                    className="text-xs bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-slate-200 font-medium focus:outline-none focus:border-blue-500 cursor-pointer"
                                  >
                                    <option value="auto">Auto (best per clip)</option>
                                    {settings.subtitleStyles.length > 1 && (
                                      <option value="mix" disabled>
                                        Mix of {settings.subtitleStyles.length} (tick cards below)
                                      </option>
                                    )}
                                    {SUBTITLE_REGISTRY.map((s) => (
                                      <option key={s.id} value={s.id}>
                                        {s.name} ({s.badge})
                                      </option>
                                    ))}
                                  </select>
                                </div>
                              </div>

                              <p className="text-[11px] font-mono text-slate-400">
                                {pickModeLabel(settings.subtitleStyles, 'caption style')}
                              </p>

                              {/* Caption Language + Subtitle Colors Cards */}
                              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                                <div className="p-4 rounded-xl bg-slate-950/50 border border-slate-800 flex flex-wrap items-center justify-between gap-3">
                                  <div>
                                    <span
                                      className="text-xs font-semibold text-slate-200 block"
                                      title="Auto writes English speech in English and Hindi / Hinglish speech as Hinglish in Latin letters (e.g. 'Ye game bahut mast hai'), like Indian gaming reels."
                                    >
                                      Caption language
                                    </span>
                                    <span className="text-[11px] text-slate-400 block mt-0.5">
                                      English or Hinglish in Latin letters
                                    </span>
                                  </div>
                                  <div className="flex flex-wrap items-center gap-2">
                                    {(
                                      [
                                        ['auto', 'Auto', 'English, or Hinglish when they speak Hindi'],
                                        ['english', 'English', 'Always English (Hindi speech gets translated)'],
                                        ['hinglish', 'Hinglish', 'Always Hinglish in Latin letters'],
                                      ] as const
                                    ).map(([id, label, tip]) => {
                                      const on = (settings.captionLanguage ?? 'auto') === id;
                                      return (
                                        <button
                                          key={id}
                                          type="button"
                                          title={tip}
                                          onClick={() => setSettings({ ...settings, captionLanguage: id })}
                                          className={`px-3 py-1.5 rounded-xl text-xs font-bold border transition cursor-pointer ${
                                            on
                                              ? 'bg-blue-600 text-white border-blue-500'
                                              : 'bg-slate-900 border-slate-800 text-slate-400 hover:text-white'
                                          }`}
                                        >
                                          {label}
                                        </button>
                                      );
                                    })}
                                  </div>
                                </div>

                                <div className="p-4 rounded-xl bg-slate-950/50 border border-slate-800 flex flex-wrap items-center justify-between gap-4">
                                  <div className="flex flex-wrap items-center gap-5">
                                    {/* Primary Text Color */}
                                    <div className="flex items-center gap-2">
                                      <label className="text-xs font-medium text-slate-300">Text:</label>
                                      <div
                                        className="w-7 h-7 rounded-xl border border-slate-600 hover:scale-105 transition-transform overflow-hidden relative cursor-pointer shrink-0"
                                        style={{ backgroundColor: settings.textColor || '#FFFFFF' }}
                                        title="Click to choose Primary Text Color"
                                      >
                                        <input
                                          type="color"
                                          value={settings.textColor || '#FFFFFF'}
                                          onChange={(e) =>
                                            setSettings({
                                              ...settings,
                                              textColor: e.target.value,
                                              customColors: true,
                                            })
                                          }
                                          className="opacity-0 absolute inset-0 w-full h-full cursor-pointer"
                                        />
                                      </div>
                                      <span className="text-[11px] font-mono text-slate-400 uppercase font-semibold">
                                        {settings.textColor || '#FFFFFF'}
                                      </span>
                                    </div>

                                    {/* Highlight Color */}
                                    <div className="flex items-center gap-2">
                                      <label className="text-xs font-medium text-slate-300">Highlight:</label>
                                      <div
                                        className="w-7 h-7 rounded-xl border border-slate-600 hover:scale-105 transition-transform overflow-hidden relative cursor-pointer shrink-0"
                                        style={{ backgroundColor: settings.highlightColor || '#FFE600' }}
                                        title="Click to choose Active Karaoke Highlight Color"
                                      >
                                        <input
                                          type="color"
                                          value={settings.highlightColor || '#FFE600'}
                                          onChange={(e) =>
                                            setSettings({
                                              ...settings,
                                              highlightColor: e.target.value,
                                              customColors: true,
                                            })
                                          }
                                          className="opacity-0 absolute inset-0 w-full h-full cursor-pointer"
                                        />
                                      </div>
                                      <span className="text-[11px] font-mono text-slate-400 uppercase font-semibold">
                                        {settings.highlightColor || '#FFE600'}
                                      </span>
                                    </div>
                                  </div>

                                  {/* Quick Swatches */}
                                  <div className="flex items-center gap-1.5">
                                    {settings.customColors ? (
                                      <button
                                        type="button"
                                        onClick={resetStyleColors}
                                        className="text-[11px] font-mono text-slate-400 hover:text-slate-100 underline underline-offset-2 mr-2 cursor-pointer"
                                        title="Go back to this subtitle style's own colors"
                                      >
                                        Reset
                                      </button>
                                    ) : null}
                                    {[
                                      { label: 'Soft Green', hex: '#2E7D32' },
                                      { label: 'Caramel Gold', hex: '#C69C6D' },
                                      { label: 'Electric Yellow', hex: '#FFFF00' },
                                      { label: 'Cream Beige', hex: '#F5E9DA' },
                                      { label: 'Deep Espresso', hex: '#3E2723' },
                                    ].map((swatch) => (
                                      <button
                                        key={swatch.hex}
                                        type="button"
                                        onClick={() =>
                                          setSettings({
                                            ...settings,
                                            highlightColor: swatch.hex,
                                            customColors: true,
                                          })
                                        }
                                        className="w-5 h-5 rounded-xl border border-slate-700 hover:scale-110 transition-transform cursor-pointer"
                                        style={{ backgroundColor: swatch.hex }}
                                        title={`Set highlight to ${swatch.label} (${swatch.hex})`}
                                      />
                                    ))}
                                  </div>
                                </div>
                              </div>

                              {/* Subtitle Cards with Live Typography Previews */}
                              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5 max-h-[480px] overflow-y-auto p-1 pr-2">
                                {/* Auto: best caption style per clip */}
                                <div
                                  onClick={() => toggleSubtitleStyle('auto')}
                                  className={`lift p-4 rounded-xl border transition-all duration-200 cursor-pointer flex flex-col justify-between ${
                                    settings.subtitleStyles.includes('auto')
                                      ? 'bg-emerald-500/10 border-emerald-500 ring-1 ring-emerald-500/35'
                                      : 'bg-slate-950/50 border-slate-800 hover:border-slate-700 hover:bg-slate-900/60'
                                  }`}
                                >
                                  <div className="space-y-2.5">
                                    <span className="text-xs font-bold text-slate-100 block">Auto</span>
                                    <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 h-24 flex items-center justify-center text-[11px] font-mono text-slate-400 text-center">
                                      best style per clip
                                    </div>
                                    <p className="text-[11px] text-slate-400 leading-relaxed">
                                      Hype moments get bold punchy captions, calm talk gets clean ones, gaming facecam clips get neon.
                                    </p>
                                  </div>
                                  <div className="pt-3 flex items-center justify-between">
                                    <span
                                      className={`text-[10px] font-mono px-2.5 py-0.5 rounded-xl font-bold ${
                                        settings.subtitleStyles.includes('auto')
                                          ? 'bg-emerald-600 text-white'
                                          : 'bg-slate-800 text-slate-300'
                                      }`}
                                    >
                                      {settings.subtitleStyles.includes('auto') ? 'Auto' : 'Use Auto'}
                                    </span>
                                    {settings.subtitleStyles.includes('auto') && <Check className="w-3.5 h-3.5 text-emerald-400" />}
                                  </div>
                                </div>
                                {SUBTITLE_REGISTRY.map((sub) => {
                                  const isSelected = settings.subtitleStyles.includes(sub.id);
                                  const inMix = isSelected && settings.subtitleStyles.length > 1;
                                  return (
                                    <div
                                      key={sub.id}
                                      onClick={() => {
                                        toggleSubtitleStyle(sub.id as SubtitleStyle);
                                        setPreviewSub(sub.id);
                                      }}
                                      onMouseEnter={() => setPreviewSub(sub.id)}
                                      onMouseLeave={() => setPreviewSub((cur) => (cur === sub.id ? null : cur))}
                                      className={`lift p-4 rounded-xl border transition-all duration-200 cursor-pointer flex flex-col justify-between group ${
                                        isSelected
                                          ? 'bg-emerald-500/10 border-emerald-500 ring-1 ring-emerald-500/35'
                                          : 'bg-slate-950/50 border-slate-800 hover:border-slate-700 hover:bg-slate-900/60'
                                      }`}
                                    >
                                      <div className="space-y-2.5">
                                        <div className="flex items-center justify-between gap-2">
                                          <span className="text-xs font-bold text-white block truncate group-hover:text-emerald-300 transition-colors">
                                            {sub.name}
                                          </span>
                                          <span className="text-[9px] font-mono uppercase px-2 py-0.5 rounded-xl bg-slate-800 text-slate-300 shrink-0">
                                            {sub.badge}
                                          </span>
                                        </div>

                                        {/* Typography sample; on hover/tap it plays how the captions move in a real clip */}
                                        <div className="relative h-24 rounded-xl bg-slate-950 border border-slate-800 flex items-center justify-center overflow-hidden">
                                          <div className="p-2.5 [&_*]:[font-family:inherit]" style={{ fontFamily: SUBTITLE_FONTS[sub.id] }}>
                                            {sub.previewText}
                                          </div>
                                          <AnimatePresence>
                                            {previewSub === sub.id && (
                                              <motion.video
                                                key={captionPreviewUrl(sub.id)}
                                                src={captionPreviewUrl(sub.id)}
                                                autoPlay
                                                muted
                                                loop
                                                playsInline
                                                initial={{ opacity: 0 }}
                                                animate={{ opacity: 1 }}
                                                exit={{ opacity: 0 }}
                                                transition={{ duration: 0.2 }}
                                                className="absolute inset-0 w-full h-full object-cover"
                                                style={{ objectPosition: '50% 69%' }}
                                              />
                                            )}
                                          </AnimatePresence>
                                          {previewSub !== sub.id && (
                                            <span className="absolute bottom-1.5 right-2 flex items-center gap-1 text-[9px] font-semibold text-slate-500">
                                              <Play className="w-2.5 h-2.5" /> Preview
                                            </span>
                                          )}
                                        </div>

                                        <p className="text-[11px] text-slate-400 leading-snug line-clamp-2">
                                          {sub.desc}
                                        </p>
                                        <p className="text-[10px] font-mono text-slate-500 truncate">Font: {fontLabel(sub.id)}</p>
                                      </div>

                                      <div className="pt-3 flex items-center justify-between">
                                        <span
                                          className={`text-[10px] font-mono px-2.5 py-0.5 rounded-xl font-bold ${
                                            isSelected
                                              ? 'bg-emerald-600 text-white'
                                              : 'bg-slate-800 text-slate-400 group-hover:text-slate-200'
                                          }`}
                                        >
                                          {isSelected ? (inMix ? 'In mix' : 'Always used') : 'Add'}
                                        </span>
                                        {isSelected && <Check className="w-3.5 h-3.5 text-emerald-400" />}
                                      </div>
                                    </div>
                                  );
                                })}
                              </div>
                            </div>

                            {/* AI Toggles */}
                            <div className="space-y-4 pt-6 border-t border-slate-800">
                              <span className="text-xs font-bold text-slate-100 flex items-center gap-2">
                                <ScanFace className="w-4 h-4 text-blue-400" />
                                <span>AI Reframing &amp; Audio Clean</span>
                              </span>
                              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                <div
                                  onClick={() =>
                                    setSettings({
                                      ...settings,
                                      enableFaceTracking: !(settings.enableFaceTracking ?? true),
                                    })
                                  }
                                  className={`p-5 rounded-xl border transition cursor-pointer flex items-center justify-between gap-4 ${
                                    settings.enableFaceTracking ?? true
                                      ? 'bg-blue-500/10 border-blue-500/45'
                                      : 'bg-slate-950/50 border-slate-800 hover:border-slate-700'
                                  }`}
                                >
                                  <div className="flex items-center gap-3.5">
                                    <ScanFace className="w-5 h-5 text-cyan-400 shrink-0" />
                                    <div>
                                      <span className="text-xs font-bold text-white block">
                                        Active Face Tracking
                                      </span>
                                      <span className="text-[11px] text-slate-400 block mt-0.5">
                                        Pans 9:16 frame to keep face centered
                                      </span>
                                    </div>
                                  </div>
                                  <span
                                    className={`text-xs font-mono font-bold px-2.5 py-1 rounded-xl shrink-0 ${
                                      settings.enableFaceTracking ?? true
                                        ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                                        : 'bg-slate-800 text-slate-400'
                                    }`}
                                  >
                                    {settings.enableFaceTracking ?? true ? 'ON' : 'OFF'}
                                  </span>
                                </div>

                                <div
                                  onClick={() =>
                                    setSettings({
                                      ...settings,
                                      removeSilence: !(settings.removeSilence ?? true),
                                    })
                                  }
                                  className={`p-5 rounded-xl border transition cursor-pointer flex items-center justify-between gap-4 ${
                                    settings.removeSilence ?? true
                                      ? 'bg-blue-500/10 border-blue-500/45'
                                      : 'bg-slate-950/50 border-slate-800 hover:border-slate-700'
                                  }`}
                                >
                                  <div className="flex items-center gap-3.5">
                                    <Scissors className="w-5 h-5 text-cyan-400 shrink-0" />
                                    <div>
                                      <span className="text-xs font-bold text-white block">
                                        Remove Dead Air &amp; Fillers
                                      </span>
                                      <span className="text-[11px] text-slate-400 block mt-0.5">
                                        Trims pauses &gt;0.8s and um/uh words
                                      </span>
                                    </div>
                                  </div>
                                  <span
                                    className={`text-xs font-mono font-bold px-2.5 py-1 rounded-xl shrink-0 ${
                                      settings.removeSilence ?? true
                                        ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                                        : 'bg-slate-800 text-slate-400'
                                    }`}
                                  >
                                    {settings.removeSilence ?? true ? 'ON' : 'OFF'}
                                  </span>
                                </div>
                              </div>
                            </div>

                            {/* Collapsible Advanced Video & Audio Options */}
                            <div className="rounded-xl border border-slate-800 bg-slate-950/40 overflow-hidden">
                              <button
                                type="button"
                                onClick={() => setIsAdvancedOpen(!isAdvancedOpen)}
                                className="w-full p-5 flex items-center justify-between text-left hover:bg-slate-900/50 transition cursor-pointer"
                              >
                                <div className="flex items-center gap-3.5">
                                  <div className="w-9 h-9 rounded-xl bg-blue-500/15 text-blue-400 flex items-center justify-center border border-blue-500/25 shrink-0">
                                    <Sliders className="w-4 h-4" />
                                  </div>
                                  <div>
                                    <div className="flex flex-wrap items-center gap-2">
                                      <span className="text-xs font-bold text-white">Advanced Video &amp; Audio Options</span>
                                      <span className="text-[10px] font-mono px-2.5 py-0.5 rounded-xl bg-blue-500/15 text-blue-300 border border-blue-500/25">
                                        Hook Title · SFX · Music · Censoring · Progress Bar
                                      </span>
                                    </div>
                                    <p className="text-[11px] text-slate-400 mt-1">
                                      Fine-tune hook title, CTA banners, progress bars, audio ducking, SFX cuts, and censoring.
                                    </p>
                                  </div>
                                </div>
                                <div className="p-1.5 rounded-xl bg-slate-900 border border-slate-800 text-slate-400 shrink-0">
                                  {isAdvancedOpen ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                                </div>
                              </button>

                              {isAdvancedOpen && (
                                <div className="p-6 border-t border-slate-800 space-y-6 bg-slate-950/60">
                                  {/* Row 1: Viral Hook Title & CTA Banner */}
                                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                    <div className="p-4 rounded-xl bg-slate-900/60 border border-slate-800 space-y-2">
                                      <label className="text-xs font-bold text-slate-200 flex items-center gap-1.5">
                                        <Sparkles className="w-3.5 h-3.5 text-amber-400" />
                                        <span>Auto Hook Title at Clip Start (Editable)</span>
                                      </label>
                                      <input
                                        type="text"
                                        value={settings.hookTitle || ''}
                                        onChange={(e) => setSettings({ ...settings, hookTitle: e.target.value })}
                                        placeholder="e.g. WAIT UNTIL THE END... 🤯 (or leave empty for AI auto-title)"
                                        className="w-full bg-slate-950/80 border border-slate-800 focus:border-blue-500 rounded-xl px-3.5 py-2.5 text-xs text-white placeholder:text-slate-500"
                                      />
                                    </div>

                                    <div className="p-4 rounded-xl bg-slate-900/60 border border-slate-800 space-y-2">
                                      <label className="text-xs font-bold text-slate-200 flex items-center gap-1.5">
                                        <Layers className="w-3.5 h-3.5 text-cyan-400" />
                                        <span>Call-to-Action (CTA) Bottom Banner</span>
                                      </label>
                                      <input
                                        type="text"
                                        value={settings.ctaText || ''}
                                        onChange={(e) => setSettings({ ...settings, ctaText: e.target.value })}
                                        placeholder="e.g. FOLLOW FOR PART 2 🔔"
                                        className="w-full bg-slate-950/80 border border-slate-800 focus:border-blue-500 rounded-xl px-3.5 py-2.5 text-xs text-white placeholder:text-slate-500"
                                      />
                                    </div>
                                  </div>

                                  {/* Row 2: Balanced 2x2 Grid for Progress Bar & Facecam Settings */}
                                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-4 border-t border-slate-800">
                                    {/* Progress Bar Toggle */}
                                    <div className="p-4 rounded-xl bg-slate-900/60 border border-slate-800 flex flex-col justify-between space-y-3">
                                      <div className="flex items-center justify-between gap-2">
                                        <span className="text-xs font-bold text-white flex items-center gap-1.5">
                                          <Clock className="w-3.5 h-3.5 text-emerald-400" />
                                          <span>Animated Progress Bar</span>
                                        </span>
                                        <button
                                          type="button"
                                          onClick={() =>
                                            setSettings({
                                              ...settings,
                                              enableProgressBar: !(settings.enableProgressBar ?? false),
                                            })
                                          }
                                          className={`text-[10px] font-mono px-2.5 py-0.5 rounded-xl font-bold cursor-pointer transition ${
                                            settings.enableProgressBar
                                              ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                                              : 'bg-slate-800 text-slate-400'
                                          }`}
                                        >
                                          {settings.enableProgressBar ? 'ENABLED' : 'DISABLED'}
                                        </button>
                                      </div>
                                      <p className="text-[11px] text-slate-400 leading-relaxed">
                                        Renders a 14px animated progress bar at the bottom filling across clip duration.
                                      </p>
                                    </div>

                                    {/* PiP Corner Selector */}
                                    <div className="p-4 rounded-xl bg-slate-900/60 border border-slate-800 space-y-2.5">
                                      <span className="text-xs font-bold text-white flex items-center gap-1.5">
                                        <ScanFace className="w-3.5 h-3.5 text-cyan-400" />
                                        <span>PiP Facecam Position</span>
                                      </span>
                                      <select
                                        value={settings.pipCorner || 'bottom_right'}
                                        onChange={(e) =>
                                          setSettings({
                                            ...settings,
                                            pipCorner: e.target.value as ClipSettingsType['pipCorner'],
                                          })
                                        }
                                        className="w-full text-xs bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-slate-200 focus:outline-none focus:border-blue-500 cursor-pointer"
                                      >
                                        <option value="bottom_right">Bottom-Right Corner</option>
                                        <option value="bottom_left">Bottom-Left Corner</option>
                                        <option value="top_right">Top-Right Corner</option>
                                        <option value="top_left">Top-Left Corner</option>
                                      </select>
                                      <p className="text-[11px] text-slate-400">
                                        For Picture-in-Picture template facecam overlay.
                                      </p>
                                    </div>

                                    {/* Where the facecam is in the source stream */}
                                    <div className="p-4 rounded-xl bg-slate-900/60 border border-slate-800 space-y-2.5">
                                      <span className="text-xs font-bold text-white flex items-center gap-1.5">
                                        <ScanFace className="w-3.5 h-3.5 text-blue-400" />
                                        <span>Facecam Location (in your stream)</span>
                                      </span>
                                      <select
                                        value={settings.facecamPosition || 'auto'}
                                        onChange={(e) =>
                                          setSettings({
                                            ...settings,
                                            facecamPosition: e.target.value as ClipSettingsType['facecamPosition'],
                                          })
                                        }
                                        className="w-full text-xs bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-slate-200 focus:outline-none focus:border-blue-500 cursor-pointer"
                                      >
                                        <option value="auto">Auto-detect</option>
                                        <option value="top_left">Top-Left</option>
                                        <option value="top_right">Top-Right</option>
                                        <option value="bottom_left">Bottom-Left</option>
                                        <option value="bottom_right">Bottom-Right</option>
                                      </select>
                                      <p className="text-[11px] text-slate-400">
                                        Used by Facecam + Gameplay, Split Screen and PiP.
                                      </p>
                                    </div>

                                    {/* Facecam Ratio Slider */}
                                    <div className="p-4 rounded-xl bg-slate-900/60 border border-slate-800 space-y-3">
                                      <div className="flex justify-between items-center text-xs">
                                        <span className="font-bold text-white">Facecam Height Ratio</span>
                                        <span className="font-mono text-cyan-400 font-bold">
                                          {Math.round((settings.facecamRatio || 0.40) * 100)}%
                                        </span>
                                      </div>
                                      <SmoothSlider
                                        min={25}
                                        max={50}
                                        step={1}
                                        value={Math.round((settings.facecamRatio || 0.40) * 100)}
                                        onChange={(v) =>
                                          setSettings({
                                            ...settings,
                                            facecamRatio: v / 100,
                                          })
                                        }
                                        marks={[25, 35, 40, 50]}
                                        formatMark={(m) => `${m}%`}
                                        label="Facecam Height Ratio"
                                        compact
                                      />
                                      <p className="text-[11px] text-slate-400">
                                        Facecam share of the screen in Facecam + Gameplay.
                                      </p>
                                    </div>
                                  </div>

                                  {/* Row 3: Audio & Censoring Toggles (2-col audio + 3-col enhancements, no orphans) */}
                                  <div className="space-y-4 pt-4 border-t border-slate-800">
                                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                      {/* Background Music Toggle */}
                                      <div
                                        onClick={() => {
                                          if (settings.bgMusic) stopMusicPreview();
                                          setSettings({ ...settings, bgMusic: !(settings.bgMusic ?? false) });
                                        }}
                                        className={`p-4 rounded-xl border transition cursor-pointer flex items-center justify-between gap-3 ${
                                          settings.bgMusic
                                            ? 'bg-blue-500/10 border-blue-500/45'
                                            : 'bg-slate-900/60 border-slate-800 hover:border-slate-700'
                                        }`}
                                      >
                                        <div className="flex items-center gap-3">
                                          <Music className="w-4 h-4 text-blue-400 shrink-0" />
                                          <div>
                                            <span className="text-xs font-bold text-white block">Background Music</span>
                                            <span className="text-[11px] text-slate-400 block">Fits each clip, quieter under speech</span>
                                          </div>
                                        </div>
                                        <span
                                          className={`text-[10px] font-mono font-bold px-2.5 py-0.5 rounded-xl shrink-0 ${
                                            settings.bgMusic
                                              ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                                              : 'bg-slate-800 text-slate-400'
                                          }`}
                                        >
                                          {settings.bgMusic ? 'ON' : 'OFF'}
                                        </span>
                                      </div>

                                      {/* Cut SFX Toggle */}
                                      <div
                                        onClick={() => setSettings({ ...settings, sfxCuts: !(settings.sfxCuts ?? false) })}
                                        className={`p-4 rounded-xl border transition cursor-pointer flex items-center justify-between gap-3 ${
                                          settings.sfxCuts
                                            ? 'bg-blue-500/10 border-blue-500/45'
                                            : 'bg-slate-900/60 border-slate-800 hover:border-slate-700'
                                        }`}
                                      >
                                        <div className="flex items-center gap-3">
                                          <Volume2 className="w-4 h-4 text-cyan-400 shrink-0" />
                                          <div>
                                            <span className="text-xs font-bold text-white block">Sound Effects</span>
                                            <span className="text-[11px] text-slate-400 block">Whooshes, impacts, dings on key moments</span>
                                          </div>
                                        </div>
                                        <span
                                          className={`text-[10px] font-mono font-bold px-2.5 py-0.5 rounded-xl shrink-0 ${
                                            settings.sfxCuts
                                              ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                                              : 'bg-slate-800 text-slate-400'
                                          }`}
                                        >
                                          {settings.sfxCuts ? 'ON' : 'OFF'}
                                        </span>
                                      </div>
                                    </div>

                                    <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                                      {/* Profanity Censor Toggle */}
                                      <div
                                        onClick={() =>
                                          setSettings({ ...settings, profanityCensor: !(settings.profanityCensor ?? false) })
                                        }
                                        className={`p-4 rounded-xl border transition cursor-pointer flex items-center justify-between gap-3 ${
                                          settings.profanityCensor
                                            ? 'bg-blue-500/10 border-blue-500/45'
                                            : 'bg-slate-900/60 border-slate-800 hover:border-slate-700'
                                        }`}
                                      >
                                        <div className="flex items-center gap-2.5 min-w-0">
                                          <ShieldAlert className="w-4 h-4 text-rose-400 shrink-0" />
                                          <div className="min-w-0">
                                            <span className="text-xs font-bold text-white block truncate">Profanity Censor</span>
                                            <span className="text-[11px] text-slate-400 block truncate">Bleep &amp; asterisk swearing</span>
                                          </div>
                                        </div>
                                        <span
                                          className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded-xl shrink-0 ${
                                            settings.profanityCensor
                                              ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                                              : 'bg-slate-800 text-slate-400'
                                          }`}
                                        >
                                          {settings.profanityCensor ? 'ON' : 'OFF'}
                                        </span>
                                      </div>

                                      {/* AI webcam sharpening toggle */}
                                      <div
                                        onClick={() => setSettings({ ...settings, aiUpscale: !(settings.aiUpscale ?? true) })}
                                        title="When a streamer's webcam is small in the stream, the facecam layouts enlarge it a lot. This redraws it sharper with AI (Real-ESRGAN on your graphics card). Adds about 30-60 s per clip, only for small webcams."
                                        className={`p-4 rounded-xl border transition cursor-pointer flex items-center justify-between gap-3 ${
                                          settings.aiUpscale ?? true
                                            ? 'bg-blue-500/10 border-blue-500/45'
                                            : 'bg-slate-900/60 border-slate-800 hover:border-slate-700'
                                        }`}
                                      >
                                        <div className="flex items-center gap-2.5 min-w-0">
                                          <ScanFace className="w-4 h-4 text-cyan-400 shrink-0" />
                                          <div className="min-w-0">
                                            <span className="text-xs font-bold text-white block truncate">Sharpen webcams</span>
                                            <span className="text-[11px] text-slate-400 block truncate">AI upscaling for tiny cams</span>
                                          </div>
                                        </div>
                                        <span
                                          className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded-xl shrink-0 ${
                                            settings.aiUpscale ?? true
                                              ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                                              : 'bg-slate-800 text-slate-400'
                                          }`}
                                        >
                                          {settings.aiUpscale ?? true ? 'ON' : 'OFF'}
                                        </span>
                                      </div>

                                      {/* Hook teaser toggle */}
                                      <div
                                        onClick={() => setSettings({ ...settings, hookTeaser: !(settings.hookTeaser ?? true) })}
                                        title="Puts a 1.2-second flash of the clip's biggest moment at the very start, so the hook lands in the first second. Then the clip plays from its lead-up."
                                        className={`p-4 rounded-xl border transition cursor-pointer flex items-center justify-between gap-3 ${
                                          settings.hookTeaser ?? true
                                            ? 'bg-blue-500/10 border-blue-500/45'
                                            : 'bg-slate-900/60 border-slate-800 hover:border-slate-700'
                                        }`}
                                      >
                                        <div className="flex items-center gap-2.5 min-w-0">
                                          <Zap className="w-4 h-4 text-amber-400 shrink-0" />
                                          <div className="min-w-0">
                                            <span className="text-xs font-bold text-white block truncate">Best-moment teaser</span>
                                            <span className="text-[11px] text-slate-400 block truncate">1s hook flash at start</span>
                                          </div>
                                        </div>
                                        <span
                                          className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded-xl shrink-0 ${
                                            settings.hookTeaser ?? true
                                              ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                                              : 'bg-slate-800 text-slate-400'
                                          }`}
                                        >
                                          {settings.hookTeaser ?? true ? 'ON' : 'OFF'}
                                        </span>
                                      </div>
                                    </div>
                                  </div>

                                  {/* Music style + sound effect amount (shown when those are on) */}
                                  <AnimatePresence initial={false}>
                                    {(settings.bgMusic || settings.sfxCuts) && (
                                      <motion.div
                                        key="sound-options"
                                        initial={{ opacity: 0, height: 0 }}
                                        animate={{ opacity: 1, height: 'auto' }}
                                        exit={{ opacity: 0, height: 0 }}
                                        transition={{ duration: 0.22 }}
                                        className="overflow-hidden"
                                      >
                                        <div className="space-y-4 pt-1">
                                          {settings.bgMusic && (
                                            <div className="space-y-2">
                                              <span className="text-xs font-bold text-slate-300 flex items-center gap-1.5">
                                                <Music className="w-3.5 h-3.5 text-violet-400" />
                                                Music style
                                                <span className="font-normal text-slate-500">· click a style to hear it</span>
                                              </span>
                                              <div className="grid grid-cols-3 sm:grid-cols-5 lg:grid-cols-7 gap-2">
                                                {MUSIC_STYLES.map((m) => {
                                                  const on = (settings.musicMood ?? 'auto') === m.id;
                                                  return (
                                                    <button
                                                      key={m.id}
                                                      type="button"
                                                      onClick={() => {
                                                        setSettings({ ...settings, musicMood: m.id });
                                                        playMusicPreview(m.id);
                                                      }}
                                                      title={m.id === 'auto' ? 'Picks a style that fits each clip' : playingMood === m.id ? 'Click to stop' : 'Click to hear it'}
                                                      className={`group relative px-2 py-2 rounded-xl border text-center transition-colors cursor-pointer ${
                                                        on ? 'border-violet-500 text-white' : 'border-slate-800 bg-slate-950/50 text-slate-400 hover:text-white'
                                                      }`}
                                                    >
                                                      {on && (
                                                        <motion.span
                                                          layoutId="music-style"
                                                          className="absolute inset-0 rounded-xl bg-blue-600"
                                                          transition={{ type: 'spring', stiffness: 500, damping: 36 }}
                                                        />
                                                      )}
                                                      {m.id !== 'auto' && (
                                                        <span className="absolute top-1 right-1.5 flex items-end gap-[2px] h-3">
                                                          {playingMood === m.id ? (
                                                            [0, 1, 2].map((i) => (
                                                              <motion.span
                                                                key={i}
                                                                className="w-[2px] rounded-full bg-current"
                                                                animate={{ height: ['30%', '100%', '45%', '85%', '30%'] }}
                                                                transition={{ duration: 0.9, repeat: Infinity, delay: i * 0.15 }}
                                                              />
                                                            ))
                                                          ) : (
                                                            <Play className="w-2.5 h-2.5 opacity-50 group-hover:opacity-100 transition-opacity" />
                                                          )}
                                                        </span>
                                                      )}
                                                      <span className="relative block text-[11px] font-bold">{m.label}</span>
                                                      <span className={`relative block text-[10px] ${on ? 'text-white/80' : 'text-slate-500'}`}>{m.hint}</span>
                                                    </button>
                                                  );
                                                })}
                                              </div>
                                            </div>
                                          )}
                                          {settings.sfxCuts && (
                                            <div className="space-y-2">
                                              <span className="text-xs font-bold text-slate-300 flex items-center gap-1.5">
                                                <Volume2 className="w-3.5 h-3.5 text-cyan-400" />
                                                How many sound effects
                                              </span>
                                              <div className="grid grid-cols-3 gap-2 max-w-md">
                                                {(
                                                  [
                                                    { id: 'light', label: 'A few' },
                                                    { id: 'normal', label: 'Balanced' },
                                                    { id: 'lots', label: 'Lots' },
                                                  ] as const
                                                ).map((l) => {
                                                  const on = (settings.sfxLevel ?? 'normal') === l.id;
                                                  return (
                                                    <button
                                                      key={l.id}
                                                      type="button"
                                                      onClick={() => setSettings({ ...settings, sfxLevel: l.id })}
                                                      className={`relative py-2 rounded-xl border text-xs font-bold transition-colors cursor-pointer ${
                                                        on ? 'border-violet-500 text-white' : 'border-slate-800 bg-slate-950/50 text-slate-400 hover:text-white'
                                                      }`}
                                                    >
                                                      {on && (
                                                        <motion.span
                                                          layoutId="sfx-level"
                                                          className="absolute inset-0 rounded-xl bg-blue-600"
                                                          transition={{ type: 'spring', stiffness: 500, damping: 36 }}
                                                        />
                                                      )}
                                                      <span className="relative">{l.label}</span>
                                                    </button>
                                                  );
                                                })}
                                              </div>
                                            </div>
                                          )}
                                          <p className="text-[11px] text-slate-400">
                                            Auto reads each clip (hype words, funny reactions, questions, calm talk, gameplay) and picks the music
                                            and effects that fit it. Got your own tracks? Drop them in{' '}
                                            <span className="font-mono text-slate-300">backend/storage/assets/music/&lt;style&gt;</span> and they join the mix.
                                          </p>
                                        </div>
                                      </motion.div>
                                    )}
                                  </AnimatePresence>

                                  {/* Row 4: Watermark & Custom Font */}
                                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-3 border-t border-slate-800/60">
                                    <div className="space-y-1.5">
                                      <label className="text-xs font-bold text-slate-300 flex items-center gap-1.5">
                                        <ImageIcon className="w-3.5 h-3.5 text-cyan-400" />
                                        <span>Watermark / Channel Logo Overlay</span>
                                      </label>
                                      <div className="flex items-center gap-2">
                                        {(() => {
                                          const preview = settings.watermarkUrl ? logoPreviewUrl(settings.watermarkUrl) : null;
                                          return preview && !logoPreviewFailed ? (
                                            // eslint-disable-next-line @next/next/no-img-element
                                            <img
                                              src={preview}
                                              alt="Logo preview"
                                              onError={() => setLogoPreviewFailed(true)}
                                              className="w-9 h-9 shrink-0 object-contain rounded-xl border border-slate-800 bg-slate-900/90 p-1"
                                            />
                                          ) : null;
                                        })()}
                                        <input
                                          type="text"
                                          value={settings.watermarkUrl || ''}
                                          onChange={(e) => {
                                            setLogoPreviewFailed(false);
                                            setSettings({ ...settings, watermarkUrl: e.target.value });
                                          }}
                                          placeholder="Upload a logo, or paste a path / URL"
                                          title="PNG with a transparent background looks best. You can also type a path like C:\Assets\logo.png or an image URL."
                                          className="min-w-0 flex-1 bg-slate-900/90 border border-slate-800 focus:border-violet-500 rounded-xl px-3.5 py-2 text-xs text-white placeholder:text-slate-500"
                                        />
                                        <input
                                          ref={logoInputRef}
                                          type="file"
                                          accept="image/png,image/jpeg,image/webp,image/bmp,.png,.jpg,.jpeg,.webp,.bmp"
                                          onChange={handleLogoPick}
                                          className="hidden"
                                        />
                                        <button
                                          type="button"
                                          onClick={() => logoInputRef.current?.click()}
                                          disabled={logoUploading}
                                          className="shrink-0 flex items-center gap-1.5 rounded-xl border border-slate-800 bg-slate-900/90 hover:border-violet-500 px-3 py-2 text-xs font-bold text-slate-200 disabled:opacity-60"
                                        >
                                          {logoUploading ? (
                                            <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                                          ) : (
                                            <Upload className="w-3.5 h-3.5" />
                                          )}
                                          <span>{logoUploading ? 'Uploading' : 'Upload'}</span>
                                        </button>
                                        {settings.watermarkUrl ? (
                                          <button
                                            type="button"
                                            onClick={() => setSettings({ ...settings, watermarkUrl: '' })}
                                            title="Remove logo"
                                            className="shrink-0 rounded-xl border border-slate-800 bg-slate-900/90 hover:border-rose-500 p-2 text-slate-400 hover:text-rose-400"
                                          >
                                            <X className="w-3.5 h-3.5" />
                                          </button>
                                        ) : null}
                                      </div>
                                      {logoError ? (
                                        <p className="text-[11px] text-rose-400">{logoError}</p>
                                      ) : null}
                                    </div>

                                    <div className="space-y-1.5">
                                      <label className="text-xs font-bold text-slate-300 flex items-center gap-1.5">
                                        <Type className="w-3.5 h-3.5 text-violet-400" />
                                        <span>Custom Font Family (TTF / OTF)</span>
                                      </label>
                                      <input
                                        type="text"
                                        value={settings.customFontName || ''}
                                        onChange={(e) => setSettings({ ...settings, customFontName: e.target.value })}
                                        placeholder="Font name or path (e.g. Montserrat, Impact, TheBoldFont)"
                                        className="w-full bg-slate-900/90 border border-slate-800 focus:border-violet-500 rounded-xl px-3.5 py-2 text-xs text-white placeholder:text-slate-500"
                                      />
                                    </div>
                                  </div>

                                  {/* Row 5: Max Download Quality & Browser Cookies */}
                                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-3 border-t border-slate-800/60">
                                    <div className="space-y-1.5">
                                      <div className="flex items-center justify-between">
                                        <label className="text-xs font-bold text-slate-300 flex items-center gap-1.5">
                                          <Film className="w-3.5 h-3.5 text-violet-400" />
                                          <span>Max Download Quality</span>
                                        </label>
                                        <span className="text-[10px] font-mono font-bold text-cyan-400">
                                          {settings.maxQuality || '1080p'}
                                        </span>
                                      </div>
                                      <div className="grid grid-cols-3 gap-2">
                                        {(['720p', '1080p', 'Best'] as const).map((q) => {
                                          const isSel = (settings.maxQuality || '1080p') === q;
                                          return (
                                            <button
                                              key={q}
                                              type="button"
                                              onClick={() => setSettings({ ...settings, maxQuality: q })}
                                              className={`py-2 rounded-xl text-xs font-bold border transition cursor-pointer ${
                                                isSel
                                                  ? 'bg-blue-600 text-white border-violet-500 shadow-md'
                                                  : 'bg-slate-900/90 border-slate-800 text-slate-400 hover:text-white hover:bg-slate-800'
                                              }`}
                                            >
                                              {q}
                                            </button>
                                          );
                                        })}
                                      </div>
                                      <p className="text-[10px] text-slate-500">
                                        Caps yt-dlp stream resolution (720p / 1080p / unconstrained Best).
                                      </p>
                                    </div>

                                    <div className="space-y-1.5">
                                      <label className="text-xs font-bold text-slate-300 flex items-center gap-1.5">
                                        <Globe className="w-3.5 h-3.5 text-cyan-400" />
                                        <span>Browser Cookies Integration</span>
                                      </label>
                                      <select
                                        value={settings.cookiesFromBrowser || 'none'}
                                        onChange={(e) => setSettings({ ...settings, cookiesFromBrowser: e.target.value })}
                                        className="w-full text-xs bg-slate-900/90 border border-slate-800 rounded-xl px-3.5 py-2.5 text-slate-200 focus:outline-none focus:ring-1 focus:ring-violet-500 cursor-pointer"
                                      >
                                        <option value="none">None (Disabled)</option>
                                        <option value="firefox">Mozilla Firefox</option>
                                        <option value="edge">Microsoft Edge</option>
                                        <option value="chrome">Google Chrome</option>
                                        <option value="brave">Brave</option>
                                      </select>
                                      <p className="text-[10px] text-amber-400/90">
                                        Chrome cookies often fail on Windows. Firefox works best.
                                      </p>
                                    </div>
                                  </div>

                                  {/* Row 6: Cookies.txt File Path (Optional) */}
                                  <div className="pt-3 border-t border-slate-800/60">
                                    <div className="space-y-1.5">
                                      <label className="text-xs font-bold text-slate-300 flex items-center gap-1.5">
                                        <FileText className="w-3.5 h-3.5 text-violet-400" />
                                        <span>Cookies File Path (cookies.txt)</span>
                                      </label>
                                      <input
                                        type="text"
                                        value={settings.cookiesFile || ''}
                                        onChange={(e) => setSettings({ ...settings, cookiesFile: e.target.value })}
                                        placeholder="Optional absolute path to cookies.txt (e.g. C:\Users\user\cookies.txt)"
                                        className="w-full bg-slate-900/90 border border-slate-800 focus:border-violet-500 rounded-xl px-3.5 py-2 text-xs text-white placeholder:text-slate-500"
                                      />
                                      <p className="text-[10px] text-slate-500">
                                        Passes a Netscape-format cookies.txt file to yt-dlp. Takes priority over browser cookies.
                                      </p>
                                    </div>
                                  </div>
                                </div>
                              )}
                            </div>
                          </motion.section>

                          {/* Launch Card */}
                          <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                            <div className="space-y-1.5 min-w-0">
                              <div className="flex flex-wrap items-center gap-2.5">
                                <span className="text-sm font-bold text-white truncate max-w-xs md:max-w-md">
                                  {selectedVideo
                                    ? selectedVideo.fileName
                                    : videoUrl.trim()
                                    ? videoUrl.trim()
                                    : 'Paste link or upload video'}
                                </span>
                                <span className="text-xs text-cyan-400 font-mono bg-cyan-500/10 px-2.5 py-0.5 rounded-xl border border-cyan-500/25 font-bold shrink-0">
                                  {settings.clipCount} {settings.clipCount === 1 ? 'Clip' : 'Clips'} ·{' '}
                                  {settings.useRange ? `${settings.minDuration ?? 15}-${settings.maxDuration ?? 60}s` : settings.duration === 'auto' ? `${AUTO_LENGTH[0]}-${AUTO_LENGTH[1]}s` : `${settings.duration}s`}
                                </span>
                              </div>
                              <p className="text-xs text-slate-400">
                                {videoUrl.trim()
                                  ? 'Downloads only what it needs, then creates the clips on your PC.'
                                  : 'Ready to create clips locally on your PC.'}
                              </p>
                            </div>

                            <motion.button
                              whileHover={isJobInFlight ? {} : { y: -2, scale: 1.01 }}
                              whileTap={isJobInFlight ? {} : { scale: 0.98 }}
                              type="button"
                              onClick={handleProcess}
                              disabled={isJobInFlight || (!selectedVideo && !videoUrl.trim())}
                              className="relative overflow-hidden w-full sm:w-auto flex items-center justify-center gap-2 px-8 py-3.5 bg-orange-500 hover:bg-orange-400 text-white rounded-xl text-sm font-bold shadow-md transition-all cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed shrink-0"
                            >
                              {!isJobInFlight && (selectedVideo || videoUrl.trim()) && (
                                <span className="pointer-events-none absolute inset-0 -translate-x-full animate-shimmer hidden" />
                              )}
                              <Zap className="relative w-4 h-4 fill-white" />
                              <span className="relative">{isJobInFlight ? 'Working on it...' : 'Create clips'}</span>
                            </motion.button>
                          </div>
                        </motion.div>
                  </motion.div>
                )}
              </motion.div>
            )}

            {/* VIEW: LIVE STREAMS */}
            {activeNav === 'live' && (
              <motion.div
                key="live"
                variants={pageTransitionVariants}
                initial="hidden"
                animate="show"
                exit="exit"
                className="space-y-6"
              >
                <LiveStreams
                  sessions={liveSessions}
                  selectedId={selectedLiveId}
                  onSelect={setSelectedLiveId}
                  onStop={(id) => void handleStopLive(id)}
                  libraryClips={libraryClips}
                  onDeleteClip={handleDeleteClip}
                  onEditClip={openClipEditor}
                  onNewStream={() => setActiveNav('dashboard')}
                  apiBase={BACKEND_URL}
                  onLibraryChanged={() => void refreshLibrary()}
                  notify={addToast}
                  footer={
                    <CompletedSessions
                      apiBase={BACKEND_URL}
                      libraryClips={libraryClips}
                      refreshKey={liveSessions.filter((s) => !isRunning(s)).length}
                      onDeleteClip={handleDeleteClip}
                      onEditClip={openClipEditor}
                      onLibraryChanged={() => void refreshLibrary()}
                      notify={addToast}
                    />
                  }
                />
              </motion.div>
            )}

            {/* VIEW: VIDEOS (normal videos being clipped, several at once) */}
            {activeNav === 'videos' && (
              <motion.div
                key="videos"
                variants={pageTransitionVariants}
                initial="hidden"
                animate="show"
                exit="exit"
                className="space-y-6"
              >
                <VideoJobs
                  videos={videoJobs}
                  selectedId={selectedVideoId}
                  onSelect={setSelectedVideoId}
                  libraryClips={libraryClips}
                  onDeleteClip={handleDeleteClip}
                  onEditClip={openClipEditor}
                  onNewVideo={() => setActiveNav('dashboard')}
                  onCancel={(id) => void handleCancelVideo(id)}
                  onClearFinished={() => {
                    videoJobs.filter((v) => !isVideoRunning(v)).forEach((v) => hiddenVideosRef.current.add(v.jobId));
                    setVideoJobs((prev) => prev.filter(isVideoRunning));
                  }}
                />
              </motion.div>
            )}

            {/* VIEW: POSTING (accounts + scheduled post queue) */}
            {activeNav === 'posting' && (
              <motion.div
                key="posting"
                variants={pageTransitionVariants}
                initial="hidden"
                animate="show"
                exit="exit"
                className="space-y-8"
              >
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-1.5">
                  <h2 className="text-2xl font-extrabold text-white">Posting</h2>
                  <p className="text-xs md:text-sm text-slate-400">
                    Connect YouTube and Instagram, pick posting times, and clips in the queue go out one per time slot.
                  </p>
                </div>
                <AutoPost apiBase={BACKEND_URL} notify={addToast} />
              </motion.div>
            )}

            {/* VIEW: CAMPAIGNS (paid clipping campaigns and their rules) */}
            {activeNav === 'campaigns' && (
              <motion.div
                key="campaigns"
                variants={pageTransitionVariants}
                initial="hidden"
                animate="show"
                exit="exit"
                className="space-y-8"
              >
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-1.5">
                  <h2 className="text-2xl font-extrabold text-white">Campaigns</h2>
                  <p className="text-xs md:text-sm text-slate-400">
                    Brands and streamers pay per 1,000 views for clips of their content. Pick a campaign and your clips follow its rules: length, hashtags, tags and where to post.
                  </p>
                </div>
                <Campaigns
                  apiBase={BACKEND_URL}
                  notify={addToast}
                  activeId={activeCampaign?.id}
                  onUse={(c, sourceUrl, momentsLines) => {
                    setActiveCampaign(c);
                    if (sourceUrl) {
                      setSelectedVideo(null);
                      setVideoInputMode('link');
                      setVideoUrl(sourceUrl);
                    }
                    if (momentsLines) setMoments((v) => ({ ...v, text: momentsLines }));
                    setActiveNav('dashboard');
                    addToast(
                      'success',
                      `Clipping for "${c.title}"`,
                      momentsLines
                        ? 'The stream is in the link box and its moments are in Clip-worthy moments. Press Create clips.'
                        : sourceUrl
                          ? 'Its video is in the link box. Press Create clips.'
                          : 'Paste the video to clip and press Create clips.',
                    );
                  }}
                />
              </motion.div>
            )}

            {/* VIEW: INSIGHTS (YouTube + Instagram numbers for posted clips) */}
            {activeNav === 'insights' && (
              <motion.div
                key="insights"
                variants={pageTransitionVariants}
                initial="hidden"
                animate="show"
                exit="exit"
                className="space-y-8"
              >
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-1.5">
                  <h2 className="text-2xl font-extrabold text-white">Insights</h2>
                  <p className="text-xs md:text-sm text-slate-400">
                    How your Shorts and Reels are doing: followers, views, likes and more for every posted video.
                  </p>
                </div>
                <Insights apiBase={BACKEND_URL} notify={addToast} onOpenPosting={() => setActiveNav('posting')} />
              </motion.div>
            )}

            {/* VIEW: THUMBNAIL MAKER */}
            {activeNav === 'thumbnails' && (
              <motion.div
                key="thumbnails"
                variants={pageTransitionVariants}
                initial="hidden"
                animate="show"
                exit="exit"
                className="space-y-8"
              >
                <ThumbnailStudio
                  aiProvider={aiProvider}
                  apiKey={apiKey}
                  onOpenSettings={() => setIsSettingsModalOpen(true)}
                  notify={addToast}
                />
              </motion.div>
            )}

            {/* VIEW 2: MY CLIPS */}
            {activeNav === 'my-clips' && (
              <motion.div
                key="my-clips"
                variants={pageTransitionVariants}
                initial="hidden"
                animate="show"
                exit="exit"
                className="space-y-8"
              >
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 flex flex-col xl:flex-row xl:items-center justify-between gap-4">
                  <div className="space-y-1.5 min-w-0">
                    <h2 className="text-2xl font-extrabold text-white">My Clips Library</h2>
                    <p className="text-xs md:text-sm text-slate-400">
                      Every clip you have made is saved here and stays until you delete it, even if a job is stopped or the app is closed.
                    </p>
                    {libraryFolder && (
                      <p className="text-[11px] font-mono text-slate-400">
                        {libraryClips.length} clip{libraryClips.length === 1 ? '' : 's'} in {libraryFolder}
                      </p>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-2.5 shrink-0">
                  <button
                    onClick={() =>
                      openClipsFolder().catch((e) => addToast('error', 'Could not open folder', e instanceof Error ? e.message : String(e)))
                    }
                    className="px-4 py-2.5 rounded-xl border border-slate-800 bg-slate-950/70 hover:bg-slate-800 text-slate-100 text-xs font-semibold transition cursor-pointer flex items-center gap-2 whitespace-nowrap"
                  >
                    <FolderOpen className="w-4 h-4" />
                    <span>Open Clips folder</span>
                  </button>
                  {libraryClips.length > 0 && (
                    <a
                      href={`${BACKEND_URL}/api/library/export.csv`}
                      download="clip_post_log.csv"
                      title="A spreadsheet of every clip (id, date, length, opening line, streamer credit) with blank view, like and share columns to fill in after you post"
                      className="px-4 py-2.5 rounded-xl border border-slate-800 bg-slate-950/70 hover:bg-slate-800 text-slate-100 text-xs font-semibold transition cursor-pointer flex items-center gap-2 whitespace-nowrap"
                    >
                      <FileText className="w-4 h-4" />
                      <span>Download post log</span>
                    </a>
                  )}
                  {libraryClips.length > 0 && (
                    <button
                      onClick={() => setDeleteAllStep(1)}
                      className="px-4 py-2.5 rounded-xl border border-rose-500/40 bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 text-xs font-semibold transition cursor-pointer flex items-center gap-2 whitespace-nowrap"
                    >
                      <Trash2 className="w-4 h-4" />
                      <span>Delete all clips</span>
                    </button>
                  )}
                  {libraryClips.length > 0 && (
                    <button
                      onClick={() => setActiveNav('dashboard')}
                      className="px-4 py-2.5 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold transition shadow-sm cursor-pointer flex items-center gap-2 whitespace-nowrap"
                    >
                      <PlusCircle className="w-4 h-4" />
                      <span>New Clips</span>
                    </button>
                  )}
                  </div>
                </div>

                <OutputGallery
                  clips={libraryClips}
                  onReset={() => setActiveNav('dashboard')}
                  onDeleteClip={handleDeleteClip}
                  onEditClip={openClipEditor}
                />

                {/* Delete all clips: asks twice before anything is deleted */}
                {deleteAllStep > 0 && (
                  <div
                    className="fixed inset-0 z-[90] bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
                    onClick={() => !deletingAll && setDeleteAllStep(0)}
                  >
                    <div
                      role="alertdialog"
                      aria-modal="true"
                      className="w-full max-w-md bg-slate-900 border border-rose-500/40 rounded-xl shadow-2xl p-6 space-y-4"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <h3 className="text-base font-bold text-white flex items-center gap-2">
                        <Trash2 className="w-5 h-5 text-rose-400" />
                        {deleteAllStep === 1 ? `Delete all ${libraryClips.length} clips?` : 'Are you sure? This cannot be undone.'}
                      </h3>
                      {deleteAllStep === 1 ? (
                        <p className="text-xs text-slate-300">
                          Every clip in My Clips will be removed from your Clips folder, together with its edit footage. Full stream
                          recordings stay (delete those under Live Streams), and clips of a live session that is still recording are kept.
                        </p>
                      ) : (
                        <p className="text-xs text-rose-200 bg-rose-500/10 border border-rose-500/30 rounded-xl p-4">
                          {libraryClips.length} video files will be deleted for good. They do not go to the Recycle Bin, and clips waiting in
                          the post queue will not be posted.
                        </p>
                      )}
                      <div className="flex justify-end gap-2">
                        <button
                          type="button"
                          autoFocus
                          disabled={deletingAll}
                          onClick={() => setDeleteAllStep(0)}
                          className="px-4 py-2.5 rounded-xl text-xs font-semibold text-slate-200 hover:bg-slate-800 transition cursor-pointer disabled:opacity-40"
                        >
                          {deleteAllStep === 1 ? 'Cancel' : 'No, keep my clips'}
                        </button>
                        <button
                          type="button"
                          disabled={deletingAll}
                          onClick={() => (deleteAllStep === 1 ? setDeleteAllStep(2) : void handleDeleteAllClips())}
                          className="px-4 py-2.5 rounded-xl bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold transition cursor-pointer disabled:opacity-60 flex items-center gap-2"
                        >
                          {deletingAll && <RefreshCw className="w-4 h-4 animate-spin" />}
                          {deleteAllStep === 1 ? 'Delete all' : deletingAll ? 'Deleting...' : 'Yes, delete everything'}
                        </button>
                      </div>
                    </div>
                  </div>
                )}
              </motion.div>
            )}

            {/* VIEW 3: TEMPLATES */}
            {activeNav === 'templates' && (
              <motion.div
                key="templates"
                variants={pageTransitionVariants}
                initial="hidden"
                animate="show"
                exit="exit"
                className="space-y-8"
              >
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="space-y-1.5">
                    <h2 className="text-2xl font-extrabold text-white">Visual Templates</h2>
                    <p className="text-xs md:text-sm text-slate-400">
                      High retention 9:16 layout modes tailored for live streaming, gaming, and podcasts.
                    </p>
                  </div>

                  {/* Category Filter Chips */}
                  <div className="flex flex-wrap items-center gap-1.5 p-1 bg-slate-950/80 rounded-xl border border-slate-800 self-start sm:self-auto">
                    {TEMPLATE_CATEGORIES.map((cat) => {
                      const isCatActive = templateCategory === cat.id;
                      return (
                        <button
                          key={cat.id}
                          type="button"
                          onClick={() => setTemplateCategory(cat.id)}
                          className={`px-3 py-1.5 rounded-xl text-xs font-bold transition cursor-pointer ${
                            isCatActive
                              ? 'bg-blue-600 text-white shadow-sm'
                              : 'text-slate-400 hover:text-white hover:bg-slate-800'
                          }`}
                        >
                          {cat.label}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
                  {TEMPLATE_REGISTRY.filter((t) =>
                    templateCategory === 'all' ? true : t.category === templateCategory
                  ).map((t) => {
                    const isSelected = settings.templates.includes(t.id);
                    return (
                      <div
                        key={t.id}
                        className={`lift bg-slate-900 border rounded-xl overflow-hidden flex flex-col justify-between transition-all duration-200 group ${
                          isSelected
                            ? 'border-blue-500 ring-2 ring-blue-500/30'
                            : 'border-slate-800 hover:border-slate-700'
                        }`}
                      >
                        <div className="p-5 pb-0">
                          <div className="w-full h-44 rounded-xl overflow-hidden border border-slate-800 relative bg-slate-950">
                            {t.preview}
                          </div>
                        </div>
                        <div className="p-5 flex-1 flex flex-col gap-4">
                          <div className="flex-1">
                            <div className="flex items-center justify-between gap-2">
                              <h3 className="text-sm font-bold text-white group-hover:text-blue-400 transition-colors">
                                {t.name}
                              </h3>
                              <span className="text-[10px] font-mono px-2.5 py-0.5 rounded-xl bg-slate-800 text-slate-300 shrink-0">
                                {t.tag}
                              </span>
                            </div>
                            <p className="text-xs text-slate-400 mt-2 leading-relaxed">
                              {t.desc}
                            </p>
                          </div>
                          <button
                            onClick={() => {
                              toggleTemplate(t.id);
                              setActiveNav('dashboard');
                              addToast('info', 'Template Selected', `Active template set to ${t.name}.`);
                            }}
                            className={`w-full py-2.5 rounded-xl text-xs font-bold transition cursor-pointer flex items-center justify-center gap-2 ${
                              isSelected
                                ? 'bg-blue-600 text-white shadow-sm'
                                : 'bg-slate-800 hover:bg-blue-600 text-white'
                            }`}
                          >
                            {isSelected ? (
                              <>
                                <Check className="w-4 h-4 text-cyan-300" />
                                <span>Currently Active</span>
                              </>
                            ) : (
                              <span>Use This Template</span>
                            )}
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </motion.div>
            )}

            {/* VIEW 4: SETTINGS */}
            {activeNav === 'settings' && (
              <motion.div
                key="settings"
                variants={pageTransitionVariants}
                initial="hidden"
                animate="show"
                exit="exit"
                className="space-y-8"
              >
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-1.5">
                  <h2 className="text-2xl font-extrabold text-white">Studio Settings</h2>
                  <p className="text-xs md:text-sm text-slate-400">
                    Local system hardware parameters, privacy status, AI provider keys, and SaaS token quota.
                  </p>
                </div>

                {/* AI Provider Configuration Card */}
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 md:p-8 space-y-5">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                    <h3 className="text-xs font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2">
                      <Sparkles className="w-4 h-4 text-blue-400" />
                      <span>AI Highlight Detection Engine</span>
                    </h3>
                    <button
                      onClick={() => setIsSettingsModalOpen(true)}
                      className="px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold transition flex items-center gap-2 cursor-pointer shadow-sm self-start sm:self-auto"
                    >
                      <Settings2 className="w-3.5 h-3.5" />
                      <span>Configure Provider &amp; API Key</span>
                    </button>
                  </div>

                  <div className="p-5 bg-slate-950/60 rounded-xl border border-slate-800 flex flex-col md:flex-row md:items-center justify-between gap-4">
                    <div>
                      <span className="text-slate-400 text-xs">Active Routing Provider</span>
                      <p className="text-white font-bold text-base mt-1">
                        {aiProvider === 'gemini'
                          ? 'Google Gemini (1.5 / 2.0 Flash)'
                          : aiProvider === 'openai'
                          ? 'OpenAI (GPT-4o mini)'
                          : aiProvider === 'anthropic'
                          ? 'Anthropic (Claude 3.5 Haiku)'
                          : aiProvider === 'groq'
                          ? 'Groq Cloud (Llama 3.3 70B)'
                          : 'Zero-Cost Local Heuristics (Whisper + RMS Spikes)'}
                      </p>
                      <p className="text-xs text-slate-400 mt-1 max-w-xl leading-relaxed">
                        {aiProvider === 'local'
                          ? 'Zero cloud API costs. Highlight extraction runs locally via audio energy peaks and speech density.'
                          : `External API key active (${apiKey ? '••••••••' + apiKey.slice(-4) : 'No key entered'}). Falls back to local heuristics if unreachable.`}
                      </p>
                    </div>
                    <span
                      className={`px-3 py-1.5 rounded-xl text-xs font-bold border self-start md:self-auto shrink-0 ${
                        aiProvider === 'local'
                          ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                          : 'bg-blue-500/10 text-blue-300 border-blue-500/30'
                      }`}
                    >
                      {aiProvider === 'local' ? 'Offline Mode' : 'Cloud API Connected'}
                    </span>
                  </div>
                </div>

                {/* Hardware Engine Card */}
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 md:p-8 space-y-5">
                  <h3 className="text-xs font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2">
                    <Cpu className="w-4 h-4 text-cyan-400" />
                    <span>Hardware Engine</span>
                  </h3>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                    <div className="p-4 bg-slate-950/60 rounded-xl border border-slate-800 space-y-1.5">
                      <span className="text-slate-400">Speech-To-Text AI Model</span>
                      <p className="text-white font-bold">faster-whisper (small / int8)</p>
                    </div>
                    <div className="p-4 bg-slate-950/60 rounded-xl border border-slate-800 space-y-1.5">
                      <span className="text-slate-400">Compute Device</span>
                      <p className="text-white font-bold">
                        {sysStatus?.hardwareAccel && sysStatus.hardwareAccel !== 'CPU'
                          ? `NVIDIA GPU Acceleration (${sysStatus.hardwareAccel})`
                          : 'CPU (int8 quantized fallback)'}
                      </p>
                    </div>
                    <div className="p-4 bg-slate-950/60 rounded-xl border border-slate-800 space-y-1.5">
                      <span className="text-slate-400">Video Encoder</span>
                      <p className="text-white font-bold">FFmpeg H.264 (nvenc / libx264)</p>
                    </div>
                    <div className="p-4 bg-slate-950/60 rounded-xl border border-slate-800 space-y-1.5">
                      <span className="text-slate-400">Privacy Status</span>
                      <p className="text-emerald-400 font-bold">100% Offline (Local execution)</p>
                    </div>
                  </div>
                </div>

                {/* Video Ingestion & Quality Engine Card */}
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 md:p-8 space-y-5">
                  <h3 className="text-xs font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2">
                    <Film className="w-4 h-4 text-blue-400" />
                    <span>Download Quality &amp; Browser Auth</span>
                  </h3>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="p-5 bg-slate-950/60 rounded-xl border border-slate-800 flex flex-col justify-between space-y-3">
                      <div className="space-y-3">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-bold text-white">Max Download Quality</span>
                          <span className="text-xs font-mono font-bold text-cyan-400">{settings.maxQuality || '1080p'}</span>
                        </div>
                        <div className="grid grid-cols-3 gap-2">
                          {(['720p', '1080p', 'Best'] as const).map((q) => {
                            const isSel = (settings.maxQuality || '1080p') === q;
                            return (
                              <button
                                key={q}
                                type="button"
                                onClick={() => setSettings({ ...settings, maxQuality: q })}
                                className={`py-2 rounded-xl text-xs font-bold border transition cursor-pointer ${
                                  isSel
                                    ? 'bg-blue-600 text-white border-blue-500 shadow-sm'
                                    : 'bg-slate-900 border-slate-800 text-slate-400 hover:text-white hover:bg-slate-800'
                                }`}
                              >
                                {q}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                      <p className="text-[11px] text-slate-400 leading-relaxed">
                        Select max yt-dlp format resolution. Prevents downloading oversized 4K files or low-res streams.
                      </p>
                    </div>

                    <div className="p-5 bg-slate-950/60 rounded-xl border border-slate-800 flex flex-col justify-between space-y-3">
                      <div className="space-y-3">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-bold text-white">Cookies File (cookies.txt)</span>
                          <span className="text-xs font-mono font-bold text-blue-400 truncate max-w-[200px]">
                            {settings.cookiesFile ? 'Configured' : 'None'}
                          </span>
                        </div>
                        <input
                          type="text"
                          value={settings.cookiesFile || ''}
                          onChange={(e) => setSettings({ ...settings, cookiesFile: e.target.value })}
                          placeholder="Path to cookies.txt (e.g. C:\path\to\cookies.txt)"
                          className="w-full text-xs bg-slate-900 border border-slate-800 rounded-xl px-3.5 py-2.5 text-slate-200 placeholder-slate-500 focus:outline-none focus:border-blue-500"
                        />
                      </div>
                      <p className="text-[11px] text-slate-400 leading-relaxed">
                        Netscape-format cookies file. Bypasses age gates and bot verification without accessing browser profile databases.
                      </p>
                    </div>

                    <div
                      id="youtube-sign-in"
                      ref={signInCardRef}
                      className={`md:col-span-2 p-5 bg-slate-950/60 rounded-xl border space-y-3 transition-colors ${
                        cookieHighlight ? 'border-amber-400/70' : 'border-slate-800'
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span
                          className="text-xs font-bold text-white"
                          title="Passes your browser's YouTube cookies to yt-dlp (--cookies-from-browser). They are read on this PC only."
                        >
                          YouTube sign-in
                        </span>
                        <span className="text-xs font-mono font-bold text-cyan-400 capitalize">{settings.cookiesFromBrowser || 'none'}</span>
                      </div>
                      <p className="text-[11px] text-slate-400">
                        When YouTube asks to confirm you&apos;re not a bot, pick a browser where you&apos;re signed in to YouTube.
                      </p>
                      <div className="flex flex-col sm:flex-row gap-3">
                        <select
                          value={settings.cookiesFromBrowser || 'none'}
                          onChange={(e) => {
                            setSettings({ ...settings, cookiesFromBrowser: e.target.value });
                            setCookieTest(null);
                          }}
                          className="flex-1 min-w-0 text-xs bg-slate-900 border border-slate-800 rounded-xl px-3.5 py-2.5 text-slate-200 focus:outline-none focus:border-blue-500 cursor-pointer"
                        >
                          <option value="none">Don&apos;t sign in</option>
                          <option value="firefox">Mozilla Firefox (works best)</option>
                          <option value="edge">Microsoft Edge</option>
                          <option value="chrome">Google Chrome</option>
                          <option value="brave">Brave</option>
                        </select>
                        <button
                          type="button"
                          disabled={!settings.cookiesFromBrowser || settings.cookiesFromBrowser === 'none' || cookieTest === 'busy'}
                          onClick={async () => {
                            setCookieTest('busy');
                            try {
                              setCookieTest(await testBrowserCookies(settings.cookiesFromBrowser || 'none'));
                            } catch (e) {
                              setCookieTest({ ok: false, signed_in: false, message: e instanceof Error ? e.message : String(e) });
                            }
                          }}
                          className="px-5 py-2.5 rounded-xl text-xs font-bold bg-blue-600 text-white hover:bg-blue-500 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer transition shrink-0"
                        >
                          {cookieTest === 'busy' ? 'Testing...' : 'Test'}
                        </button>
                      </div>
                      {cookieTest && cookieTest !== 'busy' ? (
                        <p className={`text-[11px] flex items-start gap-1.5 ${cookieTest.signed_in ? 'text-emerald-400' : 'text-amber-400/90'}`}>
                          {cookieTest.signed_in ? <CheckCircle2 className="w-3.5 h-3.5 shrink-0 mt-px" /> : <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-px" />}
                          <span>{cookieTest.message}</span>
                        </p>
                      ) : (
                        <p className="text-[11px] text-amber-400/90">
                          Chrome, Edge and Brave often lock their cookies on Windows. Firefox works best.
                        </p>
                      )}
                    </div>
                  </div>
                </div>

                {/* SaaS Token System Card */}
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 md:p-8 space-y-6">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                    <h3 className="text-xs font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2">
                      <Coins className="w-4 h-4 text-amber-400" />
                      <span>SaaS Token Balance</span>
                    </h3>
                    <button
                      onClick={handleRefill}
                      disabled={isRefillingTokens}
                      className="px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold transition flex items-center gap-2 cursor-pointer shadow-sm self-start sm:self-auto"
                    >
                      <PlusCircle className="w-4 h-4" />
                      <span>{isRefillingTokens ? 'Refilling...' : 'Refill +50,000 Tokens'}</span>
                    </button>
                  </div>

                  <div className="p-5 bg-slate-950/60 rounded-xl border border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                    <div>
                      <span className="text-xs text-slate-400">Remaining Free Tokens</span>
                      <p className="text-3xl font-mono font-extrabold text-amber-300 mt-1">
                        {remainingTokens.toLocaleString()}
                      </p>
                    </div>
                    <div className="text-left sm:text-right">
                      <span className="text-xs text-slate-400">Total Tokens Consumed</span>
                      <p className="text-lg font-mono text-slate-200 font-bold mt-1">
                        {(tokenStatus?.tokens_used_total ?? 0).toLocaleString()}
                      </p>
                    </div>
                  </div>

                  {/* Usage Bar */}
                  <div className="space-y-2">
                    <div className="flex justify-between text-xs text-slate-400">
                      <span>Quota Capacity</span>
                      <span className="font-mono text-white">50,000 token batches</span>
                    </div>
                    <div className="w-full bg-slate-950 h-2.5 rounded-xl overflow-hidden border border-slate-800">
                      <div
                        className="bg-amber-500 h-full transition-all duration-300 rounded-xl"
                        style={{
                          width: `${Math.min(100, Math.max(10, (remainingTokens / 50000) * 100))}%`,
                        }}
                      />
                    </div>
                  </div>
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </main>
      </div>

      {/* AI Key Management Modal */}
      <SettingsModal
        isOpen={isSettingsModalOpen}
        onClose={() => setIsSettingsModalOpen(false)}
        onSave={(provider, key) => {
          setAiProvider(provider);
          setApiKey(key);
          try {
            localStorage.setItem('autoshorts_ai_provider', provider);
            localStorage.setItem('autoshorts_api_key', key);
          } catch {
            // ignore
          }
          addToast(
            'success',
            'AI Engine Configured',
            provider === 'local'
              ? 'Active: Zero-cost Local Heuristics'
              : `Active: ${provider.toUpperCase()} API Key Linked`
          );
        }}
        currentProvider={aiProvider}
        currentApiKey={apiKey}
      />
    </div>
  );
}
