'use client';

import React from 'react';
import { AlertTriangle, ArrowLeft, Ban, CheckCircle2, Clock, FileVideo, Film, Link2, Loader2, Plus, X } from 'lucide-react';
import { motion } from 'framer-motion';
import ClipGallery from '@/components/agent/ClipGallery';
import type { ClipOutput } from '@/types';

/** One normal (not live) video being clipped, or clipped earlier in this backend run. */
export interface VideoJobItem {
  jobId: string;
  title: string;
  /** Link or file name. */
  source: string;
  isLink: boolean;
  status: string;
  progress: number;
  stage: string;
  clips: ClipOutput[];
  startedAt: number;
  error?: string;
  /** Cancel pressed, waiting for the backend to confirm. */
  cancelling?: boolean;
}

export const isVideoRunning = (v: VideoJobItem) => v.status !== 'completed' && v.status !== 'failed' && v.status !== 'cancelled';

function phaseOf(v: VideoJobItem): 'waiting' | 'working' | 'done' | 'failed' | 'cancelled' {
  if (v.status === 'cancelled') return 'cancelled';
  if (v.status === 'failed') return 'failed';
  if (v.status === 'completed') return 'done';
  if (v.status === 'queued' && /waiting/i.test(v.stage)) return 'waiting';
  return 'working';
}

const LABEL = { waiting: 'Waiting in line', working: 'Working', done: 'Finished', failed: 'Failed', cancelled: 'Cancelled' };

function Badge({ v }: { v: VideoJobItem }) {
  const p = phaseOf(v);
  const tone =
    p === 'failed'
      ? 'border-red-900/60 text-red-300 bg-red-950/40'
      : p === 'done'
      ? 'border-emerald-700/60 text-emerald-300 bg-emerald-950/30'
      : p === 'working'
      ? 'border-[var(--sign)] text-violet-200 bg-[var(--sign)]/15'
      : 'border-neutral-700 text-neutral-300 bg-neutral-800/60';
  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl border text-xs font-semibold shrink-0 ${tone}`}>
      {p === 'working' && <Loader2 className="w-3 h-3 animate-spin" />}
      {p === 'waiting' && <Clock className="w-3 h-3" />}
      {p === 'done' && <CheckCircle2 className="w-3 h-3" />}
      {p === 'failed' && <AlertTriangle className="w-3 h-3" />}
      {p === 'cancelled' && <Ban className="w-3 h-3" />}
      {LABEL[p]}
    </span>
  );
}

function Bar({ v }: { v: VideoJobItem }) {
  const pct = v.status === 'completed' ? 100 : Math.max(0, Math.min(100, v.progress));
  return (
    <div className="h-2 bg-neutral-800 rounded-xl overflow-hidden">
      <motion.div
        className={`h-full rounded-xl ${v.status === 'failed' ? 'bg-red-500/70' : v.status === 'cancelled' ? 'bg-neutral-600' : 'bg-blue-600'}`}
        initial={false}
        animate={{ width: `${pct}%` }}
        transition={{ type: 'spring', stiffness: 70, damping: 20 }}
      />
    </div>
  );
}

function since(ts: number): string {
  if (!ts) return '';
  return new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

/** Cancel for a running or waiting video (clips already made are kept). */
export function CancelVideoButton({ v, onCancel, label = 'Cancel' }: { v: VideoJobItem; onCancel: (jobId: string) => void; label?: string }) {
  if (!isVideoRunning(v)) return null;
  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onCancel(v.jobId);
      }}
      disabled={v.cancelling}
      title="Stop clipping this video. Clips it already made stay in your library."
      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-neutral-800 hover:bg-red-600 disabled:opacity-60 text-white text-xs font-semibold transition cursor-pointer shrink-0"
    >
      {v.cancelling ? <Loader2 className="w-3 h-3 animate-spin" /> : <X className="w-3 h-3" />}
      {v.cancelling ? 'Cancelling...' : label}
    </button>
  );
}

/** Compact card, also used in the Dashboard's "Videos in progress" strip. */
export function VideoJobCard({ v, onOpen, onCancel, compact = false }: { v: VideoJobItem; onOpen: () => void; onCancel?: (jobId: string) => void; compact?: boolean }) {
  const SourceIcon = v.isLink ? Link2 : FileVideo;
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={onOpen}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onOpen();
        }
      }}
      className={`w-full text-left bg-neutral-900/60 border border-neutral-800 hover:border-[var(--sign)] rounded-xl ${compact ? 'p-4 space-y-2' : 'p-6 space-y-4'} transition cursor-pointer`}
    >
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0 space-y-1">
          <p className="text-sm font-semibold text-neutral-100 truncate">{v.title || v.source}</p>
          <p className="flex items-center gap-1.5 text-xs font-mono text-neutral-500 truncate">
            <SourceIcon className="w-3 h-3 shrink-0" />
            <span className="truncate">{v.source}</span>
          </p>
        </div>
        <Badge v={v} />
      </div>
      <Bar v={v} />
      <div className="flex items-center justify-between gap-4 text-xs">
        <span className={`truncate ${v.error ? 'text-red-300' : 'text-neutral-400'}`}>{v.error || v.stage}</span>
        <span className="flex items-center gap-2 shrink-0">
          <span className="font-mono text-neutral-400">
            {isVideoRunning(v) ? `${Math.round(v.progress)}%` : `${v.clips.length} ${v.clips.length === 1 ? 'clip' : 'clips'}`}
          </span>
          {onCancel && <CancelVideoButton v={v} onCancel={onCancel} />}
        </span>
      </div>
    </div>
  );
}

interface Props {
  videos: VideoJobItem[];
  selectedId: string | null;
  onSelect: (jobId: string | null) => void;
  libraryClips: ClipOutput[];
  onDeleteClip?: (id: string) => void;
  onEditClip?: (clip: ClipOutput, mode?: 'edit' | 'studio') => void;
  onNewVideo: () => void;
  onClearFinished: () => void;
  onCancel: (jobId: string) => void;
}

export default function VideoJobs({ videos, selectedId, onSelect, libraryClips, onDeleteClip, onEditClip, onNewVideo, onClearFinished, onCancel }: Props) {
  const selected = videos.find((v) => v.jobId === selectedId);
  if (selected) {
    const fromLibrary = libraryClips.filter((c) => c.id.startsWith(`${selected.jobId}_`));
    const clips = fromLibrary.length >= selected.clips.length ? fromLibrary : selected.clips;
    return (
      <div className="space-y-6">
        <button
          type="button"
          onClick={() => onSelect(null)}
          className="inline-flex items-center gap-2 text-xs font-semibold text-neutral-400 hover:text-neutral-100 transition cursor-pointer"
        >
          <ArrowLeft className="w-4 h-4" />
          All videos
        </button>
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 md:p-8 space-y-5 shadow-lg">
          <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-4">
            <div className="min-w-0 space-y-1.5">
              <h2 className="text-lg md:text-xl sign-type text-slate-100 break-words">{selected.title || selected.source}</h2>
              <p className="text-xs font-mono text-slate-400 break-all">{selected.source}</p>
              <p className="text-xs font-mono text-slate-500">started {since(selected.startedAt)}</p>
            </div>
            <div className="flex items-center gap-2.5 shrink-0">
              <Badge v={selected} />
              <CancelVideoButton v={selected} onCancel={onCancel} label="Cancel video" />
            </div>
          </div>
          <Bar v={selected} />
          <p className={`text-xs ${selected.error ? 'text-red-300' : 'text-slate-300'}`}>{selected.error || selected.stage}</p>
        </div>
        <div className="space-y-4">
          <h3 className="text-base sign-type text-slate-100">Clips from this video ({clips.length})</h3>
          {clips.length > 0 ? (
            <ClipGallery clips={clips} onDeleteClip={onDeleteClip} onEditClip={onEditClip} />
          ) : (
            <div className="bg-slate-900 border border-slate-800 rounded-xl p-8 text-center text-xs text-slate-400">
              {isVideoRunning(selected) ? 'No clips yet. Each one shows up here as soon as it renders.' : 'This video made no clips.'}
            </div>
          )}
        </div>
      </div>
    );
  }

  const running = videos.filter(isVideoRunning);
  const finished = videos.filter((v) => !isVideoRunning(v));
  return (
    <div className="space-y-8">
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="space-y-1">
          <h2 className="text-2xl sign-type text-white">Videos</h2>
          <p className="text-xs md:text-sm text-slate-400">
            <span className="font-mono text-slate-200">{running.length}</span> being clipped. Start as many as you like: two run at a time and the
            rest wait their turn.
          </p>
        </div>
        <div className="flex flex-wrap gap-2.5 self-start sm:self-auto shrink-0">
          {finished.length > 0 && (
            <button
              type="button"
              onClick={onClearFinished}
              className="px-4 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-100 text-xs font-semibold transition cursor-pointer whitespace-nowrap"
              title="Hide finished videos from this list. Their clips stay in your library."
            >
              Clear finished
            </button>
          )}
          <button
            type="button"
            onClick={onNewVideo}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold transition cursor-pointer whitespace-nowrap"
          >
            <Plus className="w-3.5 h-3.5" />
            Clip another video
          </button>
        </div>
      </div>
      {videos.length === 0 && (
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-8 text-center text-xs md:text-sm text-slate-400">
          No videos yet. Add a link or a file under New clips and press Make clips. Each one shows up here, and the
          form is free again right away for the next video.
        </div>
      )}
      {running.length > 0 && (
        <div className="space-y-4">
          <h3 className="text-base sign-type text-slate-100">Running ({running.length})</h3>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {running.map((v) => (
              <VideoJobCard key={v.jobId} v={v} onOpen={() => onSelect(v.jobId)} onCancel={onCancel} />
            ))}
          </div>
        </div>
      )}
      {finished.length > 0 && (
        <div className="space-y-4">
          <h3 className="text-base sign-type text-slate-100 flex items-center gap-2">
            <Film className="w-4 h-4 text-slate-400" /> Finished ({finished.length})
          </h3>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {finished.map((v) => (
              <VideoJobCard key={v.jobId} v={v} onOpen={() => onSelect(v.jobId)} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
