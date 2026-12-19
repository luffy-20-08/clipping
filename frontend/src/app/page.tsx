'use client';

import React, { useState, useEffect, useRef, useCallback, useSyncExternalStore } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  getSystemStatus,
  getTokenStatus,
  refillTokens,
  uploadVideoFile,
  uploadLogoFile,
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
import { SUBTITLE_STYLE_COLORS, captionFontFaces } from '@/lib/registries';
import { EMPTY_MOMENTS, momentsPayload, type MomentsValue } from '@/components/MomentsInput';
import Celebrate from '@/components/Celebrate';
import ThumbnailStudio from '@/components/ThumbnailStudio';
import AutoPost from '@/components/AutoPost';
import Insights from '@/components/Insights';
import Campaigns, { type CampaignPick } from '@/components/Campaigns';
import ClipEditor from '@/components/ClipEditor';
import StudioEditor from '@/components/StudioEditor';
import { isRunning, type LiveSessionItem } from '@/components/LiveStreams';
import { isVideoRunning, type VideoJobItem } from '@/components/VideoJobs';
import SettingsModal from '@/components/SettingsModal';

import StudioShell from '@/components/studio/StudioShell';
import CreateWorkspace from '@/components/studio/CreateWorkspace';
import QueueView, { type QueueSubTab } from '@/components/studio/QueueView';
import LibraryView from '@/components/studio/LibraryView';
import TemplatesView from '@/components/studio/TemplatesView';
import SettingsView from '@/components/studio/SettingsView';
import {
  AUTO_LENGTH,
  BACKEND_URL,
  DEFAULT_SETTINGS,
  MUSIC_STYLES,
  failureAdvice,
  parseClock,
  toClipOutput,
  type NavTab,
  type SelectedVideo,
  type ToastNotice,
} from '@/components/studio/constants';

const subscribeTheme = (onChange: () => void) => {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
  return () => observer.disconnect();
};
const readIsDark = () => !document.documentElement.classList.contains('light');

export default function App() {
  const [activeNav, setActiveNav] = useState<NavTab>('create');
  const [queueSubTab, setQueueSubTab] = useState<QueueSubTab>('videos');
  const isDarkMode = useSyncExternalStore(subscribeTheme, readIsDark, () => true);

  // Source & Ingestion
  const [videoInputMode, setVideoInputMode] = useState<'link' | 'vod' | 'upload'>('link');
  const [vodStart, setVodStart] = useState('');
  const [vodEnd, setVodEnd] = useState('');
  const [vodChat, setVodChat] = useState(true);
  const [liveReactions, setLiveReactions] = useState(true);
  const [reelFormat, setReelFormat] = useState(true);
  const [moments, setMoments] = useState<MomentsValue>(EMPTY_MOMENTS);
  const [videoUrl, setVideoUrl] = useState('');
  const [selectedVideo, setSelectedVideo] = useState<SelectedVideo | null>(null);
  const [localPathInput, setLocalPathInput] = useState('');
  const [isDragging, setIsDragging] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [isRegisteringPath, setIsRegisteringPath] = useState(false);

  // Active Campaign
  const [activeCampaign, setActiveCampaignState] = useState<CampaignPick | null>(null);
  const setActiveCampaign = useCallback((c: CampaignPick | null) => {
    setActiveCampaignState(c);
    try {
      if (c) localStorage.setItem('autoshorts-campaign', JSON.stringify(c));
      else localStorage.removeItem('autoshorts-campaign');
    } catch {
      // localStorage unavailable
    }
  }, []);
  useEffect(() => {
    const t = window.setTimeout(() => {
      try {
        const raw = localStorage.getItem('autoshorts-campaign');
        if (raw) setActiveCampaignState(JSON.parse(raw));
      } catch {
        // ignore broken saved value
      }
    }, 0);
    return () => window.clearTimeout(t);
  }, []);

  // Clip Settings & AI Provider
  const [settings, setSettings] = useState<ClipSettingsType>(DEFAULT_SETTINGS);
  const [templateCategory, setTemplateCategory] = useState<TemplateCategory>('all');
  const [isSettingsModalOpen, setIsSettingsModalOpen] = useState(false);
  const [aiProvider, setAiProvider] = useState<string>('local');
  const [apiKey, setApiKey] = useState<string>('');

  // Processing & Errors
  const [isProcessing, setIsProcessing] = useState(false);
  const [activeJob, setActiveJob] = useState<JobStatus | null>(null);
  const [outputClips, setOutputClips] = useState<ClipOutput[]>([]);
  const [errorMessage, setErrorMessage] = useState<{ message: string; actionable?: string } | null>(null);

  // YouTube Sign-In Test
  const [cookieTest, setCookieTest] = useState<CookieTestResult | 'busy' | null>(null);
  const [cookieHighlight, setCookieHighlight] = useState(false);
  const scrollToSignInRef = useRef(false);
  const signInCardRef = (el: HTMLDivElement | null) => {
    if (el && scrollToSignInRef.current) {
      scrollToSignInRef.current = false;
      setTimeout(() => el.scrollIntoView({ behavior: 'smooth', block: 'center' }), 100);
    }
  };
  const openYouTubeSignIn = () => {
    setActiveNav('settings');
    setCookieHighlight(true);
    const card = document.getElementById('youtube-sign-in');
    if (card) card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    else scrollToSignInRef.current = true;
    setTimeout(() => setCookieHighlight(false), 5000);
  };

  // Notifications & System Status
  const [toasts, setToasts] = useState<ToastNotice[]>([]);
  const [sysStatus, setSysStatus] = useState<SystemStatus | null>(null);
  const [tokenStatus, setTokenStatus] = useState<TokenStatus | null>(null);
  const [isRefreshingStatus, setIsRefreshingStatus] = useState(false);
  const [isRefillingTokens, setIsRefillingTokens] = useState(false);
  const [isInitialLoading, setIsInitialLoading] = useState(true);

  // Refs & Logo Upload
  const fileInputRef = useRef<HTMLInputElement>(null);
  const logoInputRef = useRef<HTMLInputElement>(null);
  const [logoUploading, setLogoUploading] = useState(false);
  const [logoError, setLogoError] = useState<string | null>(null);
  const [logoPreviewFailed, setLogoPreviewFailed] = useState(false);

  const eventSourceRef = useRef<EventSource | null>(null);
  const isSubmittingRef = useRef<boolean>(false);
  const sessionIdRef = useRef<string>('');

  // Library
  const [libraryClips, setLibraryClips] = useState<ClipOutput[]>([]);
  const [libraryFolder, setLibraryFolder] = useState<string>('');
  const [deleteAllStep, setDeleteAllStep] = useState<0 | 1 | 2>(0);
  const [deletingAll, setDeletingAll] = useState(false);

  // Live Sessions & Video Queue
  const [liveSessions, setLiveSessions] = useState<LiveSessionItem[]>([]);
  const [selectedLiveId, setSelectedLiveId] = useState<string | null>(null);
  const [videoJobs, setVideoJobs] = useState<VideoJobItem[]>([]);
  const [selectedVideoId, setSelectedVideoId] = useState<string | null>(null);
  const videoPollRef = useRef<Map<string, () => void>>(new Map());
  const hiddenVideosRef = useRef<Set<string>>(new Set());
  const liveEsRef = useRef<Map<string, { close: () => void }>>(new Map());

  // Audio / Caption Previews & Editors
  const previewAudioRef = useRef<HTMLAudioElement | null>(null);
  const [playingMood, setPlayingMood] = useState<string | null>(null);
  const [previewSub, setPreviewSub] = useState<string | null>(null);
  const [editingClip, setEditingClip] = useState<ClipOutput | null>(null);
  const [studioClip, setStudioClip] = useState<ClipOutput | null>(null);
  const [celebrate, setCelebrate] = useState(0);

  const openClipEditor = (clip: ClipOutput, mode: 'edit' | 'studio' = 'edit') => {
    if (mode === 'studio') {
      setEditingClip(null);
      setStudioClip(clip);
    } else {
      setEditingClip(clip);
    }
  };

  const toastSeqRef = useRef(0);
  const addToast = (type: 'success' | 'error' | 'info', title: string, message?: string) => {
    toastSeqRef.current += 1;
    const id = `toast-${toastSeqRef.current}`;
    setToasts((prev) => [...prev, { id, type, title, message }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3500);
  };

  const toggleTheme = () => {
    const root = document.documentElement;
    const next = root.classList.contains('light') ? 'dark' : 'light';
    root.classList.add('theme-switching');
    root.classList.remove('dark', 'light');
    root.classList.add(next);
    try {
      localStorage.setItem('autoshorts-theme', next);
    } catch {
      // private mode
    }
    window.setTimeout(() => root.classList.remove('theme-switching'), 350);
  };

  const refreshLibrary = async () => {
    try {
      const lib = await getLibrary();
      setLibraryClips(lib.clips.map(toClipOutput));
      setLibraryFolder(lib.folder);
    } catch {
      // backend offline
    }
  };

  useEffect(() => {
    let cancelled = false;
    getLibrary()
      .then((lib) => {
        if (cancelled) return;
        setLibraryClips(lib.clips.map(toClipOutput));
        setLibraryFolder(lib.folder);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [activeNav]);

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

  const fetchStatus = async () => {
    setIsRefreshingStatus(true);
    try {
      const [s, t] = await Promise.all([getSystemStatus(), getTokenStatus()]);
      setSysStatus((prev) => (s.device === 'Backend Offline' && prev && prev.device !== 'Offline' ? prev : s));
      setTokenStatus(t);
    } catch {
      setSysStatus({ ffmpegAvailable: true, hardwareAccel: 'CPU', device: 'Offline', ollamaAvailable: false });
      setErrorMessage({
        message: 'The local backend is not running. Start it in a terminal; this page reconnects by itself.',
        actionable: 'cd backend; .\\venv\\Scripts\\python.exe run.py',
      });
    } finally {
      setIsRefreshingStatus(false);
      setIsInitialLoading(false);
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
        // ignore
      }
      fetchStatus();
    }, 0);
    const interval = setInterval(fetchStatus, 15000);
    const es = eventSourceRef.current;
    return () => {
      window.clearTimeout(t);
      clearInterval(interval);
      if (es) es.close();
    };
  }, []);

  const handleRefill = async () => {
    setIsRefillingTokens(true);
    try {
      const updated = await refillTokens();
      setTokenStatus(updated);
      addToast('success', 'Token Quota Refilled', '+50,000 free local tokens added.');
    } catch {
      addToast('error', 'Backend Unreachable', 'Could not connect to localhost:8000.');
    } finally {
      setIsRefillingTokens(false);
    }
  };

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

  const handleFileUpload = async (file: File) => {
    setErrorMessage(null);
    setUploadProgress(0);
    try {
      const result = await uploadVideoFile(file, (percent) => setUploadProgress(percent));
      setSelectedVideo({
        fileId: result.fileId,
        filePath: result.filePath,
        fileName: file.name,
        fileSize: file.size,
      });
      addToast('success', 'Video Staged', `${file.name} ready for processing.`);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'File upload failed';
      setErrorMessage({
        message: msg.includes('Failed to fetch')
          ? 'Local backend offline. Please start the backend in your terminal.'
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
      addToast('info', 'Empty Path', 'Enter an absolute file path on disk.');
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
      addToast('success', 'Path Linked', 'Zero-copy local video registered.');
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Invalid local path';
      setErrorMessage({
        message: `File path verification failed: ${msg}`,
        actionable: 'Verify the file exists on disk (.mp4, .mkv, .mov).',
      });
      setSelectedVideo(null);
    } finally {
      setIsRegisteringPath(false);
    }
  };

  // Pickers helpers
  const styleColorsFor = (style: SubtitleStyle) => SUBTITLE_STYLE_COLORS[style] ?? SUBTITLE_STYLE_COLORS.hormozi;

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

  const resetStyleColors = () => {
    const colors = styleColorsFor(settings.subtitleStyle);
    setSettings((prev) => ({ ...prev, textColor: colors.text, highlightColor: colors.highlight, customColors: false }));
  };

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

  // Live & Video job polling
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
    let seen = -1;
    let stopped = false;
    const es = {
      close: () => {
        stopped = true;
        clearInterval(timer);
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
      es.close();
      liveEsRef.current.delete(jobId);
      void refreshLibrary();
      if (d.status === 'failed') {
        addToast('error', 'Live session ended with an error', d.error_message || d.error || d.stage || 'See backend log.');
      } else {
        addToast('success', 'Live session finished', d.stage || `${clips.length} clips saved`);
      }
    };

    const poll = async () => {
      if (stopped) return;
      try {
        const r = await fetch(`${BACKEND_URL}/api/jobs/${jobId}`);
        if (r.status === 404 && !stopped) {
          es.close();
          liveEsRef.current.delete(jobId);
          setLiveSessions((prev) =>
            prev.map((s) =>
              s.jobId === jobId
                ? { ...s, status: 'completed', stopping: false, stage: 'Ended when backend restarted. Clips are in Clip Library.' }
                : s
            )
          );
          void refreshLibrary();
          return;
        }
        if (r.ok && !stopped) handle(await r.json());
      } catch {
        // retry next tick
      }
    };
    const timer = setInterval(poll, 4000);
    void poll();
  };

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
                ? { ...v, status: 'failed', error: 'Stopped when backend restarted. Finished clips are in Clip Library.' }
                : v
            )
          );
          return;
        }
        if (!r.ok) return;
        d = await r.json();
      } catch {
        return;
      }
      if (stopped) return;
      if (d.status === 'live_recording') {
        stop();
        setVideoJobs((prev) => prev.filter((v) => v.jobId !== jobId));
        watchLiveSession(jobId, item.source, item.title);
        setSelectedLiveId(jobId);
        setQueueSubTab('live');
        setActiveNav('queue');
        addToast('success', 'Live session started', 'Stream is live now: recording & clipping from chat.');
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
          addToast('success', 'Clips Ready!', `${item.title || 'Video'}: ${clips.length} shorts created.`);
        }
      } else if (d.status === 'failed' && err) {
        stop();
        setErrorMessage({ message: err, actionable: failureAdvice(err) });
        addToast('error', `${item.title || 'Video'} failed`, err);
      }
    };
    const timer = setInterval(poll, 3000);
    void poll();
  };

  const handleCancelVideo = async (jobId: string) => {
    const v = videoJobs.find((x) => x.jobId === jobId);
    if (!window.confirm(`Cancel "${v?.title || v?.source || 'this video'}"?\n\nClips it already made stay in Clip Library.`)) return;
    setVideoJobs((prev) => prev.map((x) => (x.jobId === jobId ? { ...x, cancelling: true } : x)));
    try {
      await cancelVideoJob(jobId);
      setVideoJobs((prev) =>
        prev.map((x) =>
          x.jobId === jobId ? { ...x, status: 'cancelled', cancelling: false, stage: 'Cancelled. Finished clips stay in Clip Library.' } : x
        )
      );
      videoPollRef.current.get(jobId)?.();
      void refreshLibrary();
      addToast('info', 'Video cancelled', 'Finished clips stay in Clip Library.');
    } catch (e) {
      setVideoJobs((prev) => prev.map((x) => (x.jobId === jobId ? { ...x, cancelling: false } : x)));
      addToast('error', 'Could not cancel', e instanceof Error ? e.message : String(e));
    }
  };

  const handleStopLive = async (jobId: string) => {
    setLiveSessions((prev) => prev.map((s) => (s.jobId === jobId ? { ...s, stopping: true } : s)));
    try {
      await stopLiveJob(jobId);
      addToast('success', 'Stopping live session', 'Finishing pending clips before closing recording.');
    } catch (e) {
      setLiveSessions((prev) => prev.map((s) => (s.jobId === jobId ? { ...s, stopping: false } : s)));
      addToast('error', 'Could not stop', e instanceof Error ? e.message : String(e));
    }
  };

  // Sync ongoing jobs on mount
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
        // backend offline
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
        // backend offline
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

  const playMusicPreview = (mood: string) => {
    previewAudioRef.current?.pause();
    if (mood === 'auto' || playingMood === mood) {
      setPlayingMood(null);
      return;
    }
    const audio = new Audio(`${BACKEND_URL}/api/previews/music/${mood}`);
    audio.volume = 0.8;
    audio.onended = () => setPlayingMood(null);
    previewAudioRef.current = audio;
    setPlayingMood(mood);
    audio.play().catch(() => {
      setPlayingMood(null);
      addToast('error', 'Could not play preview', 'Check that the backend is running.');
    });
  };

  const stopMusicPreview = () => {
    previewAudioRef.current?.pause();
    setPlayingMood(null);
  };

  useEffect(() => () => previewAudioRef.current?.pause(), []);

  const isJobInFlight =
    isProcessing || (activeJob !== null && activeJob.status !== 'completed' && activeJob.status !== 'failed');

  const handleProcess = async () => {
    if (isSubmittingRef.current || isJobInFlight) return;

    const trimmedUrl = videoUrl.trim();
    if (!selectedVideo && !trimmedUrl) {
      addToast('error', 'No Video Provided', 'Paste a video link or upload a file.');
      return;
    }

    const isVod = videoInputMode === 'vod';
    const reelOn = reelFormat && videoInputMode !== 'upload';
    const vodFrom = isVod ? parseClock(vodStart) : null;
    const vodTo = isVod ? parseClock(vodEnd) : null;
    if (isVod) {
      if (!trimmedUrl) {
        addToast('error', 'No Stream Link', 'Paste the past stream link.');
        return;
      }
      if (Number.isNaN(vodFrom) || Number.isNaN(vodTo)) {
        addToast('error', 'Invalid Time Format', 'Use h:mm:ss, e.g. 1:05:30.');
        return;
      }
      if (vodFrom !== null && vodTo !== null && vodTo <= vodFrom + 10) {
        addToast('error', 'End Too Early', 'Stop at must be at least 10 seconds after Start at.');
        return;
      }
    }

    if (moments.shots.some((s) => s.status === 'uploading')) {
      addToast('error', 'Screenshots Uploading', 'Wait for screenshots to finish uploading first.');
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
      facecam_ratio: settings.facecamRatio || 0.4,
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
      reel_agent: settings.reelAgent ?? true,
      ...momentsPayload(moments),
    };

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
        throw new Error(errJson.detail || `Server responded with HTTP ${response.status}`);
      }

      const data = await response.json();
      const jobId = data.job_id || data.jobId;
      if (!jobId) throw new Error('Backend failed to return a valid job ID.');

      if (liveEsRef.current.has(jobId)) {
        addToast('info', 'Already recording this stream', 'Track it in Live & Queue.');
        setIsProcessing(false);
        return;
      }

      watchVideoJob(jobId, {
        jobId,
        title: trimmedUrl ? '' : selectedVideo?.fileName || '',
        source: trimmedUrl || selectedVideo?.fileName || 'Video',
        isLink: Boolean(trimmedUrl),
        startedAt: Date.now(),
        stage: trimmedUrl ? 'Checking link...' : 'Queued for processing',
      });
      setActiveJob(null);
      setVideoUrl('');
      setSelectedVideo(null);
      setMoments(EMPTY_MOMENTS);
      setIsProcessing(false);
      addToast('success', 'Job Started', 'Added to Active Jobs. Follow progress in Live & Queue.');
    } catch (err: unknown) {
      const rawMsg = err instanceof Error ? err.message : 'Unknown connection error';
      const isConnErr =
        rawMsg.includes('Failed to fetch') || rawMsg.includes('NetworkError') || rawMsg.includes('connect');
      const userNotice = isConnErr
        ? 'Cannot connect to local backend. Is FastAPI running?'
        : `Generation failed: ${rawMsg}`;
      setErrorMessage({
        message: userNotice,
        actionable: 'cd backend && uvicorn main:app --reload --port 8000',
      });
      addToast('error', 'Backend Unreachable', userNotice);
      setActiveJob(null);
      setIsProcessing(false);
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

  const handleDeleteClip = async (id: string) => {
    const clip = [...libraryClips, ...outputClips].find((c) => c.id === id);
    const ok = window.confirm(
      `Delete "${clip?.title || 'this clip'}" permanently?\n\nThe video file will be removed from your Clips folder.`
    );
    if (!ok) return;
    try {
      await deleteLibraryClip(id);
      setOutputClips((prev) => prev.filter((c) => c.id !== id));
      setLibraryClips((prev) => prev.filter((c) => c.id !== id));
      addToast('success', 'Clip deleted', 'Removed from your Clips folder.');
    } catch (e) {
      addToast('error', 'Delete failed', e instanceof Error ? e.message : String(e));
    }
  };

  const handleDeleteAllClips = async () => {
    setDeletingAll(true);
    try {
      const r = await deleteAllLibraryClips();
      setOutputClips([]);
      await refreshLibrary();
      const extra = [
        r.kept_live ? `${r.kept_live} live clip(s) still recording were kept.` : '',
        r.failed.length ? `${r.failed.length} could not be deleted.` : '',
      ]
        .filter(Boolean)
        .join(' ');
      addToast(r.failed.length ? 'error' : 'success', `Deleted ${r.deleted} clips`, extra || 'Clip library cleared.');
    } catch (e) {
      addToast('error', 'Delete failed', e instanceof Error ? e.message : String(e));
    } finally {
      setDeletingAll(false);
      setDeleteAllStep(0);
    }
  };

  return (
    <>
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
              setOutputClips((prev) =>
                prev.map((c) => (c.id === id ? { ...c, videoUrl: c.videoUrl.split('?')[0] + `?v=${Date.now()}` } : c))
              );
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
            aiProvider={aiProvider}
            apiKey={apiKey}
            onClose={() => setStudioClip(null)}
            notify={addToast}
            onDone={async (id) => {
              setStudioClip(null);
              setCelebrate((n) => n + 1);
              await refreshLibrary();
              setOutputClips((prev) =>
                prev.map((c) => (c.id === id ? { ...c, videoUrl: c.videoUrl.split('?')[0] + `?v=${Date.now()}` } : c))
              );
            }}
          />
        )}
      </AnimatePresence>

      <SettingsModal
        isOpen={isSettingsModalOpen}
        onClose={() => setIsSettingsModalOpen(false)}
        currentProvider={aiProvider}
        currentApiKey={apiKey}
        onSave={(provider, key) => {
          setAiProvider(provider);
          setApiKey(key);
          try {
            localStorage.setItem('autoshorts_ai_provider', provider);
            localStorage.setItem('autoshorts_api_key', key);
          } catch {
            // ignore
          }
          addToast('success', 'AI Engine Updated', `Switched to ${provider.toUpperCase()}.`);
        }}
      />

      <StudioShell
        activeNav={activeNav}
        onSelectNav={(tab) => {
          setActiveNav(tab);
          if (tab === 'queue') {
            setSelectedLiveId(null);
            setSelectedVideoId(null);
            if (liveSessions.some(isRunning) && !videoJobs.some(isVideoRunning)) {
              setQueueSubTab('live');
            }
          }
        }}
        liveRunningCount={liveSessions.filter(isRunning).length}
        videoRunningCount={videoJobs.filter(isVideoRunning).length}
        libraryCount={libraryClips.length}
        aiProvider={aiProvider}
        onOpenAiModal={() => setIsSettingsModalOpen(true)}
        sysStatus={sysStatus}
        tokenStatus={tokenStatus}
        isInitialLoading={isInitialLoading}
        isRefreshingStatus={isRefreshingStatus}
        isRefillingTokens={isRefillingTokens}
        onRefreshStatus={fetchStatus}
        onRefillTokens={handleRefill}
        isDarkMode={isDarkMode}
        onToggleTheme={toggleTheme}
        toasts={toasts}
      >
        <AnimatePresence mode="wait">
          <motion.div
            key={activeNav}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.2 }}
          >
            {activeNav === 'create' && (
              <CreateWorkspace
                videoInputMode={videoInputMode}
                setVideoInputMode={setVideoInputMode}
                videoUrl={videoUrl}
                setVideoUrl={setVideoUrl}
                selectedVideo={selectedVideo}
                setSelectedVideo={setSelectedVideo}
                localPathInput={localPathInput}
                setLocalPathInput={setLocalPathInput}
                isDragging={isDragging}
                setIsDragging={setIsDragging}
                uploadProgress={uploadProgress}
                isRegisteringPath={isRegisteringPath}
                fileInputRef={fileInputRef}
                onFileUpload={handleFileUpload}
                onRegisterLocalPath={handleRegisterLocalPath}
                vodStart={vodStart}
                setVodStart={setVodStart}
                vodEnd={vodEnd}
                setVodEnd={setVodEnd}
                vodChat={vodChat}
                setVodChat={setVodChat}
                liveReactions={liveReactions}
                setLiveReactions={setLiveReactions}
                reelFormat={reelFormat}
                setReelFormat={setReelFormat}
                moments={moments}
                setMoments={setMoments}
                activeCampaign={activeCampaign}
                onClearCampaign={() => setActiveCampaign(null)}
                settings={settings}
                setSettings={setSettings}
                templateCategory={templateCategory}
                setTemplateCategory={setTemplateCategory}
                onToggleTemplate={toggleTemplate}
                onToggleSubtitleStyle={toggleSubtitleStyle}
                onSelectSubtitleStyle={selectSubtitleStyle}
                onResetStyleColors={resetStyleColors}
                previewSub={previewSub}
                setPreviewSub={setPreviewSub}
                playingMood={playingMood}
                onPlayMusicPreview={playMusicPreview}
                onStopMusicPreview={stopMusicPreview}
                logoInputRef={logoInputRef}
                logoUploading={logoUploading}
                logoError={logoError}
                logoPreviewFailed={logoPreviewFailed}
                setLogoPreviewFailed={setLogoPreviewFailed}
                onLogoPick={handleLogoPick}
                aiProvider={aiProvider}
                onOpenSettingsModal={() => setIsSettingsModalOpen(true)}
                isJobInFlight={isJobInFlight}
                activeJob={activeJob}
                onCancelActiveJob={() => {
                  if (activeJob?.status === 'live_recording') {
                    stopLiveJob(activeJob.jobId).catch(() => undefined);
                  }
                  if (eventSourceRef.current) eventSourceRef.current.close();
                  setActiveJob(null);
                }}
                outputClips={outputClips}
                onReset={handleReset}
                onProcess={handleProcess}
                onDeleteClip={handleDeleteClip}
                onEditClip={openClipEditor}
                errorMessage={errorMessage}
                onDismissError={() => setErrorMessage(null)}
                onOpenYouTubeSignIn={openYouTubeSignIn}
                liveSessions={liveSessions}
                videoJobs={videoJobs}
                onStopLive={(id) => void handleStopLive(id)}
                onCancelVideo={(id) => void handleCancelVideo(id)}
                onNavigate={setActiveNav}
                onOpenLiveSession={(id) => {
                  setSelectedLiveId(id);
                  setQueueSubTab('live');
                  setActiveNav('queue');
                }}
                onOpenVideoJob={(id) => {
                  setSelectedVideoId(id);
                  setQueueSubTab('videos');
                  setActiveNav('queue');
                }}
              />
            )}

            {activeNav === 'queue' && (
              <QueueView
                subTab={queueSubTab}
                setSubTab={setQueueSubTab}
                liveSessions={liveSessions}
                selectedLiveId={selectedLiveId}
                setSelectedLiveId={setSelectedLiveId}
                onStopLive={(id) => void handleStopLive(id)}
                videoJobs={videoJobs}
                selectedVideoId={selectedVideoId}
                setSelectedVideoId={setSelectedVideoId}
                onCancelVideo={(id) => void handleCancelVideo(id)}
                onClearFinishedVideos={() => {
                  videoJobs.filter((v) => !isVideoRunning(v)).forEach((v) => hiddenVideosRef.current.add(v.jobId));
                  setVideoJobs((prev) => prev.filter(isVideoRunning));
                }}
                libraryClips={libraryClips}
                onDeleteClip={handleDeleteClip}
                onEditClip={openClipEditor}
                onNewClip={() => setActiveNav('create')}
                onLibraryChanged={() => void refreshLibrary()}
                notify={addToast}
              />
            )}

            {activeNav === 'library' && (
              <LibraryView
                clips={libraryClips}
                libraryFolder={libraryFolder}
                onOpenFolder={() =>
                  openClipsFolder().catch((e) =>
                    addToast('error', 'Could not open folder', e instanceof Error ? e.message : String(e))
                  )
                }
                onNewClips={() => setActiveNav('create')}
                onDeleteClip={handleDeleteClip}
                onEditClip={openClipEditor}
                deleteAllStep={deleteAllStep}
                setDeleteAllStep={setDeleteAllStep}
                deletingAll={deletingAll}
                onConfirmDeleteAll={() => void handleDeleteAllClips()}
              />
            )}

            {activeNav === 'templates' && (
              <TemplatesView
                settings={settings}
                templateCategory={templateCategory}
                setTemplateCategory={setTemplateCategory}
                onApplyTemplate={(id, name) => {
                  toggleTemplate(id);
                  setActiveNav('create');
                  addToast('info', 'Layout Updated', `Selected ${name} in Clip Studio.`);
                }}
                onApplySubtitle={(id, name) => {
                  toggleSubtitleStyle(id);
                  setActiveNav('create');
                  addToast('info', 'Caption Style Updated', `Selected ${name} in Clip Studio.`);
                }}
              />
            )}

            {activeNav === 'thumbnails' && (
              <ThumbnailStudio
                aiProvider={aiProvider}
                apiKey={apiKey}
                onOpenSettings={() => setIsSettingsModalOpen(true)}
                notify={addToast}
              />
            )}

            {activeNav === 'posting' && (
              <div className="space-y-6">
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                  <h2 className="text-lg font-bold text-white">Auto Post</h2>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Connect YouTube and Instagram, set daily slots, and publish queued shorts automatically.
                  </p>
                </div>
                <AutoPost apiBase={BACKEND_URL} notify={addToast} />
              </div>
            )}

            {activeNav === 'campaigns' && (
              <div className="space-y-6">
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                  <h2 className="text-lg font-bold text-white">Campaigns</h2>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Apply brand &amp; streamer campaign rules directly to your next clips.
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
                    setActiveNav('create');
                    addToast(
                      'success',
                      `Campaign applied: "${c.title}"`,
                      sourceUrl ? 'Stream link loaded in Clip Studio.' : 'Paste your video link in Clip Studio.'
                    );
                  }}
                />
              </div>
            )}

            {activeNav === 'insights' && (
              <div className="space-y-6">
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                  <h2 className="text-lg font-bold text-white">Analytics &amp; Insights</h2>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Track views, watch time, likes, and engagement across YouTube Shorts and Instagram Reels.
                  </p>
                </div>
                <Insights apiBase={BACKEND_URL} notify={addToast} onOpenPosting={() => setActiveNav('posting')} />
              </div>
            )}

            {activeNav === 'settings' && (
              <SettingsView
                aiProvider={aiProvider}
                apiKey={apiKey}
                onOpenAiModal={() => setIsSettingsModalOpen(true)}
                sysStatus={sysStatus}
                tokenStatus={tokenStatus}
                isRefillingTokens={isRefillingTokens}
                onRefillTokens={handleRefill}
                settings={settings}
                setSettings={setSettings}
                cookieTest={cookieTest}
                setCookieTest={setCookieTest}
                cookieHighlight={cookieHighlight}
                signInCardRef={signInCardRef}
              />
            )}
          </motion.div>
        </AnimatePresence>
      </StudioShell>
    </>
  );
}
