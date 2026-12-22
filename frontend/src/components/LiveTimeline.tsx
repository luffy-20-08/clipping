'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CheckCircle2, Loader2, Radio, Scissors, SkipForward, XCircle } from 'lucide-react';
import { SUBTITLE_FONTS, SUBTITLE_REGISTRY, TEMPLATE_REGISTRY } from '@/lib/registries';
import { fmtTime } from './TrimBar';
import { NO_REASON, errorText, requestJson } from '@/lib/errors';

interface Mark {
  id: string;
  start: number;
  end: number;
  title: string;
  source: string;
  duration?: number;
}

interface ManualReq {
  id: string;
  start: number;
  end: number;
  template: string | null;
  subtitle_style: string | null;
  status: 'waiting' | 'working' | 'done' | 'failed';
  stage: string;
  clip_id: string | null;
  error: string | null;
}

interface TimelineData {
  job_id: string;
  live: boolean;
  duration: number;
  clips: Mark[];
  manual: ManualReq[];
  pad_sec: number;
}

interface LiveTimelineProps {
  apiBase: string;
  jobId: string;
  /** The stream is still being recorded: the timeline grows. */
  live: boolean;
  /** A clip made from the timeline is ready (refresh the clip lists). */
  onClipMade?: (clipId: string) => void;
  notify?: (type: 'success' | 'error' | 'info', title: string, message?: string) => void;
}

const THUMBS = 18;
const VIEW_PAD = 20; // seconds shown around the selection in the fine-tune bar
const MAX_SEL = 180;

/**
 * The whole recording of a live session as a timeline: every clip made so far is marked on it,
 * any part can be watched, and any part can be turned into a clip with the layout and caption
 * style you pick (a moment the AI missed, or one between its clips).
 */
export default function LiveTimeline({ apiBase, jobId, live, onClipMade, notify }: LiveTimelineProps) {
  const [data, setData] = useState<TimelineData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sel, setSel] = useState<[number, number] | null>(null);
  const [view, setView] = useState<[number, number] | null>(null);
  const [template, setTemplate] = useState('auto');
  const [style, setStyle] = useState('auto');
  const [sending, setSending] = useState(false);
  const [previewKey, setPreviewKey] = useState(0);
  const overviewRef = useRef<HTMLDivElement | null>(null);
  const detailRef = useRef<HTMLDivElement | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const drag = useRef<{ kind: 'new' | 'start' | 'end' | 'move'; bar: 'overview' | 'detail'; t0: number; v0: [number, number] } | null>(null);
  const announced = useRef<Set<string>>(new Set());
  const loadedOnce = useRef(false);
  const base = `${apiBase}/api/live/${encodeURIComponent(jobId)}`;

  const load = useCallback(async () => {
    try {
      const d = await requestJson(`${base}/timeline`);
      setData(d);
      setError(null);
      for (const m of d.manual as ManualReq[]) {
        if (announced.current.has(m.id)) continue;
        if (!loadedOnce.current) {
          // finished before this page opened: not news
          if (m.status === 'done' || m.status === 'failed') announced.current.add(m.id);
          continue;
        }
        if (m.status === 'done' && m.clip_id) {
          announced.current.add(m.id);
          notify?.('success', 'Your clip is ready', `${fmtTime(m.start, false)} to ${fmtTime(m.end, false)} of the stream`);
          onClipMade?.(m.clip_id);
        } else if (m.status === 'failed') {
          announced.current.add(m.id);
          notify?.('error', 'Could not make your clip', m.error || NO_REASON);
        }
      }
      loadedOnce.current = true;
    } catch (e) {
      setError(errorText(e));
    }
  }, [base, notify, onClipMade]);

  useEffect(() => {
    const t = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(t);
  }, [load]);

  const working = (data?.manual || []).some((m) => m.status === 'waiting' || m.status === 'working');
  useEffect(() => {
    if (!live && !working) return;
    const id = window.setInterval(() => void load(), working ? 3000 : 10000);
    return () => window.clearInterval(id);
  }, [live, working, load]);

  const dur = data?.duration || 0;
  const step = dur > 3600 ? 10 : 1;
  const thumbs = useMemo(
    () => (dur ? Array.from({ length: THUMBS }, (_, i) => Math.floor((((i + 0.5) / THUMBS) * dur) / step) * step) : []),
    [dur, step],
  );
  const viewThumbs = useMemo(() => {
    if (!view) return [];
    const n = 10;
    return Array.from({ length: n }, (_, i) => Math.floor(view[0] + ((i + 0.5) / n) * (view[1] - view[0])));
  }, [view]);

  const setSelection = (s: [number, number], fitView = true) => {
    const a = Math.max(0, Math.min(s[0], s[1]));
    const b = Math.min(dur, Math.max(s[0], s[1]));
    const clamped: [number, number] = [Math.round(a * 10) / 10, Math.round(Math.min(b, a + MAX_SEL) * 10) / 10];
    setSel(clamped);
    if (fitView) {
      const v: [number, number] = [Math.max(0, clamped[0] - VIEW_PAD), Math.min(dur, clamped[1] + VIEW_PAD)];
      setView(v);
      setPreviewKey((k) => k + 1);
    }
  };

  const tAt = (bar: 'overview' | 'detail', clientX: number) => {
    const el = bar === 'overview' ? overviewRef.current : detailRef.current;
    const r = el?.getBoundingClientRect();
    if (!r) return 0;
    const f = Math.max(0, Math.min(1, (clientX - r.left) / r.width));
    if (bar === 'overview') return f * dur;
    const [a, b] = view || [0, dur];
    return a + f * (b - a);
  };

  const down = (ev: React.PointerEvent, bar: 'overview' | 'detail', kind: 'new' | 'start' | 'end' | 'move') => {
    ev.preventDefault();
    ev.stopPropagation();
    (ev.currentTarget as HTMLElement).setPointerCapture?.(ev.pointerId);
    const t = tAt(bar, ev.clientX);
    drag.current = { kind, bar, t0: t, v0: sel || [t, t] };
    videoRef.current?.pause();
    if (kind === 'new') setSel([t, t]);
  };

  const move = (ev: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const t = tAt(d.bar, ev.clientX);
    const [a0, b0] = d.v0;
    let a = a0;
    let b = b0;
    if (d.kind === 'new') {
      a = Math.min(d.t0, t);
      b = Math.max(d.t0, t);
    } else if (d.kind === 'start') a = Math.min(t, b0 - 1);
    else if (d.kind === 'end') b = Math.max(t, a0 + 1);
    else {
      const len = b0 - a0;
      a = Math.max(0, Math.min(dur - len, a0 + (t - d.t0)));
      b = a + len;
    }
    setSel([Math.max(0, a), Math.min(dur, b)]);
    // fine-tune bar: show the frame under the handle
    if (d.bar === 'detail' && view && videoRef.current) {
      const at = d.kind === 'end' ? b : a;
      videoRef.current.currentTime = Math.max(0, at - view[0]);
    }
  };

  const up = () => {
    const d = drag.current;
    drag.current = null;
    if (!d || !sel) return;
    if (d.kind === 'new' && sel[1] - sel[0] < 2) {
      // a click: select 20 s around it
      setSelection([Math.max(0, sel[0] - 10), Math.min(dur, sel[0] + 10)]);
      return;
    }
    // overview drags (and fine-tune handles past the shown part) load a new preview
    const outside = view && (sel[0] < view[0] || sel[1] > view[1]);
    if (d.bar === 'overview' || outside) setSelection(sel);
    else setSel([Math.round(sel[0] * 10) / 10, Math.round(sel[1] * 10) / 10]);
  };

  // Play only the selection, in the preview of the shown part.
  useEffect(() => {
    const v = videoRef.current;
    if (!v || !sel || !view) return;
    const onTime = () => {
      if (v.currentTime + view[0] >= sel[1] - 0.05 && !v.paused) v.currentTime = Math.max(0, sel[0] - view[0]);
    };
    v.addEventListener('timeupdate', onTime);
    return () => v.removeEventListener('timeupdate', onTime);
  }, [sel, view]);

  const playSel = () => {
    const v = videoRef.current;
    if (!v || !sel || !view) return;
    v.currentTime = Math.max(0, sel[0] - view[0]);
    void v.play();
  };

  const lastPart = (sec: number) => setSelection([Math.max(0, dur - sec), dur]);

  const makeClip = async () => {
    if (!sel || sending) return;
    setSending(true);
    try {
      await requestJson(`${base}/clip`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ start: sel[0], end: sel[1], template, subtitle_style: style }),
      });
      notify?.('info', 'Making your clip', `${fmtTime(sel[0], false)} to ${fmtTime(sel[1], false)}. It shows up with the other clips when ready.`);
      await load();
    } catch (e) {
      notify?.('error', 'Could not start the clip', errorText(e));
    } finally {
      setSending(false);
    }
  };

  const pct = (t: number, range: [number, number]) => `${((t - range[0]) / Math.max(0.001, range[1] - range[0])) * 100}%`;
  const all: [number, number] = [0, dur || 1];

  if (error && !data) {
    return (
      <div className="bg-neutral-900/60 border border-neutral-800 rounded-xl p-6 text-xs text-neutral-400">
        Timeline unavailable: {error}
      </div>
    );
  }
  if (!data) return <div className="h-40 bg-neutral-800/80 animate-pulse rounded-xl" />;

  const marks = [
    ...data.clips.map((c) => ({ ...c, kind: c.source === 'manual' ? 'manual' : 'ai' })),
    ...data.manual
      .filter((m) => m.status !== 'done')
      .map((m) => ({ id: m.id, start: m.start, end: m.end, title: m.stage, source: 'pending', kind: m.status === 'failed' ? 'failed' : 'pending' })),
  ];
  const markClass: Record<string, string> = {
    ai: 'bg-[var(--sign)]/80 border-[var(--sign)]',
    manual: 'bg-orange-500/80 border-orange-300',
    pending: 'bg-amber-400/60 border-amber-300 animate-pulse',
    failed: 'bg-rose-500/60 border-rose-300',
  };

  return (
    <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-base sign-type text-slate-100 flex items-center gap-2">
            <Scissors className="w-4 h-4 text-slate-300" /> Stream timeline
            {data.live && (
              <span className="inline-flex items-center gap-1 text-xs font-bold text-rose-300 bg-rose-500/15 px-2 py-0.5 rounded-xl">
                <Radio className="w-3 h-3" /> LIVE
              </span>
            )}
          </h3>
          <p className="text-xs text-slate-400">
            Drag over any part to clip it yourself. <span className="text-slate-300">Blue</span> = clips the AI made,{' '}
            <span className="text-orange-400">yellow</span> = yours.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs font-mono text-slate-400">{fmtTime(dur, false)} recorded</span>
          {data.live && (
            <>
              <button type="button" onClick={() => lastPart(30)} className="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-slate-200 cursor-pointer inline-flex items-center gap-1">
                <SkipForward className="w-3 h-3" /> Last 30 s
              </button>
              <button type="button" onClick={() => lastPart(60)} className="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-slate-200 cursor-pointer">
                Last 60 s
              </button>
            </>
          )}
        </div>
      </div>

      {/* Overview: the whole recording */}
      <div
        ref={overviewRef}
        onPointerDown={(e) => down(e, 'overview', 'new')}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={up}
        className="relative h-20 rounded-xl overflow-hidden bg-neutral-950 border border-neutral-800 cursor-crosshair select-none touch-none"
      >
        <div className="absolute inset-0 flex pointer-events-none">
          {thumbs.map((t, i) => (
            // eslint-disable-next-line @next/next/no-img-element
            <img key={`${i}-${t}`} src={`${base}/frame?t=${t}&w=160`} alt="" loading="lazy" className="h-full flex-1 min-w-0 object-cover opacity-60" draggable={false} />
          ))}
        </div>
        {marks.map((m) => (
          <button
            key={m.id}
            type="button"
            title={`${m.title || 'Clip'} (${fmtTime(m.start, false)} to ${fmtTime(m.end, false)})`}
            onPointerDown={(ev) => {
              ev.stopPropagation();
              setSelection([m.start, m.end]);
            }}
            className={`absolute bottom-0 h-3 border-t-2 cursor-pointer ${markClass[m.kind]}`}
            style={{ left: pct(m.start, all), width: `max(4px, calc(${pct(m.end, all)} - ${pct(m.start, all)}))` }}
          />
        ))}
        {sel && (
          <div
            className="absolute inset-y-0 bg-[var(--sign)]/15 border-x-2 border-[var(--sign)] pointer-events-none"
            style={{ left: pct(sel[0], all), width: `max(3px, calc(${pct(sel[1], all)} - ${pct(sel[0], all)}))` }}
          />
        )}
        {data.live && <div className="absolute inset-y-0 right-0 w-1 bg-rose-500 animate-pulse pointer-events-none" />}
      </div>
      <div className="flex justify-between text-xs font-mono text-neutral-500 -mt-2">
        <span>0:00</span>
        <span>{fmtTime(dur / 2, false)}</span>
        <span>{fmtTime(dur, false)}</span>
      </div>

      {sel && view && (
        <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_300px] gap-6">
          <div className="space-y-3 min-w-0">
            <div className="relative bg-black rounded-xl overflow-hidden aspect-video">
              <video
                key={previewKey}
                ref={videoRef}
                onError={() => notify?.('error', 'The preview could not be played', 'This part may not be saved yet. Wait a few seconds or pick another part. If it stays like this, check that the backend is on.')}
                src={`${base}/preview?start=${view[0].toFixed(1)}&end=${view[1].toFixed(1)}`}
                controls
                playsInline
                preload="auto"
                onLoadedMetadata={(ev) => {
                  (ev.target as HTMLVideoElement).currentTime = Math.max(0, sel[0] - view[0]);
                }}
                className="w-full h-full object-contain"
              />
            </div>
            {/* Fine-tune: the selection with some seconds around it */}
            <div
              ref={detailRef}
              onPointerMove={move}
              onPointerUp={up}
              onPointerCancel={up}
              className="relative h-14 rounded-xl overflow-hidden bg-neutral-950 border border-neutral-800 select-none touch-none"
            >
              <div className="absolute inset-0 flex pointer-events-none">
                {viewThumbs.map((t, i) => (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img key={`${i}-${t}`} src={`${base}/frame?t=${t}&w=160`} alt="" className="h-full flex-1 min-w-0 object-cover opacity-70" draggable={false} />
                ))}
              </div>
              <div className="absolute inset-y-0 left-0 bg-neutral-950/75 pointer-events-none" style={{ width: pct(Math.max(view[0], sel[0]), view) }} />
              <div className="absolute inset-y-0 right-0 bg-neutral-950/75 pointer-events-none" style={{ left: pct(Math.min(view[1], sel[1]), view) }} />
              <div
                onPointerDown={(e) => down(e, 'detail', 'move')}
                className="absolute inset-y-0 border-y-2 border-[var(--sign)] cursor-grab active:cursor-grabbing"
                style={{ left: pct(sel[0], view), width: `calc(${pct(sel[1], view)} - ${pct(sel[0], view)})` }}
              />
              {(['start', 'end'] as const).map((k) => (
                <div
                  key={k}
                  onPointerDown={(e) => down(e, 'detail', k)}
                  className="absolute inset-y-0 w-4 -ml-2 flex items-center justify-center cursor-ew-resize group"
                  style={{ left: pct(k === 'start' ? sel[0] : sel[1], view) }}
                  aria-label={k === 'start' ? 'Clip start' : 'Clip end'}
                >
                  <span className="w-3 h-full bg-blue-500 group-hover:bg-blue-400 rounded-xl flex items-center justify-center">
                    <span className="w-0.5 h-5 bg-white/80 rounded-xl" />
                  </span>
                </div>
              ))}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="font-mono text-slate-300">
                {fmtTime(sel[0])} → {fmtTime(sel[1])} · <span className="text-slate-100 font-bold">{(sel[1] - sel[0]).toFixed(1)} s</span>
              </span>
              <button type="button" onClick={playSel} className="text-slate-300 hover:text-slate-300 font-semibold cursor-pointer">
                Play the selection
              </button>
            </div>
          </div>

          <div className="space-y-4">
            <label className="block space-y-1.5">
              <span className="text-xs font-bold text-slate-200">Layout</span>
              <select
                value={template}
                onChange={(e) => setTemplate(e.target.value)}
                className="w-full bg-slate-950/70 border border-slate-800 rounded-xl px-3 py-2 text-xs text-slate-100 focus:outline-none focus:ring-2 focus:ring-[var(--sign)]"
              >
                <option value="auto">Smart Auto (picks for this moment)</option>
                <option value="reel">Reel format (facecam + gameplay, hook caption)</option>
                {TEMPLATE_REGISTRY.filter((t) => t.id !== 'auto').map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </select>
            </label>
            <div className="space-y-1.5">
              <span className="text-xs font-bold text-neutral-200">Caption style</span>
              <div className="grid grid-cols-2 gap-2 max-h-48 overflow-y-auto pr-1">
                {[{ id: 'auto', name: 'Auto' }, ...SUBTITLE_REGISTRY].map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => setStyle(s.id)}
                    className={`px-2 py-1.5 rounded-xl border text-xs font-bold truncate cursor-pointer transition-colors ${
                      style === s.id ? 'border-[var(--sign)] bg-[var(--sign)]/15 text-slate-100' : 'border-slate-800 text-slate-300 hover:border-slate-600'
                    }`}
                    style={{ fontFamily: SUBTITLE_FONTS[s.id] }}
                  >
                    {s.name}
                  </button>
                ))}
              </div>
            </div>
            <button
              type="button"
              onClick={() => void makeClip()}
              disabled={sending || sel[1] - sel[0] < 3}
              className="w-full inline-flex items-center justify-center gap-2 px-4 py-3 rounded-xl bg-blue-600 text-white text-xs font-bold shadow-lg cursor-pointer disabled:opacity-50"
            >
              {sending ? <Loader2 className="w-4 h-4 animate-spin" /> : <Scissors className="w-4 h-4" />}
              Clip this part ({(sel[1] - sel[0]).toFixed(0)} s)
            </button>
            <p className="text-xs text-neutral-500">
              The clip keeps {Math.round(data.pad_sec)} s extra on each side, so you can still stretch it later with Trim.
            </p>
          </div>
        </div>
      )}

      {data.manual.length > 0 && (
        <div className="space-y-2">
          <h4 className="text-xs font-bold text-neutral-200">Your clips from the timeline</h4>
          {[...data.manual].reverse().map((m) => (
            <div key={m.id} className="flex items-center gap-3 text-xs bg-neutral-950/50 border border-neutral-800 rounded-xl px-3 py-2">
              {m.status === 'done' ? (
                <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
              ) : m.status === 'failed' ? (
                <XCircle className="w-4 h-4 text-rose-400 shrink-0" />
              ) : (
                <Loader2 className="w-4 h-4 text-slate-300 animate-spin shrink-0" />
              )}
              <span className="font-mono text-neutral-300 shrink-0">
                {fmtTime(m.start, false)}–{fmtTime(m.end, false)}
              </span>
              <span className={`truncate ${m.status === 'failed' ? 'text-rose-300' : 'text-neutral-400'}`}>
                {m.status === 'failed' ? m.error : m.stage}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
