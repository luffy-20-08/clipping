'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { AnimatePresence } from 'framer-motion';
import {
  cancelVideoJob,
  createReelDraft,
  deleteAllLibraryClips,
  deleteLibraryClip,
  getLibrary,
  listLiveSessions,
  listVideoJobs,
  openClipsFolder,
  registerLocalPath,
  stopLiveJob,
  uploadVideoFile,
  type LibraryClipRecord,
  type VideoJobRecord,
} from '@/lib/api';
import { captionFontFaces } from '@/lib/registries';
import type { ClipOutput, LiveStats } from '@/types';
import Campaigns, { rulesSummary, type CampaignPick } from '@/components/Campaigns';
import Celebrate from '@/components/Celebrate';
import ClipEditor from '@/components/ClipEditor';
import CompletedSessions from '@/components/CompletedSessions';
import LiveStreams, { isRunning, type LiveSessionItem } from '@/components/LiveStreams';
import MomentsInput, { EMPTY_MOMENTS, momentsPayload, type MomentsValue } from '@/components/MomentsInput';
import StudioEditor from '@/components/StudioEditor';
import ThumbnailStudio from '@/components/ThumbnailStudio';
import VideoJobs, { VideoJobCard, isVideoRunning, type VideoJobItem } from '@/components/VideoJobs';
import { useAgent } from './AgentContext';
import AgentShell from './AgentShell';
import ClipGallery from './ClipGallery';
import LookOptions from './LookOptions';
import { Choice, EmptyNote, ErrorNote, Panel, Skeleton, Spinner, Switch, Tabs, useDialog } from './ui';
import {
  AUTO_LENGTH,
  BACKEND_URL,
  MUSIC_STYLES,
  failureAdvice,
  parseClock,
  toClipOutput,
  type SelectedVideo,
} from './constants';

type StudioTab = 'create' | 'library' | 'queue' | 'thumbnails' | 'campaigns';

export default function StudioWorkspace() {
  const router = useRouter();
  const { notify, aiProvider, apiKey, clipSettings: settings } = useAgent();

  const [activeTab, setActiveTab] = useState<StudioTab>('create');
  const [queueSubTab, setQueueSubTab] = useState<'videos' | 'live'>('videos');

  // Video source
  const [videoInputMode, setVideoInputMode] = useState<'link' | 'vod' | 'upload'>('link');
  const [videoUrl, setVideoUrl] = useState('');
  const [selectedVideo, setSelectedVideo] = useState<SelectedVideo | null>(null);
  const [localPathInput, setLocalPathInput] = useState('');
  const [isDragging, setIsDragging] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [isRegisteringPath, setIsRegisteringPath] = useState(false);

  // Stream / VOD / Reel / Moments / Campaign
  const [vodStart, setVodStart] = useState('');
  const [vodEnd, setVodEnd] = useState('');
  const [vodChat, setVodChat] = useState(true);
  const [liveReactions, setLiveReactions] = useState(true);
  const [reelFormat, setReelFormat] = useState(true);
  const [moments, setMoments] = useState<MomentsValue>(EMPTY_MOMENTS);
  const [activeCampaign, setActiveCampaignState] = useState<CampaignPick | null>(null);

  // Processing & Errors
  const [isProcessing, setIsProcessing] = useState(false);
  const [outputClips, setOutputClips] = useState<ClipOutput[]>([]);
  const [errorMessage, setErrorMessage] = useState<{ message: string; actionable?: string } | null>(null);

  // Library
  const [libraryClips, setLibraryClips] = useState<ClipOutput[]>([]);
  const [libraryLoading, setLibraryLoading] = useState(true);
  const [libraryError, setLibraryError] = useState<string | null>(null);
  const [jobsError, setJobsError] = useState<string | null>(null);
  const [libraryFolder, setLibraryFolder] = useState('');
  const [libraryQuery, setLibraryQuery] = useState('');
  const [deleteAllStep, setDeleteAllStep] = useState<0 | 1 | 2>(0);
  const [deletingAll, setDeletingAll] = useState(false);

  // Live & Video jobs
  const [liveSessions, setLiveSessions] = useState<LiveSessionItem[]>([]);
  const [selectedLiveId, setSelectedLiveId] = useState<string | null>(null);
  const [videoJobs, setVideoJobs] = useState<VideoJobItem[]>([]);
  const [selectedVideoId, setSelectedVideoId] = useState<string | null>(null);
  const videoPollRef = useRef<Map<string, () => void>>(new Map());
  const hiddenVideosRef = useRef<Set<string>>(new Set());
  const liveEsRef = useRef<Map<string, { close: () => void }>>(new Map());

  // Editors
  const [editingClip, setEditingClip] = useState<ClipOutput | null>(null);
  const [studioClip, setStudioClip] = useState<ClipOutput | null>(null);
  const [celebrate, setCelebrate] = useState(0);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const sessionIdRef = useRef('');
  const isSubmittingRef = useRef(false);

  const setActiveCampaign = useCallback((c: CampaignPick | null) => {
    setActiveCampaignState(c);
    try {
      if (c) localStorage.setItem('autoshorts-campaign', JSON.stringify(c));
      else localStorage.removeItem('autoshorts-campaign');
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    const t = window.setTimeout(() => {
      try {
        const raw = localStorage.getItem('autoshorts-campaign');
        if (raw) setActiveCampaignState(JSON.parse(raw));
        let sid = sessionStorage.getItem('autoshorts_session_id');
        if (!sid) {
          sid = `sess_${Date.now()}_${Math.random().toString(36).slice(2, 9)}`;
          sessionStorage.setItem('autoshorts_session_id', sid);
        }
        sessionIdRef.current = sid;
      } catch {
        // ignore
      }
    }, 0);
    return () => window.clearTimeout(t);
  }, []);

  const refreshLibrary = useCallback(async () => {
    try {
      const lib = await getLibrary();
      setLibraryClips(lib.clips.map(toClipOutput));
      setLibraryFolder(lib.folder);
      setLibraryError(null);
    } catch (e) {
      setLibraryError(e instanceof Error ? e.message : String(e));
    } finally {
      setLibraryLoading(false);
    }
  }, []);

  useEffect(() => {
    const t = window.setTimeout(() => void refreshLibrary(), 0);
    return () => window.clearTimeout(t);
  }, [refreshLibrary]);

  const watchLiveSession = useCallback(
    (jobId: string, url: string, title = '', startedAt = 0) => {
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
          window.clearInterval(timer);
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
          notify('success', 'New live clip', newest.chatSpikeReason || newest.title);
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
      };

      const poll = async () => {
        if (stopped) return;
        try {
          const r = await fetch(`${BACKEND_URL}/api/jobs/${jobId}`);
          if (r.status === 404 && !stopped) {
            es.close();
            liveEsRef.current.delete(jobId);
            void refreshLibrary();
            return;
          }
          if (r.ok && !stopped) handle(await r.json());
        } catch {
          // retry
        }
      };
      const timer = window.setInterval(poll, 4000);
      void poll();
    },
    [notify, refreshLibrary]
  );

  const watchVideoJob = useCallback(
    (jobId: string, item: Omit<VideoJobItem, 'status' | 'progress' | 'stage' | 'clips'> & Partial<VideoJobItem>) => {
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
        window.clearInterval(timer);
        videoPollRef.current.delete(jobId);
      };
      videoPollRef.current.set(jobId, stop);

      const poll = async () => {
        if (stopped) return;
        let d: {
          status?: string;
          progress?: number;
          stage?: string;
          clips?: LibraryClipRecord[];
          error_message?: string | null;
          error?: string | null;
        };
        try {
          const r = await fetch(`${BACKEND_URL}/api/jobs/${jobId}`);
          if (r.status === 404) {
            stop();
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
          setActiveTab('queue');
          notify('success', 'This is live', 'Recording it and watching the chat.');
          return;
        }
        const clips = (d.clips || []).map(toClipOutput);
        if (seen >= 0 && clips.length > seen) void refreshLibrary();
        seen = clips.length;
        const err = d.status === 'failed' ? d.error_message || d.error || 'Processing failed.' : undefined;
        setVideoJobs((prev) =>
          prev.map((v) =>
            v.jobId === jobId
              ? {
                  ...v,
                  status: d.status || v.status,
                  progress: typeof d.progress === 'number' ? d.progress : v.progress,
                  stage: d.stage || v.stage,
                  clips,
                  error: err,
                }
              : v
          )
        );
        if (d.status === 'cancelled') {
          stop();
          void refreshLibrary();
          return;
        }
        if (d.status === 'completed') {
          stop();
          void refreshLibrary();
          if (clips.length > 0) {
            setOutputClips(clips);
            setCelebrate((n) => n + 1);
            notify('success', 'Clips ready', `${clips.length} new in your library.`);
          }
        } else if (d.status === 'failed' && err) {
          stop();
          setErrorMessage({ message: err, actionable: failureAdvice(err) });
          notify('error', `${item.title || 'Video'} failed`, err);
        }
      };
      const timer = window.setInterval(poll, 3000);
      void poll();
    },
    [notify, refreshLibrary, watchLiveSession]
  );

  // Re-hydrate ongoing video jobs & live streams on mount + 20s sync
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

    const syncAll = async () => {
      try {
        const [rows, sessions] = await Promise.all([
          listVideoJobs(),
          listLiveSessions(),
        ]);
        setJobsError(null);
        const filteredRows = rows.filter((r) => !hiddenVideosRef.current.has(r.job_id));
        setVideoJobs((prev) => {
          const next = prev.map((v) => {
            const r = filteredRows.find((x) => x.job_id === v.jobId);
            return r && r.title ? { ...v, title: r.title } : v;
          });
          for (const r of filteredRows) {
            if (!next.some((v) => v.jobId === r.job_id)) next.push(fromRecord(r));
          }
          return next.sort((a, b) => b.startedAt - a.startedAt);
        });
        for (const r of filteredRows) {
          if (!['completed', 'failed', 'cancelled'].includes(r.status)) {
            watchVideoJob(r.job_id, fromRecord(r));
          }
        }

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
      } catch (e) {
        setJobsError(e instanceof Error ? e.message : String(e));
      }
    };

    void syncAll();
    const timer = window.setInterval(syncAll, 20000);
    const polls = videoPollRef.current;
    const feeds = liveEsRef.current;
    return () => {
      window.clearInterval(timer);
      polls.forEach((stop) => stop());
      feeds.forEach((es) => es.close());
      feeds.clear();
    };
  }, [watchLiveSession, watchVideoJob]);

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
      notify('success', 'Video ready', file.name);
    } catch (err) {
      setErrorMessage({
        message: err instanceof Error ? err.message : 'File upload failed',
        actionable: 'Check that the backend is on, then try again.',
      });
      setSelectedVideo(null);
    } finally {
      setUploadProgress(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleRegisterLocalPath = async () => {
    if (!localPathInput.trim()) return;
    setErrorMessage(null);
    setIsRegisteringPath(true);
    try {
      const result = await registerLocalPath(localPathInput.trim());
      setSelectedVideo({
        fileId: result.fileId,
        filePath: result.filePath,
        fileName: localPathInput.split(/[\\/]/).pop() || 'local_video.mp4',
      });
      notify('success', 'Video ready');
    } catch (err) {
      setErrorMessage({
        message: err instanceof Error ? err.message : 'Invalid local path',
        actionable: 'Check the path. It should end in .mp4, .mkv or .mov.',
      });
      setSelectedVideo(null);
    } finally {
      setIsRegisteringPath(false);
    }
  };

  const handleProcess = async () => {
    if (isSubmittingRef.current || isProcessing) return;
    const trimmedUrl = videoUrl.trim();
    if (!selectedVideo && !trimmedUrl) {
      notify('error', 'No video yet', 'Paste a link or choose a file.');
      return;
    }
    const isVod = videoInputMode === 'vod';
    const reelOn = reelFormat && videoInputMode !== 'upload';
    const vodFrom = isVod ? parseClock(vodStart) : null;
    const vodTo = isVod ? parseClock(vodEnd) : null;
    if (isVod && (Number.isNaN(vodFrom) || Number.isNaN(vodTo))) {
      notify('error', 'That time does not work', 'Write it like 1:05:30.');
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
      duration: reelOn
        ? 25
        : settings.useRange
        ? settings.maxDuration ?? 60
        : settings.duration === 'auto'
        ? 60
        : settings.duration,
      min_duration: reelOn
        ? 10
        : settings.useRange
        ? settings.minDuration ?? 15
        : settings.duration === 'auto'
        ? AUTO_LENGTH[0]
        : undefined,
      max_duration: reelOn
        ? 25
        : settings.useRange
        ? settings.maxDuration ?? 60
        : settings.duration === 'auto'
        ? AUTO_LENGTH[1]
        : undefined,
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
      progress_bar_color: settings.progressBarColor || '#FFC20E',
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
      if (!jobId) throw new Error('Backend failed to return a job ID.');

      watchVideoJob(jobId, {
        jobId,
        title: trimmedUrl ? '' : selectedVideo?.fileName || '',
        source: trimmedUrl || selectedVideo?.fileName || 'Video',
        isLink: Boolean(trimmedUrl),
        startedAt: Date.now(),
        stage: trimmedUrl ? 'Checking the link' : 'Waiting to start',
      });
      setVideoUrl('');
      setSelectedVideo(null);
      setMoments(EMPTY_MOMENTS);
      notify('success', 'Started', 'You can follow it under Jobs and add another video.');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to start job';
      setErrorMessage({ message: msg, actionable: failureAdvice(msg) });
      notify('error', 'Could not start', msg);
    } finally {
      setIsProcessing(false);
      isSubmittingRef.current = false;
    }
  };

  const handleCancelVideo = async (jobId: string) => {
    if (!window.confirm('Cancel this job? Finished clips stay in your library.')) return;
    try {
      await cancelVideoJob(jobId);
      setVideoJobs((prev) =>
        prev.map((x) => (x.jobId === jobId ? { ...x, status: 'cancelled', cancelling: false } : x))
      );
      videoPollRef.current.get(jobId)?.();
      void refreshLibrary();
      notify('info', 'Job cancelled');
    } catch (e) {
      notify('error', 'Cancel failed', e instanceof Error ? e.message : String(e));
    }
  };

  const handleStopLive = async (jobId: string) => {
    setLiveSessions((prev) => prev.map((s) => (s.jobId === jobId ? { ...s, stopping: true } : s)));
    try {
      await stopLiveJob(jobId);
      notify('success', 'Stopping', 'The last clips are being finished.');
    } catch (e) {
      setLiveSessions((prev) => prev.map((s) => (s.jobId === jobId ? { ...s, stopping: false } : s)));
      notify('error', 'Stop failed', e instanceof Error ? e.message : String(e));
    }
  };

  const handleDeleteClip = async (id: string) => {
    const clip = [...libraryClips, ...outputClips].find((c) => c.id === id);
    if (!window.confirm(`Delete "${clip?.title || 'this clip'}"? This cannot be undone.`)) return;
    try {
      await deleteLibraryClip(id);
      setOutputClips((prev) => prev.filter((c) => c.id !== id));
      setLibraryClips((prev) => prev.filter((c) => c.id !== id));
      notify('success', 'Clip deleted');
    } catch (e) {
      notify('error', 'Delete failed', e instanceof Error ? e.message : String(e));
    }
  };

  const handleDeleteAllClips = async () => {
    setDeletingAll(true);
    try {
      const r = await deleteAllLibraryClips();
      setOutputClips([]);
      await refreshLibrary();
      notify('success', `Deleted ${r.deleted} clips`);
    } catch (e) {
      notify('error', 'Delete failed', e instanceof Error ? e.message : String(e));
    } finally {
      setDeletingAll(false);
      setDeleteAllStep(0);
    }
  };

  const handleCreateDraftFromClip = async (clip: ClipOutput) => {
    try {
      const draft = await createReelDraft({
        clip_id: clip.id,
        ai_provider: aiProvider !== 'local' ? aiProvider : undefined,
        api_key: apiKey || undefined,
      });
      notify('success', 'Draft ready', `Check “${draft.title || clip.title}” on the Publish page.`);
    } catch (e) {
      notify('error', 'Draft not made', e instanceof Error ? e.message : String(e));
    }
  };

  const finishEdit = async (id: string, close: () => void) => {
    close();
    setCelebrate((n) => n + 1);
    await refreshLibrary();
    setOutputClips((prev) =>
      prev.map((c) => (c.id === id ? { ...c, videoUrl: c.videoUrl.split('?')[0] + `?v=${Date.now()}` } : c))
    );
  };

  const deleteDialog = useDialog(deleteAllStep > 0, () => !deletingAll && setDeleteAllStep(0));
  const runningLive = liveSessions.filter(isRunning);
  const runningVideos = videoJobs.filter(isVideoRunning);
  const hasSource = Boolean(selectedVideo || videoUrl.trim());

  const filteredLibrary = useMemo(() => {
    const q = libraryQuery.trim().toLowerCase();
    if (!q) return libraryClips;
    return libraryClips.filter(
      (c) =>
        (c.title || '').toLowerCase().includes(q) ||
        (c.transcript || '').toLowerCase().includes(q) ||
        (c.template || '').toLowerCase().includes(q)
    );
  }, [libraryClips, libraryQuery]);

  const openEditor = (c: ClipOutput, m?: 'edit' | 'studio') => (m === 'studio' ? setStudioClip(c) : setEditingClip(c));
  const running = runningLive.length + runningVideos.length;
  const reelOn = reelFormat && videoInputMode !== 'upload';

  const changeMode = (m: typeof videoInputMode) => {
    setVideoInputMode(m);
    // Only one source is ever sent, so what you see is what gets clipped.
    if (m === 'upload') setVideoUrl('');
    else setSelectedVideo(null);
  };

  const openFolder = async () => {
    try {
      await openClipsFolder();
    } catch (e) {
      notify('error', 'Could not open the folder', e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <AgentShell title="Clip">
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
            onOpenStudio={() => {
              const target = editingClip;
              setEditingClip(null);
              setStudioClip(target);
            }}
            notify={notify}
            onDone={(id) => finishEdit(id, () => setEditingClip(null))}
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
            notify={notify}
            onDone={(id) => finishEdit(id, () => setStudioClip(null))}
          />
        )}
      </AnimatePresence>

      <Tabs
        label="Clip tools"
        value={activeTab}
        onChange={setActiveTab}
        tabs={[
          { id: 'create', label: 'New clips' },
          { id: 'library', label: 'Library', count: libraryClips.length },
          { id: 'queue', label: 'Jobs and live', count: running },
          { id: 'thumbnails', label: 'Thumbnails' },
          { id: 'campaigns', label: 'Campaigns' },
        ]}
      />

      <div role="tabpanel" className="pt-6">
        {activeTab === 'create' && (
          <div className="space-y-6">
            {errorMessage && (
              <div role="alert" className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-rose-500/50 bg-rose-500/10 p-4 text-sm">
                <div className="min-w-0 flex-1 basis-64">
                  <p className="break-words font-semibold text-slate-50">{errorMessage.message}</p>
                  {errorMessage.actionable && <p className="mt-0.5 text-slate-300">{errorMessage.actionable}</p>}
                </div>
                <div className="flex gap-2">
                  {/sign in|not a bot|cookies/i.test(errorMessage.message) && (
                    <Link href="/settings#youtube-sign-in" className="btn btn-sm btn-line">Fix it in Settings</Link>
                  )}
                  <button type="button" onClick={() => setErrorMessage(null)} className="btn btn-sm btn-bare">Dismiss</button>
                </div>
              </div>
            )}

            {running > 0 && (
              <Panel
                id="running"
                title={`${running} running`}
                actions={<button type="button" onClick={() => setActiveTab('queue')} className="btn btn-sm btn-line">See all jobs</button>}
              >
                <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                  {runningLive.map((s) => (
                    <div key={s.jobId} className="flex items-center justify-between gap-3 rounded-lg border border-slate-700 p-3">
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedLiveId(s.jobId);
                          setQueueSubTab('live');
                          setActiveTab('queue');
                        }}
                        className="min-w-0 flex-1 cursor-pointer text-left"
                      >
                        <span className="block truncate text-sm font-semibold text-slate-50">{s.title || s.url}</span>
                        <span className="block truncate text-xs text-slate-400">
                          Live, {s.clips.length} {s.clips.length === 1 ? 'clip' : 'clips'} so far. {s.stage}
                        </span>
                      </button>
                      <button type="button" onClick={() => void handleStopLive(s.jobId)} disabled={s.stopping} className="btn btn-sm btn-stop">
                        {s.stopping ? 'Stopping' : 'Stop'}
                      </button>
                    </div>
                  ))}
                  {runningVideos.map((v) => (
                    <VideoJobCard
                      key={v.jobId}
                      v={v}
                      compact
                      onCancel={handleCancelVideo}
                      onOpen={() => {
                        setSelectedVideoId(v.jobId);
                        setQueueSubTab('videos');
                        setActiveTab('queue');
                      }}
                    />
                  ))}
                </div>
              </Panel>
            )}

            {outputClips.length > 0 && (
              <Panel
                id="fresh"
                title="Just made"
                actions={<button type="button" onClick={() => setOutputClips([])} className="btn btn-sm btn-bare">Hide</button>}
              >
                <ClipGallery clips={outputClips} onDeleteClip={handleDeleteClip} onEditClip={openEditor} onCreateDraft={handleCreateDraftFromClip} />
              </Panel>
            )}

            <Panel id="source" title="What do you want to clip?">
              <div className="space-y-5">
                <Choice
                  label="Kind of video"
                  value={videoInputMode}
                  onChange={changeMode}
                  options={[
                    { id: 'link', label: 'Link or live stream' },
                    { id: 'vod', label: 'Part of a past stream' },
                    { id: 'upload', label: 'File on this computer' },
                  ]}
                />

                {activeCampaign && (
                  <div className="flex items-center gap-3 rounded-lg bg-amber-500/10 px-4 py-3">
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-slate-50">Campaign: {activeCampaign.title}</p>
                      <p className="text-xs text-slate-300">{rulesSummary(activeCampaign.rules).join(', ') || 'This campaign has no rules.'}</p>
                    </div>
                    <button type="button" onClick={() => setActiveCampaign(null)} className="btn btn-sm btn-bare">Stop using it</button>
                  </div>
                )}

                {videoInputMode !== 'upload' ? (
                  <>
                    <label className="block">
                      <span className="mb-1 block text-xs font-semibold text-slate-300">YouTube, Twitch or Kick link</span>
                      <input
                        type="url"
                        value={videoUrl}
                        onChange={(e) => setVideoUrl(e.target.value)}
                        onKeyDown={(e) => e.key === 'Enter' && void handleProcess()}
                        placeholder="https://"
                        className="field min-h-12 text-base"
                      />
                    </label>
                    {videoInputMode === 'vod' && (
                      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                        <label className="block">
                          <span className="mb-1 block text-xs font-semibold text-slate-300">Start at</span>
                          <input type="text" value={vodStart} onChange={(e) => setVodStart(e.target.value)} placeholder="1:05:30" className="field tabular-nums" />
                        </label>
                        <label className="block">
                          <span className="mb-1 block text-xs font-semibold text-slate-300">Stop at (empty means the end)</span>
                          <input type="text" value={vodEnd} onChange={(e) => setVodEnd(e.target.value)} placeholder="1:45:00" className="field tabular-nums" />
                        </label>
                      </div>
                    )}
                    <div className="grid grid-cols-1 gap-x-8 sm:grid-cols-2">
                      <Switch label="Reel format" hint="10 to 25 seconds, webcam on top, big captions and a hook text." checked={reelFormat} onChange={setReelFormat} />
                      {videoInputMode === 'link' ? (
                        <Switch label="Clip my loud reactions" hint="On live streams: shouts and laughs, even when the chat is quiet." checked={liveReactions} onChange={setLiveReactions} />
                      ) : (
                        <Switch label="Use the chat replay" hint="YouTube only: clips the moments chat reacted to." checked={vodChat} onChange={setVodChat} />
                      )}
                    </div>
                  </>
                ) : selectedVideo ? (
                  <div className="flex items-center gap-3 rounded-lg border border-slate-700 px-4 py-3">
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-slate-50">{selectedVideo.fileName}</p>
                      {selectedVideo.fileSize ? <p className="text-xs text-slate-400">{Math.max(1, Math.round(selectedVideo.fileSize / 1048576))} MB</p> : null}
                    </div>
                    <button type="button" onClick={() => setSelectedVideo(null)} className="btn btn-sm btn-bare">Choose another</button>
                  </div>
                ) : (
                  <div className="space-y-4">
                    <input
                      ref={fileInputRef}
                      type="file"
                      accept="video/*,.mp4,.mov,.mkv,.webm"
                      aria-label="Video file"
                      className="hidden"
                      onChange={(e) => {
                        if (e.target.files?.[0]) void handleFileUpload(e.target.files[0]);
                      }}
                    />
                    <button
                      type="button"
                      disabled={uploadProgress !== null}
                      onClick={() => fileInputRef.current?.click()}
                      onDragOver={(e) => {
                        e.preventDefault();
                        setIsDragging(true);
                      }}
                      onDragLeave={() => setIsDragging(false)}
                      onDrop={(e) => {
                        e.preventDefault();
                        setIsDragging(false);
                        if (e.dataTransfer.files?.[0]) void handleFileUpload(e.dataTransfer.files[0]);
                      }}
                      className={`block w-full cursor-pointer rounded-lg border-2 border-dashed px-6 py-10 text-center ${isDragging ? 'border-[var(--sign)] bg-[var(--sign)]/10' : 'border-slate-700 hover:border-slate-500'}`}
                    >
                      <span className="block text-base font-semibold text-slate-50">
                        {uploadProgress !== null ? `Copying the video, ${uploadProgress}%` : 'Choose a video or drop it here'}
                      </span>
                      <span className="mt-1 block text-sm text-slate-400">MP4, MOV, MKV or WebM</span>
                    </button>
                    <form
                      className="flex flex-wrap items-end gap-2"
                      onSubmit={(e) => {
                        e.preventDefault();
                        void handleRegisterLocalPath();
                      }}
                    >
                      <label className="block min-w-60 flex-1">
                        <span className="mb-1 block text-xs font-semibold text-slate-300">Or paste its path (quicker for big files)</span>
                        <input type="text" value={localPathInput} onChange={(e) => setLocalPathInput(e.target.value)} placeholder="C:\Videos\stream.mp4" className="field" />
                      </label>
                      <button type="submit" disabled={isRegisteringPath || !localPathInput.trim()} className="btn btn-line">
                        {isRegisteringPath ? 'Checking' : 'Use this file'}
                      </button>
                    </form>
                  </div>
                )}

                <MomentsInput value={moments} onChange={setMoments} isLink={videoInputMode !== 'upload'} />
              </div>
            </Panel>

            <Panel id="look" title="How should the clips look?">
              <LookOptions locked={reelOn} onUnlock={() => setReelFormat(false)} />
            </Panel>

            <div className="sticky bottom-20 z-20 md:bottom-4">
              <div className="panel flex items-center justify-between gap-3 rounded-xl border px-4 py-3 shadow-xl sm:px-5 sm:py-4">
                <p className="min-w-0 flex-1 truncate text-sm text-slate-300">
                  {hasSource ? (
                    <>
                      <strong className="text-slate-50">{settings.clipCount} {settings.clipCount === 1 ? 'clip' : 'clips'}</strong> from {selectedVideo?.fileName || videoUrl.trim()}
                    </>
                  ) : (
                    'Add a link or a file to start.'
                  )}
                </p>
                <button type="button" disabled={!hasSource || isProcessing} onClick={() => void handleProcess()} className="btn btn-main min-h-12 shrink-0 px-6 text-base">
                  {isProcessing && <Spinner />}
                  {isProcessing ? 'Starting' : 'Make clips'}
                </button>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'library' && (
          <div className="space-y-5">
            <div className="flex flex-wrap items-center gap-2">
              <label className="block min-w-56 flex-1 sm:max-w-sm">
                <span className="sr-only">Search your clips</span>
                <input type="search" value={libraryQuery} onChange={(e) => setLibraryQuery(e.target.value)} placeholder="Search titles and words" className="field" />
              </label>
              <button type="button" onClick={() => void openFolder()} title={libraryFolder || undefined} className="btn btn-line">Open folder</button>
              <a href={`${BACKEND_URL}/api/library/export.csv`} download className="btn btn-line">Download post log</a>
              {libraryClips.length > 0 && (
                <button type="button" onClick={() => setDeleteAllStep(1)} className="btn btn-bare hover:text-rose-400!">Delete all clips</button>
              )}
            </div>

            {libraryError && <ErrorNote title="Could not load your clips" message={libraryError} onRetry={() => void refreshLibrary()} />}
            {libraryLoading ? (
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
                {[0, 1, 2, 3, 4].map((n) => <Skeleton key={n} className="aspect-[9/16]" label="Loading clips" />)}
              </div>
            ) : libraryClips.length && !filteredLibrary.length ? (
              <EmptyNote title={`No clip matches “${libraryQuery.trim()}”`} action={<button type="button" onClick={() => setLibraryQuery('')} className="btn btn-sm btn-line">Clear search</button>} />
            ) : libraryClips.length ? (
              <ClipGallery clips={filteredLibrary} onDeleteClip={handleDeleteClip} onEditClip={openEditor} onCreateDraft={handleCreateDraftFromClip} />
            ) : (
              !libraryError && (
                <EmptyNote title="No clips yet" action={<button type="button" onClick={() => setActiveTab('create')} className="btn btn-sm btn-main">Make clips</button>}>
                  Every clip you make is kept here until you delete it.
                </EmptyNote>
              )
            )}

            {deleteAllStep > 0 && (
              <div className="fixed inset-0 z-[90] flex items-center justify-center bg-black/75 p-4" onClick={() => !deletingAll && setDeleteAllStep(0)}>
                <div
                  ref={deleteDialog}
                  role="alertdialog"
                  aria-modal="true"
                  aria-labelledby="delete-all-title"
                  aria-describedby="delete-all-text"
                  onClick={(e) => e.stopPropagation()}
                  className="panel w-full max-w-md rounded-xl border p-6"
                >
                  <h2 id="delete-all-title" className="sign-type text-xl text-slate-50">
                    {deleteAllStep === 1 ? `Delete all ${libraryClips.length} clips?` : 'Are you sure?'}
                  </h2>
                  <p id="delete-all-text" className="mt-2 text-sm text-slate-300">
                    {deleteAllStep === 1
                      ? 'This removes the video files from your computer. Full stream recordings and clips of a running live stream stay.'
                      : 'The clips are gone for good. You cannot undo this.'}
                  </p>
                  <div className="mt-6 flex justify-end gap-2">
                    <button type="button" disabled={deletingAll} onClick={() => setDeleteAllStep(0)} className="btn btn-line">Keep them</button>
                    <button type="button" disabled={deletingAll} onClick={() => (deleteAllStep === 1 ? setDeleteAllStep(2) : void handleDeleteAllClips())} className="btn btn-stop">
                      {deletingAll && <Spinner />}
                      {deleteAllStep === 1 ? 'Continue' : 'Delete all clips'}
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>
        )}

        {activeTab === 'queue' && (
          <div className="space-y-5">
            <Choice
              label="Kind of job"
              value={queueSubTab}
              onChange={(id) => {
                setQueueSubTab(id);
                setSelectedVideoId(null);
                setSelectedLiveId(null);
              }}
              options={[
                { id: 'videos', label: runningVideos.length ? `Videos (${runningVideos.length} running)` : 'Videos' },
                { id: 'live', label: runningLive.length ? `Live streams (${runningLive.length} on air)` : 'Live streams' },
              ]}
            />
            {jobsError && <ErrorNote title="Could not load the jobs" message={jobsError} />}
            {queueSubTab === 'videos' ? (
              <VideoJobs
                videos={videoJobs}
                selectedId={selectedVideoId}
                onSelect={setSelectedVideoId}
                libraryClips={libraryClips}
                onDeleteClip={handleDeleteClip}
                onEditClip={openEditor}
                onNewVideo={() => setActiveTab('create')}
                onCancel={handleCancelVideo}
                onClearFinished={() =>
                  setVideoJobs((prev) =>
                    prev.filter((v) => {
                      if (isVideoRunning(v)) return true;
                      hiddenVideosRef.current.add(v.jobId);
                      return false;
                    })
                  )
                }
              />
            ) : (
              <LiveStreams
                sessions={liveSessions}
                selectedId={selectedLiveId}
                onSelect={setSelectedLiveId}
                onStop={handleStopLive}
                libraryClips={libraryClips}
                onDeleteClip={handleDeleteClip}
                onEditClip={openEditor}
                onNewStream={() => setActiveTab('create')}
                apiBase={BACKEND_URL}
                onLibraryChanged={refreshLibrary}
                notify={notify}
                footer={
                  <CompletedSessions
                    apiBase={BACKEND_URL}
                    libraryClips={libraryClips}
                    refreshKey={liveSessions.filter((s) => !isRunning(s)).length}
                    onDeleteClip={handleDeleteClip}
                    onEditClip={openEditor}
                    onLibraryChanged={refreshLibrary}
                    notify={notify}
                  />
                }
              />
            )}
          </div>
        )}

        {activeTab === 'thumbnails' && (
          <ThumbnailStudio aiProvider={aiProvider} apiKey={apiKey} onOpenSettings={() => router.push('/settings#ai')} notify={notify} />
        )}

        {activeTab === 'campaigns' && (
          <Campaigns
            apiBase={BACKEND_URL}
            activeId={activeCampaign?.id || null}
            onUse={(c, sourceUrl, momentsText) => {
              setActiveCampaign(c);
              if (sourceUrl) {
                changeMode('link');
                setVideoUrl(sourceUrl);
              }
              if (momentsText) setMoments((m) => ({ ...m, text: momentsText }));
              setActiveTab('create');
              notify('success', 'Campaign chosen', c.title);
            }}
            notify={notify}
          />
        )}
      </div>
    </AgentShell>
  );
}
