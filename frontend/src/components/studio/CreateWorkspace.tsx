'use client';

import React, { useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  Activity,
  AlertCircle,
  Check,
  Clock,
  FileText,
  FileVideo,
  FolderOpen,
  Globe,
  History,
  Image as ImageIcon,
  Layers,
  Link2,
  Megaphone,
  Music,
  Play,
  RefreshCw,
  ScanFace,
  Scissors,
  ShieldAlert,
  Sliders,
  Sparkles,
  Terminal,
  Type,
  Upload,
  Volume2,
  X,
  Zap,
} from 'lucide-react';
import type {
  ClipOutput,
  ClipSettings as ClipSettingsType,
  JobStatus,
  SubtitleStyle,
  TemplateCategory,
  TemplateType,
} from '@/types';
import {
  SUBTITLE_FONTS,
  SUBTITLE_REGISTRY,
  TEMPLATE_REGISTRY,
  fontLabel,
} from '@/lib/registries';
import { logoPreviewUrl } from '@/lib/api';
import MomentsInput, { type MomentsValue } from '@/components/MomentsInput';
import SmoothSlider from '@/components/SmoothSlider';
import ProgressBar from '@/components/ProgressBar';
import OutputGallery from '@/components/OutputGallery';
import { Skeleton } from '@/components/ui/skeleton';
import { rulesSummary, type CampaignPick } from '@/components/Campaigns';
import { isRunning, type LiveSessionItem } from '@/components/LiveStreams';
import { VideoJobCard, isVideoRunning, type VideoJobItem } from '@/components/VideoJobs';
import {
  AUTO_LENGTH,
  BACKEND_URL,
  LENGTH_MAX,
  LENGTH_MIN,
  MAX_CLIPS,
  MUSIC_STYLES,
  TEMPLATE_CATEGORIES,
  formatClock,
  parseClock,
  type NavTab,
  type SelectedVideo,
} from './constants';

type ConfigTab = 'sizing' | 'layouts' | 'captions' | 'pro';

interface CreateWorkspaceProps {
  // Video source
  videoInputMode: 'link' | 'vod' | 'upload';
  setVideoInputMode: (m: 'link' | 'vod' | 'upload') => void;
  videoUrl: string;
  setVideoUrl: (u: string) => void;
  selectedVideo: SelectedVideo | null;
  setSelectedVideo: (v: SelectedVideo | null) => void;
  localPathInput: string;
  setLocalPathInput: (p: string) => void;
  isDragging: boolean;
  setIsDragging: (d: boolean) => void;
  uploadProgress: number | null;
  isRegisteringPath: boolean;
  fileInputRef: React.RefObject<HTMLInputElement | null>;
  onFileUpload: (file: File) => void;
  onRegisterLocalPath: () => void;

  // Stream / VOD / Reel / Moments / Campaign
  vodStart: string;
  setVodStart: (v: string) => void;
  vodEnd: string;
  setVodEnd: (v: string) => void;
  vodChat: boolean;
  setVodChat: React.Dispatch<React.SetStateAction<boolean>>;
  liveReactions: boolean;
  setLiveReactions: React.Dispatch<React.SetStateAction<boolean>>;
  reelFormat: boolean;
  setReelFormat: React.Dispatch<React.SetStateAction<boolean>>;
  moments: MomentsValue;
  setMoments: React.Dispatch<React.SetStateAction<MomentsValue>>;
  activeCampaign: CampaignPick | null;
  onClearCampaign: () => void;

  // Settings
  settings: ClipSettingsType;
  setSettings: React.Dispatch<React.SetStateAction<ClipSettingsType>>;
  templateCategory: TemplateCategory;
  setTemplateCategory: (c: TemplateCategory) => void;
  onToggleTemplate: (id: TemplateType) => void;
  onToggleSubtitleStyle: (id: SubtitleStyle | 'auto') => void;
  onSelectSubtitleStyle: (style: SubtitleStyle | 'auto') => void;
  onResetStyleColors: () => void;

  // Previews & Logos
  previewSub: string | null;
  setPreviewSub: React.Dispatch<React.SetStateAction<string | null>>;
  playingMood: string | null;
  onPlayMusicPreview: (mood: string) => void;
  onStopMusicPreview: () => void;
  logoInputRef: React.RefObject<HTMLInputElement | null>;
  logoUploading: boolean;
  logoError: string | null;
  logoPreviewFailed: boolean;
  setLogoPreviewFailed: (b: boolean) => void;
  onLogoPick: (e: React.ChangeEvent<HTMLInputElement>) => void;

  // AI & Jobs
  aiProvider: string;
  onOpenSettingsModal: () => void;
  isJobInFlight: boolean;
  activeJob: JobStatus | null;
  onCancelActiveJob: () => void;
  outputClips: ClipOutput[];
  onReset: () => void;
  onProcess: () => void;
  onDeleteClip: (id: string) => void;
  onEditClip: (clip: ClipOutput, mode?: 'edit' | 'studio') => void;
  errorMessage: { message: string; actionable?: string } | null;
  onDismissError: () => void;
  onOpenYouTubeSignIn: () => void;

  // Background Queue & Live
  liveSessions: LiveSessionItem[];
  videoJobs: VideoJobItem[];
  onStopLive: (jobId: string) => void;
  onCancelVideo: (jobId: string) => void;
  onNavigate: (tab: NavTab) => void;
  onOpenLiveSession: (jobId: string) => void;
  onOpenVideoJob: (jobId: string) => void;
}

const PROVIDER_NAMES: Record<string, string> = {
  gemini: 'Google Gemini AI',
  openai: 'OpenAI (GPT-4o)',
  anthropic: 'Claude 3.5 Haiku',
  groq: 'Groq LPU (Llama 3.3)',
  local: 'Built-in Local (Offline)',
};

export default function CreateWorkspace(props: CreateWorkspaceProps) {
  const [configTab, setConfigTab] = useState<ConfigTab>('sizing');
  const {
    videoInputMode,
    setVideoInputMode,
    videoUrl,
    setVideoUrl,
    selectedVideo,
    setSelectedVideo,
    localPathInput,
    setLocalPathInput,
    isDragging,
    setIsDragging,
    uploadProgress,
    isRegisteringPath,
    fileInputRef,
    onFileUpload,
    onRegisterLocalPath,
    vodStart,
    setVodStart,
    vodEnd,
    setVodEnd,
    vodChat,
    setVodChat,
    liveReactions,
    setLiveReactions,
    reelFormat,
    setReelFormat,
    moments,
    setMoments,
    activeCampaign,
    onClearCampaign,
    settings,
    setSettings,
    templateCategory,
    setTemplateCategory,
    onToggleTemplate,
    onToggleSubtitleStyle,
    onSelectSubtitleStyle,
    onResetStyleColors,
    previewSub,
    setPreviewSub,
    playingMood,
    onPlayMusicPreview,
    onStopMusicPreview,
    logoInputRef,
    logoUploading,
    logoError,
    logoPreviewFailed,
    setLogoPreviewFailed,
    onLogoPick,
    aiProvider,
    onOpenSettingsModal,
    isJobInFlight,
    activeJob,
    onCancelActiveJob,
    outputClips,
    onReset,
    onProcess,
    onDeleteClip,
    onEditClip,
    errorMessage,
    onDismissError,
    onOpenYouTubeSignIn,
    liveSessions,
    videoJobs,
    onStopLive,
    onCancelVideo,
    onNavigate,
    onOpenLiveSession,
    onOpenVideoJob,
  } = props;

  const runningLive = liveSessions.filter(isRunning);
  const runningVideos = videoJobs.filter(isVideoRunning);
  const hasSource = Boolean(selectedVideo || videoUrl.trim());

  const captionPreviewUrl = (style: string) => {
    const q = settings.customColors
      ? `?text_color=${encodeURIComponent(settings.textColor || '')}&highlight_color=${encodeURIComponent(settings.highlightColor || '')}`
      : '';
    return `${BACKEND_URL}/api/previews/captions/${style}${q}`;
  };

  const pickModeLabel = (picks: string[], noun: string) =>
    picks.includes('auto')
      ? `Auto · chooses best-fitting ${noun} per clip`
      : picks.length === 1
      ? `Fixed · ${picks[0].replace(/_/g, ' ')}`
      : `Smart Mix · best of ${picks.length} ${noun}s`;

  const lengthSummary = settings.useRange
    ? `${settings.minDuration ?? 15}–${settings.maxDuration ?? 60}s`
    : settings.duration === 'auto'
    ? `Auto (${AUTO_LENGTH[0]}–${AUTO_LENGTH[1]}s)`
    : `${settings.duration}s`;

  const layoutSummary = settings.templates.includes('auto')
    ? 'Smart Auto'
    : settings.templates.length === 1
    ? TEMPLATE_REGISTRY.find((t) => t.id === settings.templates[0])?.name || settings.templates[0]
    : `${settings.templates.length} layouts`;

  const captionSummary = settings.subtitleStyles.includes('auto')
    ? 'Auto style'
    : settings.subtitleStyles.length === 1
    ? SUBTITLE_REGISTRY.find((s) => s.id === settings.subtitleStyles[0])?.name || settings.subtitleStyles[0]
    : `${settings.subtitleStyles.length} styles`;

  return (
    <div className="space-y-6">
      {/* Compact Studio Header */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-md bg-indigo-500/10 border border-indigo-500/25 text-indigo-300 text-[11px] font-mono font-medium mb-2">
            <Sparkles className="w-3 h-3" />
            <span>LOCAL WHISPER + FFMPEG PIPELINE</span>
          </div>
          <h2 className="text-2xl md:text-3xl font-bold text-white tracking-tight">
            Turn long videos into <span className="text-fresh">ready-to-post Shorts</span>
          </h2>
          <p className="text-xs md:text-sm text-slate-400 mt-1 max-w-2xl">
            Drop a stream link or video file, dial in framing and captions, and render vertical 9:16 clips locally.
          </p>
        </div>

        {/* Step Status Chips */}
        <div className="flex items-center gap-2 text-xs shrink-0">
          <div
            className={`flex items-center gap-2 px-3 py-1.5 rounded-lg border ${
              hasSource
                ? 'bg-emerald-500/10 border-emerald-500/35 text-emerald-300'
                : 'bg-slate-900 border-slate-800 text-slate-300'
            }`}
          >
            <span
              className={`w-5 h-5 rounded-md font-mono font-bold text-[11px] flex items-center justify-center ${
                hasSource ? 'bg-emerald-600 text-white' : 'bg-indigo-600 text-white'
              }`}
            >
              {hasSource ? <Check className="w-3 h-3" /> : '1'}
            </span>
            <span className="font-medium">Source</span>
          </div>
          <span className="text-slate-600">→</span>
          <div
            className={`flex items-center gap-2 px-3 py-1.5 rounded-lg border ${
              hasSource
                ? 'bg-indigo-500/10 border-indigo-500/35 text-indigo-200'
                : 'bg-slate-900 border-slate-800 text-slate-500'
            }`}
          >
            <span
              className={`w-5 h-5 rounded-md font-mono font-bold text-[11px] flex items-center justify-center ${
                hasSource ? 'bg-indigo-600 text-white' : 'bg-slate-800 text-slate-400'
              }`}
            >
              2
            </span>
            <span className="font-medium">Style &amp; Render</span>
          </div>
        </div>
      </div>

      {/* Actionable Error Banner */}
      {errorMessage && (
        <motion.div
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          className="p-4 bg-rose-500/10 border border-rose-500/35 rounded-xl text-xs text-rose-200 space-y-2.5"
        >
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-center gap-2.5 font-semibold">
              <AlertCircle className="w-4 h-4 text-rose-400 shrink-0" />
              <span>{errorMessage.message}</span>
            </div>
            <div className="flex items-center gap-2.5 shrink-0">
              {/not a bot|cookies/i.test(errorMessage.message) && (
                <button
                  type="button"
                  onClick={() => {
                    onDismissError();
                    onOpenYouTubeSignIn();
                  }}
                  className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white font-semibold cursor-pointer"
                >
                  Fix it
                </button>
              )}
              <button
                type="button"
                onClick={onDismissError}
                className="text-rose-300 hover:text-white font-semibold cursor-pointer"
              >
                Dismiss
              </button>
            </div>
          </div>
          {errorMessage.actionable && (
            <div className="flex items-center gap-2 p-2.5 bg-slate-950/80 border border-rose-500/20 rounded-lg font-mono text-[11px] text-slate-200">
              <Terminal className="w-3.5 h-3.5 text-cyan-400 shrink-0" />
              <span>{errorMessage.actionable}</span>
            </div>
          )}
        </motion.div>
      )}

      {/* Active Background Streams & Videos Strip */}
      {(runningLive.length > 0 || runningVideos.length > 0) && (
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5 text-xs font-semibold text-white">
              <Activity className="w-4 h-4 text-emerald-400" />
              <span>
                Active Jobs ({runningLive.length + runningVideos.length})
              </span>
              <span className="text-[11px] font-normal text-slate-400 hidden sm:inline">
                Running in background — feel free to queue another video
              </span>
            </div>
            <button
              type="button"
              onClick={() => onNavigate('queue')}
              className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-200 cursor-pointer"
            >
              Open Live &amp; Queue
            </button>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            {runningLive.map((s) => (
              <div
                key={s.jobId}
                className="flex items-center justify-between gap-3 bg-slate-950/70 border border-slate-800 rounded-lg p-3"
              >
                <button
                  type="button"
                  onClick={() => onOpenLiveSession(s.jobId)}
                  className="min-w-0 text-left space-y-0.5 cursor-pointer flex-1"
                >
                  <p className="text-xs font-semibold text-white truncate flex items-center gap-1.5">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse shrink-0" />
                    <span className="truncate">{s.title || s.url}</span>
                  </p>
                  <p className="text-[11px] text-slate-400 truncate">
                    {s.stage} · {s.clips.length} clip{s.clips.length === 1 ? '' : 's'}
                  </p>
                </button>
                <button
                  type="button"
                  onClick={() => onStopLive(s.jobId)}
                  disabled={s.stopping}
                  className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-[11px] font-semibold cursor-pointer shrink-0"
                >
                  {s.stopping ? 'Stopping...' : 'Stop'}
                </button>
              </div>
            ))}

            {runningVideos.map((v) => (
              <VideoJobCard
                key={v.jobId}
                v={v}
                compact
                onCancel={onCancelVideo}
                onOpen={() => onOpenVideoJob(v.jobId)}
              />
            ))}
          </div>
        </div>
      )}

      {/* Active Inline Progress (when present) */}
      {activeJob && (
        <div className="space-y-4">
          <ProgressBar
            job={activeJob}
            onRetry={onProcess}
            onCancel={onCancelActiveJob}
          />
          {activeJob.status !== 'completed' && activeJob.status !== 'failed' && activeJob.status !== 'live_recording' && (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {Array.from({ length: Math.min(settings.clipCount, 3) }).map((_, i) => (
                <div key={i} className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
                  <Skeleton className="aspect-[9/16] w-full rounded-lg" />
                  <Skeleton className="h-3.5 w-3/4 rounded-md" />
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Newly Generated Output Gallery */}
      {outputClips.length > 0 && (
        <OutputGallery
          clips={outputClips}
          onReset={onReset}
          onDeleteClip={onDeleteClip}
          onEditClip={onEditClip}
        />
      )}

      {/* Two-Column Pro Studio Workspace */}
      {(!activeJob || activeJob.status === 'completed' || activeJob.status === 'failed') && (
        <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_350px] gap-6 items-start">
          {/* LEFT: Source + Tabbed Configurator */}
          <div className="space-y-6 min-w-0">
            {/* 1. Source Card */}
            <section className="bg-slate-900 border border-slate-800 rounded-xl p-5 md:p-6 space-y-5">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div>
                  <h3 className="text-sm font-bold text-white flex items-center gap-2">
                    <span className="w-5 h-5 rounded-md bg-indigo-600/20 text-indigo-400 font-mono text-[11px] flex items-center justify-center border border-indigo-500/30">
                      1
                    </span>
                    <span>Video Source</span>
                  </h3>
                  <p className="text-xs text-slate-400 mt-0.5">
                    YouTube, Twitch, Kick link, past stream timestamp, or local video file.
                  </p>
                </div>

                {/* 3-Way Source Switcher */}
                <div className="grid grid-cols-3 gap-1 p-1 bg-slate-950 rounded-lg border border-slate-800 self-start sm:self-auto">
                  {(
                    [
                      { id: 'link', label: 'Link / Live', icon: Link2 },
                      { id: 'vod', label: 'Past Stream', icon: History },
                      { id: 'upload', label: 'Local File', icon: Upload },
                    ] as const
                  ).map((m) => {
                    const Icon = m.icon;
                    const active = videoInputMode === m.id;
                    return (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => {
                          setVideoInputMode(m.id);
                          if (m.id === 'vod' && selectedVideo) setSelectedVideo(null);
                        }}
                        className={`flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold transition cursor-pointer ${
                          active
                            ? 'bg-indigo-600 text-white shadow-sm'
                            : 'text-slate-400 hover:text-white'
                        }`}
                      >
                        <Icon className="w-3.5 h-3.5" />
                        <span>{m.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Active Campaign Strip */}
              {activeCampaign ? (
                <div className="flex flex-wrap items-center gap-3 p-3 rounded-lg border border-amber-500/35 bg-amber-500/10">
                  <Megaphone className="w-4 h-4 text-amber-400 shrink-0" />
                  <div className="min-w-0 flex-1">
                    <p className="text-xs font-semibold text-amber-100 truncate">
                      Campaign: {activeCampaign.title} <span className="font-normal text-amber-300">({activeCampaign.source_name})</span>
                    </p>
                    <p className="text-[11px] text-amber-200/80 truncate">
                      {rulesSummary(activeCampaign.rules).join(' · ') || 'No length or hashtag rules'}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => onNavigate('campaigns')}
                    className="text-xs font-semibold text-amber-300 hover:text-white cursor-pointer"
                  >
                    Change
                  </button>
                  <button
                    type="button"
                    onClick={onClearCampaign}
                    className="p-1 rounded-md text-amber-300 hover:text-white hover:bg-amber-500/20 cursor-pointer"
                    aria-label="Clear campaign"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => onNavigate('campaigns')}
                  className="inline-flex items-center gap-1.5 text-[11px] text-slate-400 hover:text-amber-300 cursor-pointer"
                >
                  <Megaphone className="w-3.5 h-3.5" />
                  <span>Clipping for a paid campaign? Attach rules from Campaigns →</span>
                </button>
              )}

              {/* Link / VOD Mode */}
              {(videoInputMode === 'link' || videoInputMode === 'vod') && (
                <div className="space-y-4">
                  <div className="relative flex items-center">
                    <Globe className="w-4 h-4 text-indigo-400 absolute left-3.5 pointer-events-none" />
                    <input
                      type="url"
                      value={videoUrl}
                      onChange={(e) => {
                        setVideoUrl(e.target.value);
                        if (selectedVideo) setSelectedVideo(null);
                      }}
                      placeholder={
                        videoInputMode === 'vod'
                          ? 'Paste past stream URL (YouTube, Twitch, Kick)...'
                          : 'Paste YouTube, Twitch, or Kick video / live stream URL...'
                      }
                      className="w-full bg-slate-950 border border-slate-800 focus:border-indigo-500 rounded-lg pl-10 pr-10 py-3 text-xs text-white placeholder:text-slate-500"
                    />
                    {videoUrl.trim() && (
                      <button
                        type="button"
                        onClick={() => setVideoUrl('')}
                        className="absolute right-2.5 p-1 text-slate-400 hover:text-white hover:bg-slate-800 rounded-md cursor-pointer"
                        title="Clear URL"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>

                  {/* Link Quick Options */}
                  <div className={`grid grid-cols-1 ${videoInputMode === 'link' ? 'sm:grid-cols-2' : ''} gap-3`}>
                    {videoInputMode === 'link' && (
                      <button
                        type="button"
                        onClick={() => setLiveReactions((v) => !v)}
                        className={`flex items-center justify-between gap-3 p-3.5 rounded-lg border text-left transition cursor-pointer ${
                          liveReactions
                            ? 'bg-indigo-500/10 border-indigo-500/40'
                            : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                        }`}
                      >
                        <span className="min-w-0">
                          <span className="block text-xs font-semibold text-white">Live: clip streamer reactions</span>
                          <span className="block text-[11px] text-slate-400 truncate">
                            Catches shouts &amp; laughs even when chat is quiet
                          </span>
                        </span>
                        <span className={`relative w-9 h-5 rounded-full transition shrink-0 ${liveReactions ? 'bg-indigo-600' : 'bg-slate-700'}`}>
                          <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white shadow transition-all ${liveReactions ? 'left-[18px]' : 'left-[2px]'}`} />
                        </span>
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => setReelFormat((v) => !v)}
                      className={`flex items-center justify-between gap-3 p-3.5 rounded-lg border text-left transition cursor-pointer ${
                        reelFormat
                          ? 'bg-indigo-500/10 border-indigo-500/40'
                          : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                      }`}
                    >
                      <span className="min-w-0">
                        <span className="block text-xs font-semibold text-white">Reel format preset</span>
                        <span className="block text-[11px] text-slate-400 truncate">
                          10–25s split-screen, hook title, punch-in &amp; tags
                        </span>
                      </span>
                      <span className={`relative w-9 h-5 rounded-full transition shrink-0 ${reelFormat ? 'bg-indigo-600' : 'bg-slate-700'}`}>
                        <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white shadow transition-all ${reelFormat ? 'left-[18px]' : 'left-[2px]'}`} />
                      </span>
                    </button>
                  </div>

                  {/* Past Stream Time Window */}
                  {videoInputMode === 'vod' && (() => {
                    const from = parseClock(vodStart);
                    const to = parseClock(vodEnd);
                    const bad = Number.isNaN(from) || Number.isNaN(to);
                    const tooShort = !bad && from !== null && to !== null && to <= from + 10;
                    const isYouTube = /(youtube\.com|youtu\.be)/i.test(videoUrl);
                    return (
                      <div className="p-4 bg-slate-950/70 border border-slate-800 rounded-lg space-y-3">
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                          <label className="space-y-1 block">
                            <span className="text-[11px] font-semibold text-slate-300 flex items-center gap-1.5">
                              <Clock className="w-3.5 h-3.5 text-indigo-400" /> Start at
                            </span>
                            <input
                              type="text"
                              inputMode="numeric"
                              value={vodStart}
                              onChange={(e) => setVodStart(e.target.value)}
                              placeholder="0:00:00"
                              className="w-full bg-slate-900 border border-slate-800 focus:border-indigo-500 rounded-lg px-3 py-2 text-xs font-mono text-white placeholder:text-slate-500"
                            />
                          </label>
                          <label className="space-y-1 block">
                            <span className="text-[11px] font-semibold text-slate-300 flex items-center gap-1.5">
                              <Clock className="w-3.5 h-3.5 text-indigo-400" /> Stop at <span className="text-slate-500 font-normal">(optional)</span>
                            </span>
                            <input
                              type="text"
                              inputMode="numeric"
                              value={vodEnd}
                              onChange={(e) => setVodEnd(e.target.value)}
                              placeholder="to the end"
                              className="w-full bg-slate-900 border border-slate-800 focus:border-indigo-500 rounded-lg px-3 py-2 text-xs font-mono text-white placeholder:text-slate-500"
                            />
                          </label>
                        </div>
                        <p className={`text-[11px] ${bad || tooShort ? 'text-rose-400' : 'text-slate-400'}`}>
                          {bad
                            ? 'Write times as h:mm:ss, e.g. 1:05:30.'
                            : tooShort
                            ? 'Stop at must be at least 10 seconds after Start at.'
                            : `Window: ${formatClock(from ?? 0)} to ${to !== null ? formatClock(to) : 'end'}${to !== null ? ` (${formatClock(to - (from ?? 0))})` : ''}.`}
                        </p>
                        <button
                          type="button"
                          onClick={() => setVodChat((v) => !v)}
                          className="w-full flex items-center justify-between gap-3 text-left cursor-pointer pt-1"
                        >
                          <span className="min-w-0">
                            <span className="block text-xs font-semibold text-white">Find moments from chat replay</span>
                            <span className="block text-[11px] text-slate-400">
                              {isYouTube || !videoUrl.trim()
                                ? 'Uses chat spikes when available; falls back to audio & speech.'
                                : 'Only YouTube keeps chat replays; Twitch/Kick use speech & audio.'}
                            </span>
                          </span>
                          <span className={`relative w-9 h-5 rounded-full transition shrink-0 ${vodChat ? 'bg-indigo-600' : 'bg-slate-700'}`}>
                            <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white shadow transition-all ${vodChat ? 'left-[18px]' : 'left-[2px]'}`} />
                          </span>
                        </button>
                      </div>
                    );
                  })()}
                </div>
              )}

              {/* Upload / Local Path Mode */}
              {videoInputMode === 'upload' && (
                <div className="space-y-4">
                  {selectedVideo ? (
                    <div className="p-3.5 bg-slate-950 border border-emerald-500/35 rounded-lg flex items-center justify-between gap-3">
                      <div className="flex items-center gap-3 min-w-0">
                        <div className="w-9 h-9 rounded-lg bg-emerald-500/15 text-emerald-400 flex items-center justify-center shrink-0">
                          <FileVideo className="w-4 h-4" />
                        </div>
                        <div className="min-w-0">
                          <p className="text-xs font-semibold text-white truncate">{selectedVideo.fileName}</p>
                          <p className="text-[11px] text-slate-400 font-mono truncate">
                            {selectedVideo.filePath ||
                              (selectedVideo.fileSize ? `${(selectedVideo.fileSize / (1024 * 1024)).toFixed(1)} MB` : 'Local file')}
                          </p>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => setSelectedVideo(null)}
                        className="p-1.5 text-slate-400 hover:text-white hover:bg-slate-800 rounded-md cursor-pointer"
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
                          if (e.dataTransfer.files?.[0]) onFileUpload(e.dataTransfer.files[0]);
                        }}
                        className={`rounded-xl p-8 text-center cursor-pointer transition border border-dashed ${
                          isDragging
                            ? 'border-emerald-500 bg-emerald-500/10'
                            : 'border-slate-700 hover:border-indigo-500 bg-slate-950/60 hover:bg-indigo-500/5'
                        }`}
                      >
                        <input
                          ref={fileInputRef}
                          type="file"
                          accept="video/*,.mp4,.mov,.mkv,.webm"
                          className="hidden"
                          onChange={(e) => {
                            if (e.target.files?.[0]) onFileUpload(e.target.files[0]);
                          }}
                        />
                        <div className="w-10 h-10 rounded-lg bg-indigo-500/15 border border-indigo-500/25 text-indigo-400 flex items-center justify-center mx-auto mb-2.5">
                          <Upload className="w-5 h-5" />
                        </div>
                        <p className="text-xs font-semibold text-white">Drop a video file here or click to browse</p>
                        <p className="text-[11px] text-slate-400 mt-1">MP4, MOV, MKV, WebM · zero cloud upload</p>
                        {uploadProgress !== null && (
                          <div className="mt-4 max-w-xs mx-auto space-y-1">
                            <div className="w-full bg-slate-800 h-1.5 rounded-full overflow-hidden">
                              <div className="bg-indigo-500 h-full transition-all" style={{ width: `${uploadProgress}%` }} />
                            </div>
                            <span className="text-[11px] text-cyan-400 font-mono">Uploading {uploadProgress}%</span>
                          </div>
                        )}
                      </div>

                      <div className="flex flex-col sm:flex-row gap-2">
                        <div className="relative flex-1">
                          <FolderOpen className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                          <input
                            type="text"
                            value={localPathInput}
                            onChange={(e) => setLocalPathInput(e.target.value)}
                            placeholder="Or paste local file path (e.g. C:\Videos\stream.mp4)"
                            className="w-full bg-slate-950 border border-slate-800 focus:border-indigo-500 rounded-lg pl-9 pr-3 py-2 text-xs text-white placeholder:text-slate-500"
                          />
                        </div>
                        <button
                          type="button"
                          onClick={onRegisterLocalPath}
                          disabled={isRegisteringPath || !localPathInput.trim()}
                          className="px-4 py-2 bg-slate-800 hover:bg-indigo-600 text-white rounded-lg text-xs font-semibold transition disabled:opacity-50 cursor-pointer shrink-0"
                        >
                          {isRegisteringPath ? 'Verifying...' : 'Link Path'}
                        </button>
                      </div>
                    </>
                  )}
                </div>
              )}

              {/* Optional Clip-Worthy Moments */}
              <MomentsInput value={moments} onChange={setMoments} isLink={videoInputMode !== 'upload'} />
            </section>

            {/* 2. Tabbed Studio Style & Audio Configurator */}
            <section className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden">
              <div className="px-5 py-3.5 border-b border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <h3 className="text-sm font-bold text-white flex items-center gap-2">
                  <span className="w-5 h-5 rounded-md bg-indigo-600/20 text-indigo-400 font-mono text-[11px] flex items-center justify-center border border-indigo-500/30">
                    2
                  </span>
                  <span>Style &amp; Pipeline</span>
                </h3>

                <div className="flex flex-wrap gap-1 p-1 bg-slate-950 rounded-lg border border-slate-800">
                  {(
                    [
                      { id: 'sizing', label: 'Framing & Length', icon: Sliders },
                      { id: 'layouts', label: '9:16 Layouts', icon: Layers },
                      { id: 'captions', label: 'Captions', icon: Type },
                      { id: 'pro', label: 'Audio & Pro', icon: Music },
                    ] as const
                  ).map((t) => {
                    const Icon = t.icon;
                    const active = configTab === t.id;
                    return (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() => setConfigTab(t.id)}
                        className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-[11px] font-semibold transition cursor-pointer ${
                          active
                            ? 'bg-indigo-600 text-white'
                            : 'text-slate-400 hover:text-white'
                        }`}
                      >
                        <Icon className="w-3.5 h-3.5" />
                        <span>{t.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="p-5 md:p-6">
                {/* TAB 1: FRAMING & LENGTH */}
                {configTab === 'sizing' && (
                  <div className="space-y-6">
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                      {/* Clip Count */}
                      <div className="p-4 rounded-xl bg-slate-950/60 border border-slate-800 flex flex-col justify-between space-y-4">
                        <div className="space-y-3">
                          <div className="flex justify-between items-center text-xs">
                            <span className="font-semibold text-white flex items-center gap-2">
                              <Sliders className="w-3.5 h-3.5 text-indigo-400" />
                              Number of Clips
                            </span>
                            <span className="font-mono font-bold text-cyan-400 px-2 py-0.5 rounded-md bg-cyan-500/10 border border-cyan-500/25">
                              {settings.clipCount} {settings.clipCount === 1 ? 'Clip' : 'Clips'}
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
                        <p className="text-[11px] text-slate-400">
                          {settings.clipCount > 15
                            ? 'High count works best on 1h+ streams or podcasts.'
                            : 'Strongest moments are prioritized first.'}
                        </p>
                      </div>

                      {/* Clip Length */}
                      <div className="p-4 rounded-xl bg-slate-950/60 border border-slate-800 flex flex-col justify-between space-y-4">
                        <div className="space-y-3">
                          <div className="flex justify-between items-center text-xs">
                            <span className="font-semibold text-white flex items-center gap-2">
                              <Clock className="w-3.5 h-3.5 text-indigo-400" />
                              Clip Length
                            </span>
                            <span className="font-mono font-bold text-cyan-400 px-2 py-0.5 rounded-md bg-cyan-500/10 border border-cyan-500/25">
                              {lengthSummary}
                            </span>
                          </div>

                          <div className="grid grid-cols-3 gap-1.5 p-1 bg-slate-900 rounded-lg border border-slate-800">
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
                                  className={`py-1.5 rounded-md text-xs font-semibold transition cursor-pointer ${
                                    mode === m.id ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-white'
                                  }`}
                                >
                                  {m.label}
                                </button>
                              );
                            })}
                          </div>

                          {!settings.useRange && settings.duration !== 'auto' && (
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
                          )}

                          {!settings.useRange && settings.duration === 'auto' && (
                            <p className="text-[11px] text-slate-400 p-2.5 rounded-lg bg-slate-900 border border-slate-800">
                              Adapts naturally to each moment between {AUTO_LENGTH[0]}s and {AUTO_LENGTH[1]}s.
                            </p>
                          )}

                          {settings.useRange && (
                            <div className="space-y-3">
                              {(
                                [
                                  { key: 'minDuration', label: 'Shortest', def: 15 },
                                  { key: 'maxDuration', label: 'Longest', def: 60 },
                                ] as const
                              ).map((f) => (
                                <div key={f.key} className="space-y-1">
                                  <div className="flex justify-between text-[11px]">
                                    <span className="text-slate-300 font-medium">{f.label}</span>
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
                            </div>
                          )}
                        </div>
                        <p className="text-[11px] text-slate-400">
                          Cuts cleanly around hooks and natural sentence boundaries.
                        </p>
                      </div>
                    </div>

                    {/* Core AI Reframing & Audio Clean Toggles */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      <button
                        type="button"
                        onClick={() => setSettings({ ...settings, enableFaceTracking: !(settings.enableFaceTracking ?? true) })}
                        className={`p-4 rounded-xl border text-left transition cursor-pointer flex items-center justify-between gap-3 ${
                          settings.enableFaceTracking ?? true
                            ? 'bg-indigo-500/10 border-indigo-500/40'
                            : 'bg-slate-950/50 border-slate-800 hover:border-slate-700'
                        }`}
                      >
                        <div className="flex items-center gap-3 min-w-0">
                          <ScanFace className="w-4 h-4 text-cyan-400 shrink-0" />
                          <div className="min-w-0">
                            <span className="text-xs font-semibold text-white block">Active Face Tracking</span>
                            <span className="text-[11px] text-slate-400 block truncate">Keeps speakers centered in 9:16</span>
                          </div>
                        </div>
                        <span
                          className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded-md shrink-0 ${
                            settings.enableFaceTracking ?? true
                              ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                              : 'bg-slate-800 text-slate-400'
                          }`}
                        >
                          {settings.enableFaceTracking ?? true ? 'ON' : 'OFF'}
                        </span>
                      </button>

                      <button
                        type="button"
                        onClick={() => setSettings({ ...settings, removeSilence: !(settings.removeSilence ?? true) })}
                        className={`p-4 rounded-xl border text-left transition cursor-pointer flex items-center justify-between gap-3 ${
                          settings.removeSilence ?? true
                            ? 'bg-indigo-500/10 border-indigo-500/40'
                            : 'bg-slate-950/50 border-slate-800 hover:border-slate-700'
                        }`}
                      >
                        <div className="flex items-center gap-3 min-w-0">
                          <Scissors className="w-4 h-4 text-cyan-400 shrink-0" />
                          <div className="min-w-0">
                            <span className="text-xs font-semibold text-white block">Remove Dead Air</span>
                            <span className="text-[11px] text-slate-400 block truncate">Trims pauses &gt;0.8s and filler words</span>
                          </div>
                        </div>
                        <span
                          className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded-md shrink-0 ${
                            settings.removeSilence ?? true
                              ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                              : 'bg-slate-800 text-slate-400'
                          }`}
                        >
                          {settings.removeSilence ?? true ? 'ON' : 'OFF'}
                        </span>
                      </button>
                    </div>
                  </div>
                )}

                {/* TAB 2: 9:16 LAYOUTS */}
                {configTab === 'layouts' && (
                  <div className="space-y-4">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <p className="text-xs font-mono text-slate-400">{pickModeLabel(settings.templates, 'layout')}</p>
                      <div className="flex flex-wrap gap-1 p-1 bg-slate-950 rounded-lg border border-slate-800 self-start sm:self-auto">
                        {TEMPLATE_CATEGORIES.map((cat) => (
                          <button
                            key={cat.id}
                            type="button"
                            onClick={() => setTemplateCategory(cat.id)}
                            className={`px-2.5 py-1 rounded-md text-[11px] font-semibold cursor-pointer ${
                              templateCategory === cat.id ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-white'
                            }`}
                          >
                            {cat.label}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 max-h-[480px] overflow-y-auto pr-1">
                      {TEMPLATE_REGISTRY.filter((t) => templateCategory === 'all' || t.category === templateCategory).map((tmpl) => {
                        const isSelected = settings.templates.includes(tmpl.id);
                        const inMix = isSelected && settings.templates.length > 1;
                        return (
                          <button
                            key={tmpl.id}
                            type="button"
                            onClick={() => onToggleTemplate(tmpl.id)}
                            className={`lift text-left rounded-xl border overflow-hidden cursor-pointer flex flex-col justify-between ${
                              isSelected
                                ? 'bg-indigo-500/10 border-indigo-500 ring-1 ring-indigo-500/35'
                                : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                            }`}
                          >
                            <div className="p-3 pb-0">
                              <div className="w-full h-28 rounded-lg overflow-hidden border border-slate-800 relative">
                                {tmpl.preview}
                              </div>
                            </div>
                            <div className="p-3.5 space-y-1.5">
                              <div className="flex items-center justify-between gap-2">
                                <span className="text-xs font-bold text-white truncate">{tmpl.name}</span>
                                <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 shrink-0">
                                  {tmpl.tag}
                                </span>
                              </div>
                              <p className="text-[11px] text-slate-400 line-clamp-2">{tmpl.desc}</p>
                              <div className="pt-1 flex items-center justify-between">
                                <span
                                  className={`text-[10px] font-mono px-2 py-0.5 rounded font-semibold ${
                                    isSelected ? 'bg-indigo-600 text-white' : 'bg-slate-800 text-slate-400'
                                  }`}
                                >
                                  {isSelected ? (inMix ? 'In mix' : tmpl.id === 'auto' ? 'Auto' : 'Selected') : 'Select'}
                                </span>
                                {isSelected && <Check className="w-3.5 h-3.5 text-cyan-400" />}
                              </div>
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* TAB 3: CAPTIONS & COLORS */}
                {configTab === 'captions' && (
                  <div className="space-y-4">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <p className="text-xs font-mono text-slate-400">{pickModeLabel(settings.subtitleStyles, 'caption style')}</p>
                      <select
                        value={
                          settings.subtitleStyles.includes('auto')
                            ? 'auto'
                            : settings.subtitleStyles.length > 1
                            ? 'mix'
                            : settings.subtitleStyle
                        }
                        onChange={(e) => e.target.value !== 'mix' && onSelectSubtitleStyle(e.target.value as SubtitleStyle | 'auto')}
                        className="text-xs bg-slate-950 border border-slate-800 rounded-lg px-3 py-1.5 text-slate-200 focus:border-indigo-500 cursor-pointer"
                      >
                        <option value="auto">Auto (best per clip)</option>
                        {settings.subtitleStyles.length > 1 && (
                          <option value="mix" disabled>
                            Mix of {settings.subtitleStyles.length} styles
                          </option>
                        )}
                        {SUBTITLE_REGISTRY.map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.name} ({s.badge})
                          </option>
                        ))}
                      </select>
                    </div>

                    {/* Language + Color Pickers */}
                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                      <div className="p-3.5 rounded-xl bg-slate-950/60 border border-slate-800 flex items-center justify-between gap-3">
                        <div>
                          <span className="text-xs font-semibold text-white block">Caption language</span>
                          <span className="text-[11px] text-slate-400">English or Hinglish (Latin script)</span>
                        </div>
                        <div className="flex gap-1.5">
                          {(['auto', 'english', 'hinglish'] as const).map((id) => (
                            <button
                              key={id}
                              type="button"
                              onClick={() => setSettings({ ...settings, captionLanguage: id })}
                              className={`px-2.5 py-1 rounded-md text-[11px] font-semibold capitalize border cursor-pointer ${
                                (settings.captionLanguage ?? 'auto') === id
                                  ? 'bg-indigo-600 text-white border-indigo-500'
                                  : 'bg-slate-900 border-slate-800 text-slate-400 hover:text-white'
                              }`}
                            >
                              {id}
                            </button>
                          ))}
                        </div>
                      </div>

                      <div className="p-3.5 rounded-xl bg-slate-950/60 border border-slate-800 flex flex-wrap items-center justify-between gap-3">
                        <div className="flex items-center gap-4">
                          <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                            <span>Text</span>
                            <span
                              className="w-6 h-6 rounded-md border border-slate-600 overflow-hidden relative"
                              style={{ backgroundColor: settings.textColor || '#FFFFFF' }}
                            >
                              <input
                                type="color"
                                value={settings.textColor || '#FFFFFF'}
                                onChange={(e) => setSettings({ ...settings, textColor: e.target.value, customColors: true })}
                                className="opacity-0 absolute inset-0 w-full h-full cursor-pointer"
                              />
                            </span>
                          </label>
                          <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                            <span>Highlight</span>
                            <span
                              className="w-6 h-6 rounded-md border border-slate-600 overflow-hidden relative"
                              style={{ backgroundColor: settings.highlightColor || '#FFE600' }}
                            >
                              <input
                                type="color"
                                value={settings.highlightColor || '#FFE600'}
                                onChange={(e) => setSettings({ ...settings, highlightColor: e.target.value, customColors: true })}
                                className="opacity-0 absolute inset-0 w-full h-full cursor-pointer"
                              />
                            </span>
                          </label>
                        </div>

                        <div className="flex items-center gap-1.5">
                          {settings.customColors && (
                            <button
                              type="button"
                              onClick={onResetStyleColors}
                              className="text-[11px] font-mono text-slate-400 hover:text-white underline mr-1 cursor-pointer"
                            >
                              Reset
                            </button>
                          )}
                          {['#2E7D32', '#C69C6D', '#FFFF00', '#F5E9DA', '#3E2723'].map((hex) => (
                            <button
                              key={hex}
                              type="button"
                              onClick={() => setSettings({ ...settings, highlightColor: hex, customColors: true })}
                              className="w-4 h-4 rounded border border-slate-700 hover:scale-110 cursor-pointer"
                              style={{ backgroundColor: hex }}
                              title={`Highlight ${hex}`}
                            />
                          ))}
                        </div>
                      </div>
                    </div>

                    {/* Subtitle Cards */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5 max-h-[440px] overflow-y-auto pr-1">
                      <button
                        type="button"
                        onClick={() => onToggleSubtitleStyle('auto')}
                        className={`lift text-left p-3.5 rounded-xl border cursor-pointer flex flex-col justify-between ${
                          settings.subtitleStyles.includes('auto')
                            ? 'bg-emerald-500/10 border-emerald-500 ring-1 ring-emerald-500/35'
                            : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                        }`}
                      >
                        <div className="space-y-2">
                          <span className="text-xs font-bold text-white block">Auto</span>
                          <div className="h-20 rounded-lg bg-slate-950 border border-slate-800 flex items-center justify-center text-[11px] font-mono text-slate-400">
                            best per clip
                          </div>
                          <p className="text-[11px] text-slate-400 leading-snug">Matches energy &amp; layout automatically.</p>
                        </div>
                        <div className="pt-2.5 flex items-center justify-between">
                          <span className={`text-[10px] font-mono px-2 py-0.5 rounded font-semibold ${settings.subtitleStyles.includes('auto') ? 'bg-emerald-600 text-white' : 'bg-slate-800 text-slate-300'}`}>
                            {settings.subtitleStyles.includes('auto') ? 'Auto' : 'Use Auto'}
                          </span>
                          {settings.subtitleStyles.includes('auto') && <Check className="w-3.5 h-3.5 text-emerald-400" />}
                        </div>
                      </button>

                      {SUBTITLE_REGISTRY.map((sub) => {
                        const isSelected = settings.subtitleStyles.includes(sub.id);
                        const inMix = isSelected && settings.subtitleStyles.length > 1;
                        return (
                          <div
                            key={sub.id}
                            onClick={() => {
                              onToggleSubtitleStyle(sub.id as SubtitleStyle);
                              setPreviewSub(sub.id);
                            }}
                            onMouseEnter={() => setPreviewSub(sub.id)}
                            onMouseLeave={() => setPreviewSub((cur) => (cur === sub.id ? null : cur))}
                            className={`lift p-3.5 rounded-xl border cursor-pointer flex flex-col justify-between ${
                              isSelected
                                ? 'bg-emerald-500/10 border-emerald-500 ring-1 ring-emerald-500/35'
                                : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                            }`}
                          >
                            <div className="space-y-2">
                              <div className="flex items-center justify-between gap-1.5">
                                <span className="text-xs font-bold text-white truncate">{sub.name}</span>
                                <span className="text-[9px] font-mono uppercase px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 shrink-0">
                                  {sub.badge}
                                </span>
                              </div>
                              <div className="relative h-20 rounded-lg bg-slate-950 border border-slate-800 flex items-center justify-center overflow-hidden">
                                <div className="p-2 [&_*]:[font-family:inherit]" style={{ fontFamily: SUBTITLE_FONTS[sub.id] }}>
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
                                      transition={{ duration: 0.18 }}
                                      className="absolute inset-0 w-full h-full object-cover"
                                      style={{ objectPosition: '50% 69%' }}
                                    />
                                  )}
                                </AnimatePresence>
                                {previewSub !== sub.id && (
                                  <span className="absolute bottom-1 right-1.5 flex items-center gap-0.5 text-[9px] text-slate-500">
                                    <Play className="w-2.5 h-2.5" /> Preview
                                  </span>
                                )}
                              </div>
                              <p className="text-[10px] font-mono text-slate-500 truncate">{fontLabel(sub.id)}</p>
                            </div>
                            <div className="pt-2.5 flex items-center justify-between">
                              <span
                                className={`text-[10px] font-mono px-2 py-0.5 rounded font-semibold ${
                                  isSelected ? 'bg-emerald-600 text-white' : 'bg-slate-800 text-slate-400'
                                }`}
                              >
                                {isSelected ? (inMix ? 'In mix' : 'Selected') : 'Add'}
                              </span>
                              {isSelected && <Check className="w-3.5 h-3.5 text-emerald-400" />}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* TAB 4: AUDIO & PRO */}
                {configTab === 'pro' && (
                  <div className="space-y-5">
                    {/* Hook & CTA */}
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      <label className="space-y-1.5 block">
                        <span className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                          <Sparkles className="w-3.5 h-3.5 text-amber-400" /> Hook Title Overlay
                        </span>
                        <input
                          type="text"
                          value={settings.hookTitle || ''}
                          onChange={(e) => setSettings({ ...settings, hookTitle: e.target.value })}
                          placeholder="Leave empty for AI auto-title"
                          className="w-full bg-slate-950 border border-slate-800 focus:border-indigo-500 rounded-lg px-3 py-2 text-xs text-white placeholder:text-slate-500"
                        />
                      </label>
                      <label className="space-y-1.5 block">
                        <span className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                          <Layers className="w-3.5 h-3.5 text-cyan-400" /> Bottom CTA Banner
                        </span>
                        <input
                          type="text"
                          value={settings.ctaText || ''}
                          onChange={(e) => setSettings({ ...settings, ctaText: e.target.value })}
                          placeholder="FOLLOW FOR MORE"
                          className="w-full bg-slate-950 border border-slate-800 focus:border-indigo-500 rounded-lg px-3 py-2 text-xs text-white placeholder:text-slate-500"
                        />
                      </label>
                    </div>

                    {/* Music, SFX, Progress Bar, Censor, AI Upscale, Teaser */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                      {(
                        [
                          {
                            key: 'bgMusic',
                            label: 'Background Music',
                            hint: 'Ducks under speech',
                            icon: Music,
                            val: Boolean(settings.bgMusic),
                            toggle: () => {
                              if (settings.bgMusic) onStopMusicPreview();
                              setSettings({ ...settings, bgMusic: !settings.bgMusic });
                            },
                          },
                          {
                            key: 'sfxCuts',
                            label: 'Sound Effects',
                            hint: 'Whooshes & impacts',
                            icon: Volume2,
                            val: Boolean(settings.sfxCuts),
                            toggle: () => setSettings({ ...settings, sfxCuts: !settings.sfxCuts }),
                          },
                          {
                            key: 'enableProgressBar',
                            label: 'Progress Bar',
                            hint: 'Bottom 14px bar',
                            icon: Clock,
                            val: Boolean(settings.enableProgressBar),
                            toggle: () => setSettings({ ...settings, enableProgressBar: !settings.enableProgressBar }),
                          },
                          {
                            key: 'profanityCensor',
                            label: 'Profanity Censor',
                            hint: 'Bleep & mask swears',
                            icon: ShieldAlert,
                            val: Boolean(settings.profanityCensor),
                            toggle: () => setSettings({ ...settings, profanityCensor: !settings.profanityCensor }),
                          },
                          {
                            key: 'aiUpscale',
                            label: 'Sharpen Webcams',
                            hint: 'Real-ESRGAN upscale',
                            icon: ScanFace,
                            val: settings.aiUpscale ?? true,
                            toggle: () => setSettings({ ...settings, aiUpscale: !(settings.aiUpscale ?? true) }),
                          },
                          {
                            key: 'hookTeaser',
                            label: 'Best-Moment Teaser',
                            hint: '1.2s flash at start',
                            icon: Zap,
                            val: settings.hookTeaser ?? true,
                            toggle: () => setSettings({ ...settings, hookTeaser: !(settings.hookTeaser ?? true) }),
                          },
                          {
                            key: 'reelAgent',
                            label: 'Auto Reels Agent',
                            hint: 'Peak SFX, hook & polish',
                            icon: Sparkles,
                            val: settings.reelAgent ?? true,
                            toggle: () => setSettings({ ...settings, reelAgent: !(settings.reelAgent ?? true) }),
                          },
                        ] as const
                      ).map((item) => {
                        const Icon = item.icon;
                        return (
                          <button
                            key={item.key}
                            type="button"
                            onClick={item.toggle}
                            className={`p-3.5 rounded-xl border text-left transition cursor-pointer flex items-center justify-between gap-2.5 ${
                              item.val
                                ? 'bg-indigo-500/10 border-indigo-500/40'
                                : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                            }`}
                          >
                            <div className="flex items-center gap-2.5 min-w-0">
                              <Icon className="w-4 h-4 text-indigo-400 shrink-0" />
                              <div className="min-w-0">
                                <span className="text-xs font-semibold text-white block truncate">{item.label}</span>
                                <span className="text-[11px] text-slate-400 block truncate">{item.hint}</span>
                              </div>
                            </div>
                            <span
                              className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded shrink-0 ${
                                item.val ? 'bg-emerald-500/15 text-emerald-400' : 'bg-slate-800 text-slate-400'
                              }`}
                            >
                              {item.val ? 'ON' : 'OFF'}
                            </span>
                          </button>
                        );
                      })}
                    </div>

                    {/* Music Mood Picker */}
                    {settings.bgMusic && (
                      <div className="p-4 rounded-xl bg-slate-950/60 border border-slate-800 space-y-3">
                        <span className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                          <Music className="w-3.5 h-3.5 text-indigo-400" /> Music Style · click to preview
                        </span>
                        <div className="grid grid-cols-3 sm:grid-cols-6 gap-2">
                          {MUSIC_STYLES.map((m) => {
                            const on = (settings.musicMood ?? 'auto') === m.id;
                            return (
                              <button
                                key={m.id}
                                type="button"
                                onClick={() => {
                                  setSettings({ ...settings, musicMood: m.id });
                                  onPlayMusicPreview(m.id);
                                }}
                                className={`relative px-2 py-2 rounded-lg border text-center cursor-pointer transition ${
                                  on
                                    ? 'bg-indigo-600 border-indigo-500 text-white'
                                    : 'bg-slate-900 border-slate-800 text-slate-300 hover:border-slate-700'
                                }`}
                              >
                                <span className="block text-[11px] font-semibold">{m.label}</span>
                                <span className={`block text-[10px] ${on ? 'text-white/80' : 'text-slate-500'}`}>
                                  {playingMood === m.id ? 'Playing...' : m.hint}
                                </span>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}

                    {/* SFX Intensity */}
                    {settings.sfxCuts && (
                      <div className="p-4 rounded-xl bg-slate-950/60 border border-slate-800 flex flex-wrap items-center justify-between gap-3">
                        <span className="text-xs font-semibold text-slate-200">Sound Effect Density</span>
                        <div className="flex gap-1.5">
                          {(
                            [
                              { id: 'light', label: 'A few' },
                              { id: 'normal', label: 'Balanced' },
                              { id: 'lots', label: 'Lots' },
                            ] as const
                          ).map((l) => (
                            <button
                              key={l.id}
                              type="button"
                              onClick={() => setSettings({ ...settings, sfxLevel: l.id })}
                              className={`px-3 py-1.5 rounded-lg text-xs font-semibold border cursor-pointer ${
                                (settings.sfxLevel ?? 'normal') === l.id
                                  ? 'bg-indigo-600 border-indigo-500 text-white'
                                  : 'bg-slate-900 border-slate-800 text-slate-400 hover:text-white'
                              }`}
                            >
                              {l.label}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Facecam + Watermark + Font + Download */}
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2 border-t border-slate-800">
                      <label className="space-y-1.5 block">
                        <span className="text-xs font-semibold text-slate-300">Facecam Position in Source</span>
                        <select
                          value={settings.facecamPosition || 'auto'}
                          onChange={(e) => setSettings({ ...settings, facecamPosition: e.target.value as ClipSettingsType['facecamPosition'] })}
                          className="w-full text-xs bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-slate-200 cursor-pointer"
                        >
                          <option value="auto">Auto-detect</option>
                          <option value="top_left">Top-Left</option>
                          <option value="top_right">Top-Right</option>
                          <option value="bottom_left">Bottom-Left</option>
                          <option value="bottom_right">Bottom-Right</option>
                        </select>
                      </label>

                      <label className="space-y-1.5 block">
                        <span className="text-xs font-semibold text-slate-300">PiP Facecam Corner</span>
                        <select
                          value={settings.pipCorner || 'bottom_right'}
                          onChange={(e) => setSettings({ ...settings, pipCorner: e.target.value as ClipSettingsType['pipCorner'] })}
                          className="w-full text-xs bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-slate-200 cursor-pointer"
                        >
                          <option value="bottom_right">Bottom-Right</option>
                          <option value="bottom_left">Bottom-Left</option>
                          <option value="top_right">Top-Right</option>
                          <option value="top_left">Top-Left</option>
                        </select>
                      </label>

                      <div className="space-y-2">
                        <div className="flex justify-between text-xs">
                          <span className="font-semibold text-slate-300">Facecam Height Ratio</span>
                          <span className="font-mono text-cyan-400 font-bold">{Math.round((settings.facecamRatio || 0.4) * 100)}%</span>
                        </div>
                        <SmoothSlider
                          min={25}
                          max={50}
                          step={1}
                          value={Math.round((settings.facecamRatio || 0.4) * 100)}
                          onChange={(v) => setSettings({ ...settings, facecamRatio: v / 100 })}
                          marks={[25, 35, 40, 50]}
                          formatMark={(m) => `${m}%`}
                          label="Facecam Height Ratio"
                          compact
                        />
                      </div>

                      <div className="space-y-1.5">
                        <span className="text-xs font-semibold text-slate-300 block">Max Download Quality</span>
                        <div className="grid grid-cols-3 gap-2">
                          {(['720p', '1080p', 'Best'] as const).map((q) => (
                            <button
                              key={q}
                              type="button"
                              onClick={() => setSettings({ ...settings, maxQuality: q })}
                              className={`py-2 rounded-lg text-xs font-semibold border cursor-pointer ${
                                (settings.maxQuality || '1080p') === q
                                  ? 'bg-indigo-600 border-indigo-500 text-white'
                                  : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-white'
                              }`}
                            >
                              {q}
                            </button>
                          ))}
                        </div>
                      </div>

                      {/* Watermark Upload */}
                      <div className="space-y-1.5">
                        <span className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                          <ImageIcon className="w-3.5 h-3.5 text-cyan-400" /> Watermark / Logo
                        </span>
                        <div className="flex items-center gap-2">
                          {(() => {
                            const preview = settings.watermarkUrl ? logoPreviewUrl(settings.watermarkUrl) : null;
                            return preview && !logoPreviewFailed ? (
                              // eslint-disable-next-line @next/next/no-img-element
                              <img
                                src={preview}
                                alt="Logo preview"
                                onError={() => setLogoPreviewFailed(true)}
                                className="w-8 h-8 object-contain rounded-lg border border-slate-800 bg-slate-950 p-1 shrink-0"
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
                            placeholder="Upload PNG or paste path/URL"
                            className="min-w-0 flex-1 bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs text-white placeholder:text-slate-500"
                          />
                          <input
                            ref={logoInputRef}
                            type="file"
                            accept="image/png,image/jpeg,image/webp,image/bmp,.png,.jpg,.jpeg,.webp,.bmp"
                            onChange={onLogoPick}
                            className="hidden"
                          />
                          <button
                            type="button"
                            onClick={() => logoInputRef.current?.click()}
                            disabled={logoUploading}
                            className="px-3 py-2 rounded-lg border border-slate-800 bg-slate-950 hover:border-indigo-500 text-xs font-semibold text-slate-200 cursor-pointer shrink-0 flex items-center gap-1"
                          >
                            {logoUploading ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Upload className="w-3.5 h-3.5" />}
                            <span>{logoUploading ? '...' : 'Upload'}</span>
                          </button>
                          {settings.watermarkUrl && (
                            <button
                              type="button"
                              onClick={() => setSettings({ ...settings, watermarkUrl: '' })}
                              className="p-2 rounded-lg border border-slate-800 bg-slate-950 text-slate-400 hover:text-rose-400 cursor-pointer"
                            >
                              <X className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </div>
                        {logoError && <p className="text-[11px] text-rose-400">{logoError}</p>}
                      </div>

                      {/* Custom Font */}
                      <label className="space-y-1.5 block">
                        <span className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                          <Type className="w-3.5 h-3.5 text-indigo-400" /> Custom Font Family
                        </span>
                        <input
                          type="text"
                          value={settings.customFontName || ''}
                          onChange={(e) => setSettings({ ...settings, customFontName: e.target.value })}
                          placeholder="e.g. Montserrat, Impact, TheBoldFont"
                          className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs text-white placeholder:text-slate-500"
                        />
                      </label>

                      {/* Browser Cookies + File */}
                      <label className="space-y-1.5 block">
                        <span className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                          <Globe className="w-3.5 h-3.5 text-cyan-400" /> Browser Cookies (YouTube auth)
                        </span>
                        <select
                          value={settings.cookiesFromBrowser || 'none'}
                          onChange={(e) => setSettings({ ...settings, cookiesFromBrowser: e.target.value })}
                          className="w-full text-xs bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-slate-200 cursor-pointer"
                        >
                          <option value="none">None</option>
                          <option value="firefox">Firefox (recommended)</option>
                          <option value="edge">Microsoft Edge</option>
                          <option value="chrome">Google Chrome</option>
                          <option value="brave">Brave</option>
                        </select>
                      </label>

                      <label className="space-y-1.5 block">
                        <span className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                          <FileText className="w-3.5 h-3.5 text-indigo-400" /> cookies.txt Path
                        </span>
                        <input
                          type="text"
                          value={settings.cookiesFile || ''}
                          onChange={(e) => setSettings({ ...settings, cookiesFile: e.target.value })}
                          placeholder="Optional Netscape cookies.txt path"
                          className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs text-white placeholder:text-slate-500"
                        />
                      </label>
                    </div>
                  </div>
                )}
              </div>
            </section>
          </div>

          {/* RIGHT: Sticky Studio Launch Inspector */}
          <aside className="xl:sticky xl:top-20 bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-5">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3.5">
              <div>
                <h3 className="text-sm font-bold text-white">Render Summary</h3>
                <p className="text-[11px] text-slate-400">Ready for local export</p>
              </div>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-950 border border-slate-800 text-cyan-400">
                9:16 HD
              </span>
            </div>

            {/* Source Preview Row */}
            <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 space-y-1">
              <span className="text-[10px] font-mono uppercase tracking-wider text-slate-500 block">Source</span>
              <p className="text-xs font-semibold text-white truncate">
                {selectedVideo
                  ? selectedVideo.fileName
                  : videoUrl.trim()
                  ? videoUrl.trim()
                  : 'Waiting for link or file...'}
              </p>
              <p className="text-[11px] text-slate-400">
                {selectedVideo
                  ? 'Local disk zero-copy'
                  : videoUrl.trim()
                  ? videoInputMode === 'vod'
                    ? 'Past stream window'
                    : 'Online video / live stream'
                  : 'Paste a URL or drop a video on the left'}
              </p>
            </div>

            {/* Clickable Parameter Rows */}
            <div className="space-y-2 text-xs">
              <button
                type="button"
                onClick={() => setConfigTab('sizing')}
                className="w-full flex items-center justify-between px-3 py-2 rounded-lg bg-slate-950/60 hover:bg-slate-800/70 border border-slate-800 cursor-pointer"
              >
                <span className="text-slate-400">Output</span>
                <span className="font-mono font-semibold text-white">
                  {settings.clipCount} {settings.clipCount === 1 ? 'clip' : 'clips'} · {lengthSummary}
                </span>
              </button>
              <button
                type="button"
                onClick={() => setConfigTab('layouts')}
                className="w-full flex items-center justify-between px-3 py-2 rounded-lg bg-slate-950/60 hover:bg-slate-800/70 border border-slate-800 cursor-pointer"
              >
                <span className="text-slate-400">9:16 Layout</span>
                <span className="font-semibold text-white truncate max-w-[170px]">{layoutSummary}</span>
              </button>
              <button
                type="button"
                onClick={() => setConfigTab('captions')}
                className="w-full flex items-center justify-between px-3 py-2 rounded-lg bg-slate-950/60 hover:bg-slate-800/70 border border-slate-800 cursor-pointer"
              >
                <span className="text-slate-400">Captions</span>
                <span className="font-semibold text-white truncate max-w-[170px]">{captionSummary}</span>
              </button>
              <button
                type="button"
                onClick={() => setConfigTab('pro')}
                className="w-full flex items-center justify-between px-3 py-2 rounded-lg bg-slate-950/60 hover:bg-slate-800/70 border border-slate-800 cursor-pointer"
              >
                <span className="text-slate-400">Audio &amp; FX</span>
                <span className="font-semibold text-slate-200">
                  {[
                    settings.bgMusic ? 'Music' : null,
                    settings.sfxCuts ? 'SFX' : null,
                    settings.enableFaceTracking ?? true ? 'FaceTrack' : null,
                  ]
                    .filter(Boolean)
                    .join(' · ') || 'Standard'}
                </span>
              </button>
            </div>

            {/* Moment Finder Engine */}
            <div className="p-3 rounded-lg bg-slate-950/60 border border-slate-800 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <span className="text-[10px] font-mono uppercase text-slate-500 block">Moment Finder</span>
                <span className="text-xs font-semibold text-white truncate block">
                  {PROVIDER_NAMES[aiProvider] || 'Local Heuristics'}
                </span>
              </div>
              <button
                type="button"
                onClick={onOpenSettingsModal}
                className="px-2.5 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-[11px] font-semibold text-indigo-300 cursor-pointer shrink-0"
              >
                Change
              </button>
            </div>

            {/* Primary CTA */}
            <button
              type="button"
              onClick={onProcess}
              disabled={isJobInFlight || !hasSource}
              className="w-full flex items-center justify-center gap-2 py-3 px-5 rounded-xl bg-orange-500 hover:bg-orange-400 text-white text-sm font-bold shadow-lg cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed"
            >
              <Zap className="w-4 h-4 fill-white" />
              <span>{isJobInFlight ? 'Working on it...' : 'Create Clips'}</span>
            </button>

            <p className="text-[11px] text-slate-500 text-center">
              Runs locally on your PC · zero cloud upload
            </p>
          </aside>
        </div>
      )}
    </div>
  );
}
