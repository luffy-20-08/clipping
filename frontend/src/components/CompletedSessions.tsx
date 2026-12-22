'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { ChevronDown, Clock, Download, Film, HardDrive, History, MessageSquare, Trash2, Video, Zap } from 'lucide-react';
import ClipGallery from '@/components/agent/ClipGallery';
import LiveTimeline from './LiveTimeline';
import type { ClipOutput } from '@/types';
import { MEDIA_HELP, errorText, requestJson } from '@/lib/errors';
import { ErrorNote } from '@/components/agent/ui';

interface SessionRecord {
  job_id: string;
  title: string;
  url: string;
  platform: string;
  folder: string;
  started_at: number | null;
  ended_at: number | null;
  recorded_sec: number | null;
  clip_count: number;
  clip_ids: string[];
  chat_messages: number | null;
  spikes_detected: number | null;
  stop_reason: string;
  recording: { size_bytes: number; duration: number; created_at: string } | null;
}

interface CompletedSessionsProps {
  apiBase: string;
  /** Library clips; a session's clips are matched by id. */
  libraryClips: ClipOutput[];
  /** Changes when a live session finishes, so the list refreshes right away. */
  refreshKey: number;
  onDeleteClip?: (id: string) => void;
  onEditClip?: (clip: ClipOutput, mode?: 'edit' | 'studio') => void;
  onLibraryChanged: () => void;
  notify: (type: 'success' | 'error' | 'info', title: string, message?: string) => void;
}

function hms(sec: number | null | undefined): string {
  const s = Math.max(0, Math.floor(sec || 0));
  return `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}

function gb(bytes: number): string {
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(2)} GB` : `${Math.round(bytes / 1e6)} MB`;
}

function when(s: SessionRecord): string {
  const t = s.started_at ? new Date(s.started_at * 1000) : s.recording ? new Date(s.recording.created_at) : null;
  return t ? t.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '';
}

/**
 * Finished live sessions, kept in the Clips folder: the whole stream recording plus the clips
 * made from it. Nothing here is deleted automatically; each session has its own delete buttons.
 */
export default function CompletedSessions({
  apiBase,
  libraryClips,
  refreshKey,
  onDeleteClip,
  onEditClip,
  onLibraryChanged,
  notify,
}: CompletedSessionsProps) {
  const [sessions, setSessions] = useState<SessionRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setSessions((await requestJson(`${apiBase}/api/sessions`)).sessions || []);
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [apiBase]);

  useEffect(() => {
    const first = setTimeout(load, 0);
    const t = setInterval(load, 30000);
    return () => {
      clearTimeout(first);
      clearInterval(t);
    };
  }, [load, refreshKey]);

  const del = async (s: SessionRecord, what: 'recording' | 'session') => {
    const msg =
      what === 'recording'
        ? `Delete the full stream recording of "${s.title}"${s.recording ? ` (${gb(s.recording.size_bytes)})` : ''}?\n\nIts ${s.clip_count} clip(s) stay. This cannot be undone.`
        : `Delete the whole session "${s.title}"?\n\nThis deletes its ${s.clip_count} clip(s)${s.recording ? ' and the full stream recording' : ''} from your Clips folder. This cannot be undone.`;
    if (!window.confirm(msg)) return;
    // Close this session's player first: Windows cannot delete a file a player still has open.
    if (open === s.job_id) setOpen(null);
    await new Promise((r) => setTimeout(r, 300));
    setBusy(`${s.job_id}:${what}`);
    try {
      const data = await requestJson(`${apiBase}/api/sessions/${encodeURIComponent(s.job_id)}${what === 'recording' ? '/recording' : ''}`, {
        method: 'DELETE',
      });
      notify('success', what === 'recording' ? 'Recording deleted' : 'Session deleted',
        what === 'recording' ? 'The clips from this session are still in your library.' : `${data.clips} clip(s) removed from your Clips folder.`);
      await load();
      onLibraryChanged();
    } catch (e) {
      notify('error', 'Delete failed', errorText(e));
    } finally {
      setBusy(null);
    }
  };

  const total = (sessions || []).reduce((n, s) => n + (s.recording?.size_bytes || 0), 0);

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-2">
        <div>
          <h3 className="text-base sign-type text-neutral-100 flex items-center gap-2">
            <History className="w-4 h-4 text-cyan-400" />
            Completed sessions {sessions ? `(${sessions.length})` : ''}
          </h3>
          <p className="text-xs text-neutral-400">
            Every finished live session with its full stream recording and the clips made from it. Nothing here is
            deleted unless you delete it.
          </p>
        </div>
        {total > 0 && (
          <span className="text-xs font-mono text-neutral-400 flex items-center gap-1.5">
            <HardDrive className="w-3.5 h-3.5" /> recordings use {gb(total)}
          </span>
        )}
      </div>

      {error && <ErrorNote title="Could not load the finished sessions" message={error} onRetry={() => void load()} />}
      {sessions === null && !error && <div className="h-24 bg-neutral-800/80 animate-pulse rounded-xl" />}
      {sessions && sessions.length === 0 && (
        <div className="bg-neutral-900/60 border border-neutral-800 rounded-xl p-6 text-xs text-neutral-400">
          No finished live sessions yet. When a live stream ends or you press Stop, it shows up here.
        </div>
      )}

      <div className="space-y-4">
        {(sessions || []).map((s) => {
          const isOpen = open === s.job_id;
          const clips = libraryClips.filter((c) => s.clip_ids.includes(c.id));
          const length = s.recorded_sec || s.recording?.duration || 0;
          return (
            <motion.div
              key={s.job_id}
              layout
              className="bg-neutral-900/60 border border-neutral-800 rounded-xl overflow-hidden"
            >
              <div className="p-6 space-y-4">
                <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
                  <button
                    type="button"
                    onClick={() => setOpen(isOpen ? null : s.job_id)}
                    className="min-w-0 text-left space-y-1 cursor-pointer group"
                  >
                    <p className="text-sm font-semibold text-neutral-100 truncate flex items-center gap-2 group-hover:text-cyan-300 transition-colors">
                      <ChevronDown className={`w-4 h-4 shrink-0 transition-transform ${isOpen ? 'rotate-180' : ''}`} />
                      {s.title}
                    </p>
                    <p className="text-xs font-mono text-neutral-500 truncate">
                      {when(s)}
                      {s.platform ? ` · ${s.platform}` : ''}
                      {s.stop_reason ? ` · ${s.stop_reason}` : ''}
                    </p>
                  </button>
                  <div className="flex flex-wrap gap-2.5 shrink-0">
                    {s.recording && (
                      <a
                        href={`${apiBase}/api/sessions/${encodeURIComponent(s.job_id)}/recording?download=1`}
                        className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold transition"
                      >
                        <Download className="w-3.5 h-3.5" /> Recording
                      </a>
                    )}
                    {s.recording && (
                      <button
                        type="button"
                        onClick={() => void del(s, 'recording')}
                        disabled={busy !== null}
                        className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-800 hover:bg-rose-500/20 border border-slate-700 hover:border-rose-500/40 hover:text-rose-300 text-slate-300 text-xs font-semibold transition cursor-pointer disabled:opacity-50"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                        {busy === `${s.job_id}:recording` ? 'Deleting...' : 'Delete recording'}
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => void del(s, 'session')}
                      disabled={busy !== null}
                      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-rose-500/40 text-rose-300 hover:bg-rose-500/15 text-xs font-semibold transition cursor-pointer disabled:opacity-50"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      {busy === `${s.job_id}:session` ? 'Deleting...' : 'Delete session'}
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs font-mono text-slate-300">
                  <span className="flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2.5">
                    <Clock className="w-3.5 h-3.5 text-slate-500 shrink-0" /> {length ? hms(length) : '-'} streamed
                  </span>
                  <span className="flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2.5">
                    <Film className="w-3.5 h-3.5 text-slate-500 shrink-0" /> {s.clip_count} clips
                  </span>
                  <span className="flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2.5">
                    <Video className="w-3.5 h-3.5 text-slate-500 shrink-0" />
                    {s.recording ? `recording ${gb(s.recording.size_bytes)}` : 'no recording kept'}
                  </span>
                  <span className="flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2.5">
                    {s.chat_messages != null ? (
                      <>
                        <MessageSquare className="w-3.5 h-3.5 text-slate-500 shrink-0" /> {s.chat_messages} msgs
                      </>
                    ) : (
                      <>
                        <Zap className="w-3.5 h-3.5 text-slate-500 shrink-0" /> {s.spikes_detected != null ? `${s.spikes_detected} spikes` : 'finished'}
                      </>
                    )}
                  </span>
                </div>
              </div>

              <AnimatePresence initial={false}>
                {isOpen && (
                  <motion.div
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: 'auto', opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    transition={{ duration: 0.25 }}
                    className="overflow-hidden border-t border-neutral-800"
                  >
                    <div className="p-6 space-y-6">
                      {s.recording ? (
                        <div className="space-y-4">
                          <LiveTimeline
                            apiBase={apiBase}
                            jobId={s.job_id}
                            live={false}
                            onClipMade={() => {
                              onLibraryChanged();
                              void load();
                            }}
                            notify={notify}
                          />
                          <details className="group">
                            <summary className="text-xs font-bold text-neutral-300 cursor-pointer hover:text-neutral-100">
                              Watch the full stream recording
                            </summary>
                            <video
                              src={`${apiBase}/api/sessions/${encodeURIComponent(s.job_id)}/recording`}
                              onError={() => notify('error', 'The recording could not be played', MEDIA_HELP)}
                              controls
                              preload="none"
                              className="mt-3 w-full max-h-[420px] bg-black rounded-xl"
                            />
                          </details>
                        </div>
                      ) : (
                        <p className="text-xs text-neutral-400">
                          The full recording of this session was not kept (sessions from before recordings were saved,
                          or it was deleted). Its clips are below.
                        </p>
                      )}
                      <div className="space-y-2">
                        <h4 className="text-xs font-bold text-neutral-200">Clips from this session ({clips.length})</h4>
                        {clips.length > 0 ? (
                          <ClipGallery
                            clips={clips}
                            onDeleteClip={onDeleteClip}
                            onEditClip={onEditClip}
                          />
                        ) : (
                          <p className="text-xs text-neutral-500">No clips from this session.</p>
                        )}
                      </div>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.div>
          );
        })}
      </div>
    </div>
  );
}
