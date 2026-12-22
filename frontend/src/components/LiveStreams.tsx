'use client';

import React, { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  ExternalLink,
  Film,
  Loader2,
  MessageSquare,
  Plus,
  Scissors,
  Square,
  Zap,
} from 'lucide-react';
import { motion } from 'framer-motion';
import ClipGallery from '@/components/agent/ClipGallery';
import LiveTimeline from './LiveTimeline';
import type { ClipOutput, LiveStats } from '@/types';

/** One live stream session (running or finished in this backend run). */
export interface LiveSessionItem {
  jobId: string;
  url: string;
  title: string;
  stage: string;
  status: string;
  clips: ClipOutput[];
  stopping: boolean;
  startedAt: number;
  live: LiveStats | null;
  error?: string;
}

interface LiveStreamsProps {
  sessions: LiveSessionItem[];
  selectedId: string | null;
  onSelect: (jobId: string | null) => void;
  onStop: (jobId: string) => void;
  /** Library clips; a session's clips are matched by job id. */
  libraryClips: ClipOutput[];
  onDeleteClip?: (id: string) => void;
  onEditClip?: (clip: ClipOutput, mode?: 'edit' | 'studio') => void;
  onNewStream: () => void;
  /** Rendered below the running streams (Completed sessions with recordings). */
  footer?: React.ReactNode;
  /** Backend address, for the stream timeline (clip any part by hand). */
  apiBase?: string;
  onLibraryChanged?: () => void;
  notify?: (type: 'success' | 'error' | 'info', title: string, message?: string) => void;
}

export const isRunning = (s: LiveSessionItem) => s.status === 'live_recording';

function hms(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  return `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}

function clock(ts: number | null | undefined): string {
  if (!ts) return '-';
  return new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function phaseOf(s: LiveSessionItem): string {
  if (s.status === 'failed') return 'failed';
  if (s.status === 'completed') return 'done';
  if (s.stopping && s.live?.phase === 'recording') return 'finishing';
  return s.live?.phase || (isRunning(s) && !/connecting/i.test(s.stage) ? 'recording' : 'connecting');
}

const PHASE_LABEL: Record<string, string> = {
  connecting: 'Connecting',
  recording: 'Recording',
  finishing: 'Finishing',
  done: 'Finished',
  failed: 'Failed',
};

function PhaseBadge({ phase }: { phase: string }) {
  const live = phase === 'recording';
  const busy = phase === 'connecting' || phase === 'finishing';
  const tone =
    phase === 'failed'
      ? 'border-red-900/60 text-red-300 bg-red-950/40'
      : live
      ? 'border-[var(--sign)] text-green-300 bg-[var(--sign)]/15'
      : 'border-neutral-700 text-neutral-300 bg-neutral-800/60';
  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl border text-xs font-semibold ${tone}`}>
      {live && <span className="w-2 h-2 rounded-xl bg-violet-600 animate-pulse" />}
      {busy && <Loader2 className="w-3 h-3 animate-spin" />}
      {phase === 'done' && <CheckCircle2 className="w-3 h-3" />}
      {phase === 'failed' && <AlertTriangle className="w-3 h-3" />}
      {PHASE_LABEL[phase] || phase}
    </span>
  );
}

/**
 * Older backends send no stats object, only a status line like
 * "LIVE 0:13:20 recorded | YouTube chat: 323 msgs, 0.4/s (normal 0.3/s) | 3 clip(s)".
 */
function fromStage(stage: string): { recorded: number; msgs: number; rate: number; normal: number } {
  const t = stage.match(/LIVE (\d+):(\d{2}):(\d{2}) recorded/);
  const m = stage.match(/chat: (\d+) msgs, ([\d.]+)\/s \(normal ([\d.]+)\/s\)/);
  return {
    recorded: t ? Number(t[1]) * 3600 + Number(t[2]) * 60 + Number(t[3]) : 0,
    msgs: m ? Number(m[1]) : 0,
    rate: m ? Number(m[2]) : 0,
    normal: m ? Number(m[3]) : 0,
  };
}

/** Seconds recorded so far; ticks every second while recording. */
function recordedSec(s: LiveSessionItem, now: number): number {
  const st = s.live;
  if (!st) return fromStage(s.stage).recorded || (isRunning(s) && s.startedAt ? (now - s.startedAt) / 1000 : 0);
  if (st.phase === 'recording' && isRunning(s)) return Math.max(st.recorded_sec, now / 1000 - st.started_at);
  if (st.ended_at) return Math.max(st.recorded_sec, 0);
  return st.recorded_sec;
}

function Stat({ icon: Icon, label, value, hint }: { icon: React.ElementType; label: string; value: string; hint?: string }) {
  return (
    <div className="bg-neutral-950/60 border border-neutral-800 rounded-xl p-4 space-y-1">
      <span className="flex items-center gap-1.5 text-xs text-neutral-400 font-semibold">
        <Icon className="w-3.5 h-3.5" />
        {label}
      </span>
      <p className="text-lg font-bold text-neutral-100 font-mono">{value}</p>
      {hint && <p className="text-xs text-neutral-500">{hint}</p>}
    </div>
  );
}

function SessionCard({ s, now, onOpen }: { s: LiveSessionItem; now: number; onOpen: () => void }) {
  const st = s.live;
  const recorded = recordedSec(s, now);
  return (
    <button
      type="button"
      onClick={onOpen}
      className="w-full text-left bg-neutral-900/60 border border-neutral-800 hover:border-[var(--sign)] rounded-xl p-6 space-y-4 transition cursor-pointer"
    >
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0 space-y-1">
          <p className="text-sm font-semibold text-neutral-100 truncate">{s.title || st?.title || s.url}</p>
          <p className="text-xs font-mono text-neutral-500 truncate">
            {st?.platform ? `${st.platform} · ` : ''}
            {s.url}
          </p>
        </div>
        <PhaseBadge phase={phaseOf(s)} />
      </div>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 text-xs font-mono text-neutral-300">
        <span className="flex items-center gap-1.5">
          <Clock className="w-3.5 h-3.5 text-neutral-500" />
          {hms(recorded)}
        </span>
        <span className="flex items-center gap-1.5">
          <Film className="w-3.5 h-3.5 text-neutral-500" />
          {((n) => `${n} ${n === 1 ? 'clip' : 'clips'}`)(Math.max(st?.clips_made ?? 0, s.clips.length))}
        </span>
        <span className="flex items-center gap-1.5">
          <Zap className="w-3.5 h-3.5 text-neutral-500" />
          {st?.spikes_detected ?? 0} spikes
        </span>
        <span className="flex items-center gap-1.5">
          <MessageSquare className="w-3.5 h-3.5 text-neutral-500" />
          {st?.chat_messages ?? fromStage(s.stage).msgs} msgs
        </span>
      </div>
      <p className="text-xs text-neutral-400 truncate">{s.error || s.stage}</p>
    </button>
  );
}

function SessionDetail({
  s,
  now,
  onBack,
  onStop,
  clips,
  onDeleteClip,
  onEditClip,
  apiBase,
  onLibraryChanged,
  notify,
}: {
  s: LiveSessionItem;
  now: number;
  onBack: () => void;
  onStop: () => void;
  clips: ClipOutput[];
  onDeleteClip?: (id: string) => void;
  onEditClip?: (clip: ClipOutput, mode?: 'edit' | 'studio') => void;
  apiBase?: string;
  onLibraryChanged?: () => void;
  notify?: (type: 'success' | 'error' | 'info', title: string, message?: string) => void;
}) {
  const st = s.live;
  const phase = phaseOf(s);
  const recorded = recordedSec(s, now);
  const made = st?.clips_made ?? clips.length;
  const failed = st?.clips_failed ?? 0;
  const spikes = Math.max(st?.spikes_detected ?? 0, made + (st?.clips_failed ?? 0));
  const inProgress = Math.max(0, spikes - made - failed);
  const donePct = spikes > 0 ? Math.round(((made + failed) / spikes) * 100) : 0;
  const lengthSetting =
    st && st.min_clip_duration < st.clip_duration
      ? `${Math.round(st.min_clip_duration)}-${Math.round(st.clip_duration)} s`
      : `${Math.round(st?.clip_duration ?? 60)} s`;
  const events = [...(st?.events || [])].reverse();

  return (
    <div className="space-y-6">
      <button
        type="button"
        onClick={onBack}
        className="inline-flex items-center gap-2 text-xs font-semibold text-neutral-400 hover:text-neutral-100 transition cursor-pointer"
      >
        <ArrowLeft className="w-4 h-4" />
        All live streams
      </button>

      <div className="bg-neutral-900/60 border border-neutral-800 rounded-xl p-6 space-y-4">
        <div className="flex flex-col md:flex-row md:items-start justify-between gap-4">
          <div className="min-w-0 space-y-2">
            <div className="flex items-center gap-3 flex-wrap">
              <PhaseBadge phase={phase} />
              {st?.platform && <span className="text-xs text-neutral-400 font-semibold">{st.platform}</span>}
            </div>
            <h2 className="text-lg sign-type text-neutral-100 break-words">{s.title || st?.title || 'Live stream'}</h2>
            <a
              href={s.url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 text-xs font-mono text-neutral-400 hover:text-green-300 break-all"
            >
              {s.url}
              <ExternalLink className="w-3 h-3 shrink-0" />
            </a>
          </div>
          {isRunning(s) && (
            <button
              type="button"
              onClick={onStop}
              disabled={s.stopping}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-700 disabled:opacity-60 text-white text-xs font-semibold transition cursor-pointer shrink-0"
            >
              {s.stopping ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Square className="w-3.5 h-3.5" />}
              {s.stopping ? 'Stopping...' : 'Stop & finish'}
            </button>
          )}
        </div>

        <div className="bg-neutral-950/60 border border-neutral-800 rounded-xl p-4 space-y-1">
          <span className="flex items-center gap-1.5 text-xs text-neutral-400 font-semibold">
            <Activity className="w-3.5 h-3.5" />
            Right now
          </span>
          <p className="text-xs text-neutral-200">{s.error || s.stage || st?.activity || 'Starting...'}</p>
        </div>

        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="text-neutral-400 font-semibold">Spikes turned into clips</span>
            <span className="font-mono text-neutral-300">
              {made + failed} / {spikes}
              {inProgress > 0 ? ` (${inProgress} in progress)` : ''}
            </span>
          </div>
          <div className="h-2 bg-neutral-800 rounded-xl overflow-hidden">
            <motion.div
              className="h-full bg-blue-600 rounded-xl"
              initial={false}
              animate={{ width: `${donePct}%` }}
              transition={{ type: 'spring', stiffness: 70, damping: 20 }}
            />
          </div>
          {spikes === 0 && (
            <p className="text-xs text-neutral-500">
              No chat spike yet. A clip is made as soon as chat goes wild or spams the same message.
            </p>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-6">
        <Stat icon={Clock} label="Recorded" value={hms(recorded)} hint={`started ${clock(st?.started_at ?? (s.startedAt ? s.startedAt / 1000 : null))}`} />
        <Stat icon={Film} label="Clips made" value={String(made)} hint={`${Math.round(st?.clip_seconds ?? 0)} s of shorts`} />
        <Stat icon={Zap} label="Chat spikes" value={String(spikes)} hint={st?.spikes_waiting ? `${st.spikes_waiting} waiting for video` : undefined} />
        <Stat icon={AlertTriangle} label="Clips failed" value={String(failed)} />
        <Stat icon={MessageSquare} label="Chat messages" value={String(st?.chat_messages ?? fromStage(s.stage).msgs)} />
        <Stat
          icon={Activity}
          label="Chat speed"
          value={`${(st?.chat_rate ?? fromStage(s.stage).rate).toFixed(1)}/s`}
          hint={`normal ${(st?.chat_baseline ?? fromStage(s.stage).normal).toFixed(1)}/s`}
        />
        <Stat icon={Scissors} label="Clip length" value={lengthSetting} />
        <Stat
          icon={CheckCircle2}
          label={st?.ended_at ? 'Ended' : 'Status'}
          value={st?.ended_at ? clock(st.ended_at) : PHASE_LABEL[phase] || phase}
          hint={st?.stop_reason || undefined}
        />
      </div>

      {apiBase && (
        <LiveTimeline
          apiBase={apiBase}
          jobId={s.jobId}
          live={isRunning(s)}
          onClipMade={() => onLibraryChanged?.()}
          notify={notify}
        />
      )}

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        <div className="xl:col-span-2 space-y-4">
          <h3 className="text-base sign-type text-neutral-100">Clips from this stream ({clips.length})</h3>
          {clips.length > 0 ? (
            <ClipGallery clips={clips} onDeleteClip={onDeleteClip} onEditClip={onEditClip} />
          ) : (
            <div className="bg-neutral-900/60 border border-neutral-800 rounded-xl p-6 text-xs text-neutral-400">
              No clips yet. Each one shows up here as soon as it renders.
            </div>
          )}
        </div>
        <div className="space-y-4">
          <h3 className="text-base sign-type text-neutral-100">Activity</h3>
          <div className="bg-neutral-900/60 border border-neutral-800 rounded-xl p-6 space-y-4 max-h-[560px] overflow-y-auto">
            {events.length === 0 && <p className="text-xs text-neutral-500">Nothing yet.</p>}
            {events.map((e, i) => (
              <div key={`${e.at}-${i}`} className="flex gap-3">
                <span className="text-xs font-mono text-neutral-500 shrink-0 w-16">{clock(e.at)}</span>
                <span
                  className={`text-xs ${
                    e.kind === 'error' ? 'text-red-300' : e.kind === 'clip' ? 'text-green-300' : 'text-neutral-300'
                  }`}
                >
                  {e.text}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

export default function LiveStreams({
  sessions,
  selectedId,
  onSelect,
  onStop,
  libraryClips,
  onDeleteClip,
  onEditClip,
  onNewStream,
  footer,
  apiBase,
  onLibraryChanged,
  notify,
}: LiveStreamsProps) {
  const [now, setNow] = useState(0);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    const first = setTimeout(tick, 0);
    const t = setInterval(tick, 1000);
    return () => {
      clearTimeout(first);
      clearInterval(t);
    };
  }, []);

  const selected = sessions.find((s) => s.jobId === selectedId);
  if (selected) {
    const fromLibrary = libraryClips.filter((c) => c.id.startsWith(`${selected.jobId}_`));
    const clips = fromLibrary.length >= selected.clips.length ? fromLibrary : selected.clips;
    return (
      <SessionDetail
        s={selected}
        now={now}
        onBack={() => onSelect(null)}
        onStop={() => onStop(selected.jobId)}
        clips={clips}
        onDeleteClip={onDeleteClip}
        onEditClip={onEditClip}
        apiBase={apiBase}
        onLibraryChanged={onLibraryChanged}
        notify={notify}
      />
    );
  }

  const running = sessions.filter(isRunning);
  return (
    <div className="space-y-8">
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="space-y-1">
          <h2 className="text-2xl sign-type text-white">Live streams</h2>
          <p className="text-xs md:text-sm text-slate-400">
            <span className="font-mono text-slate-200">{running.length}</span> recording now. Click a stream to see everything about it;
            finished sessions, with their full recordings, are under Completed sessions.
          </p>
        </div>
        <button
          type="button"
          onClick={onNewStream}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold transition cursor-pointer whitespace-nowrap self-start sm:self-auto shrink-0"
        >
          <Plus className="w-3.5 h-3.5" />
          Clip another stream
        </button>
      </div>

      {sessions.length === 0 && (
        <div className="bg-neutral-900/60 border border-neutral-800 rounded-xl p-6 text-xs text-neutral-400">
          Nothing is recording right now. Paste a live YouTube, Twitch or Kick link under New clips and press Make clips. It
          shows up here while it records.
        </div>
      )}

      {running.length > 0 && (
        <div className="space-y-4">
          <h3 className="text-base sign-type text-neutral-100">Running ({running.length})</h3>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {running.map((s) => (
              <SessionCard key={s.jobId} s={s} now={now} onOpen={() => onSelect(s.jobId)} />
            ))}
          </div>
        </div>
      )}

      {footer}
    </div>
  );
}
