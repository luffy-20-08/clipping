'use client';

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Pause, Play, RotateCcw } from 'lucide-react';
import { MEDIA_HELP } from '@/lib/errors';
import { useAgent } from '@/components/agent/AgentContext';

/** 1:02.4 style time for the trim handles. */
export function fmtTime(sec: number, tenths = true): string {
  const s = Math.max(0, sec);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  const secs = tenths ? r.toFixed(1).padStart(4, '0') : String(Math.floor(r)).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${secs}` : `${m}:${secs}`;
}

/**
 * Draws a filmstrip of a video into small frames (canvas, same video seeked step by step).
 * Fails quietly: the bar still works without pictures.
 */
export function useFilmstrip(src: string | null, duration: number, count = 12): string[] {
  const [frames, setFrames] = useState<string[]>([]);
  useEffect(() => {
    if (!src || !duration) return;
    let alive = true;
    const v = document.createElement('video');
    v.crossOrigin = 'anonymous';
    v.muted = true;
    v.preload = 'auto';
    v.src = src;
    const canvas = document.createElement('canvas');
    canvas.width = 96;
    canvas.height = 54;
    const ctx = canvas.getContext('2d');
    const out: string[] = [];
    let i = 0;
    const next = () => {
      if (!alive || i >= count) return;
      v.currentTime = Math.min(duration - 0.1, ((i + 0.5) / count) * duration);
    };
    const onSeeked = () => {
      if (!alive || !ctx) return;
      try {
        const vw = v.videoWidth || 16;
        const vh = v.videoHeight || 9;
        canvas.height = Math.round((96 * vh) / vw);
        ctx.drawImage(v, 0, 0, canvas.width, canvas.height);
        out.push(canvas.toDataURL('image/jpeg', 0.6));
        setFrames([...out]);
      } catch {
        alive = false; // tainted canvas: no filmstrip
        return;
      }
      i += 1;
      next();
    };
    v.addEventListener('seeked', onSeeked);
    v.addEventListener('loadedmetadata', next, { once: true });
    return () => {
      alive = false;
      v.removeEventListener('seeked', onSeeked);
      v.removeAttribute('src');
      v.load();
    };
  }, [src, duration, count]);
  return frames;
}

interface TrimBarProps {
  /** The footage: the clip with the extra seconds around it. */
  src: string;
  duration: number;
  value: [number, number];
  onChange: (v: [number, number]) => void;
  /** The clip's current window, drawn as a faint outline so you can see what changed. */
  original?: [number, number];
  minLength?: number;
  showPlayer?: boolean;
  className?: string;
}

/**
 * Two handles over the footage: drag either end (or the middle, to move both) to trim the clip.
 * The footage is longer than the clip, so dragging a handle outwards makes the clip longer.
 */
export default function TrimBar({
  src,
  duration,
  value,
  onChange,
  original,
  minLength = 1,
  showPlayer = true,
  className = '',
}: TrimBarProps) {
  const { notify } = useAgent();
  const vref = useRef<HTMLVideoElement | null>(null);
  const barRef = useRef<HTMLDivElement | null>(null);
  const drag = useRef<{ kind: 'start' | 'end' | 'move'; x0: number; v0: [number, number] } | null>(null);
  const [playing, setPlaying] = useState(false);
  const [now, setNow] = useState(value[0]);
  const frames = useFilmstrip(src, duration, 14);
  const [s, e] = value;
  const pct = (t: number) => `${(Math.max(0, Math.min(duration, t)) / Math.max(duration, 0.001)) * 100}%`;

  // Keep the player inside the selection and loop it.
  useEffect(() => {
    const v = vref.current;
    if (!v) return;
    const onTime = () => {
      setNow(v.currentTime);
      if (v.currentTime >= e - 0.03 && !v.paused) {
        v.currentTime = s;
      }
    };
    const onPlay = () => setPlaying(true);
    const onPause = () => setPlaying(false);
    v.addEventListener('timeupdate', onTime);
    v.addEventListener('play', onPlay);
    v.addEventListener('pause', onPause);
    return () => {
      v.removeEventListener('timeupdate', onTime);
      v.removeEventListener('play', onPlay);
      v.removeEventListener('pause', onPause);
    };
  }, [vref, s, e]);

  const toTime = useCallback(
    (clientX: number) => {
      const r = barRef.current?.getBoundingClientRect();
      if (!r) return 0;
      return ((clientX - r.left) / r.width) * duration;
    },
    [duration],
  );

  const onPointerDown = (ev: React.PointerEvent, kind: 'start' | 'end' | 'move') => {
    ev.preventDefault();
    ev.stopPropagation();
    (ev.target as HTMLElement).setPointerCapture?.(ev.pointerId);
    drag.current = { kind, x0: ev.clientX, v0: [s, e] };
    vref.current?.pause();
  };

  const onPointerMove = (ev: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const dt = toTime(ev.clientX) - toTime(d.x0);
    let [a, b] = d.v0;
    if (d.kind === 'start') a = Math.max(0, Math.min(b - minLength, a + dt));
    else if (d.kind === 'end') b = Math.min(duration, Math.max(a + minLength, b + dt));
    else {
      const len = b - a;
      a = Math.max(0, Math.min(duration - len, a + dt));
      b = a + len;
    }
    a = Math.round(a * 10) / 10;
    b = Math.round(b * 10) / 10;
    onChange([a, b]);
    const v = vref.current;
    if (v) v.currentTime = d.kind === 'end' ? Math.max(a, b - 0.05) : a;
  };

  const onPointerUp = () => {
    drag.current = null;
  };

  const seekBar = (ev: React.PointerEvent) => {
    if (drag.current) return;
    const v = vref.current;
    if (v) v.currentTime = Math.max(0, Math.min(duration, toTime(ev.clientX)));
  };

  const toggle = () => {
    const v = vref.current;
    if (!v) return;
    if (v.paused) {
      if (v.currentTime < s || v.currentTime >= e - 0.05) v.currentTime = s;
      void v.play();
    } else v.pause();
  };

  const nudge = (which: 0 | 1, by: number) => {
    const [a, b] = value;
    if (which === 0) onChange([Math.max(0, Math.min(b - minLength, Math.round((a + by) * 10) / 10)), b]);
    else onChange([a, Math.min(duration, Math.max(a + minLength, Math.round((b + by) * 10) / 10))]);
  };

  const changed = original && (Math.abs(original[0] - s) > 0.05 || Math.abs(original[1] - e) > 0.05);

  return (
    <div className={`space-y-3 ${className}`}>
      {showPlayer && (
        <div className="relative bg-black rounded-xl overflow-hidden mx-auto max-w-full" style={{ height: '32vh', aspectRatio: '16 / 9' }}>
          <video
            ref={vref}
            onError={() => notify('error', 'This video could not be played', MEDIA_HELP)}
            src={src}
            crossOrigin="anonymous"
            playsInline
            preload="auto"
            onLoadedMetadata={(ev) => {
              (ev.target as HTMLVideoElement).currentTime = s;
            }}
            onClick={toggle}
            className="w-full h-full object-contain cursor-pointer"
          />
        </div>
      )}

      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={toggle}
          className="w-9 h-9 shrink-0 rounded-xl bg-violet-600 hover:bg-violet-700 text-white flex items-center justify-center cursor-pointer"
          aria-label={playing ? 'Pause' : 'Play the trimmed part'}
        >
          {playing ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />}
        </button>
        <div
          ref={barRef}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
          onPointerDown={seekBar}
          className="relative flex-1 h-16 rounded-xl bg-slate-950 border border-slate-800 overflow-hidden select-none touch-none cursor-pointer"
        >
          {/* filmstrip */}
          <div className="absolute inset-0 flex">
            {frames.map((f, i) => (
              // eslint-disable-next-line @next/next/no-img-element
              <img key={i} src={f} alt="" className="h-full flex-1 min-w-0 object-cover opacity-70" draggable={false} />
            ))}
          </div>
          {/* outside the selection: dimmed */}
          <div className="absolute inset-y-0 left-0 bg-slate-950/75" style={{ width: pct(s) }} />
          <div className="absolute inset-y-0 right-0 bg-slate-950/75" style={{ left: pct(e) }} />
          {/* the clip as it is now */}
          {original && (
            <div
              className="absolute inset-y-1 border border-dashed border-cyan-300/70 rounded-xl pointer-events-none"
              style={{ left: pct(original[0]), width: `calc(${pct(original[1])} - ${pct(original[0])})` }}
              title="The clip as it is now"
            />
          )}
          {/* selection */}
          <div
            onPointerDown={(ev) => onPointerDown(ev, 'move')}
            className="absolute inset-y-0 border-y-2 border-[var(--sign)] cursor-grab active:cursor-grabbing"
            style={{ left: pct(s), width: `calc(${pct(e)} - ${pct(s)})` }}
          />
          {/* handles */}
          {(['start', 'end'] as const).map((k) => (
            <div
              key={k}
              onPointerDown={(ev) => onPointerDown(ev, k)}
              className="absolute inset-y-0 w-4 -ml-2 flex items-center justify-center cursor-ew-resize group"
              style={{ left: pct(k === 'start' ? s : e) }}
              role="slider"
              aria-label={k === 'start' ? 'Clip start' : 'Clip end'}
              aria-valuenow={k === 'start' ? s : e}
              tabIndex={0}
              onKeyDown={(ev) => {
                if (ev.key === 'ArrowLeft') nudge(k === 'start' ? 0 : 1, ev.shiftKey ? -1 : -0.1);
                if (ev.key === 'ArrowRight') nudge(k === 'start' ? 0 : 1, ev.shiftKey ? 1 : 0.1);
              }}
            >
              <span className="w-3 h-full bg-violet-500 group-hover:bg-violet-400 rounded-xl shadow-lg flex items-center justify-center">
                <span className="w-0.5 h-6 bg-white/80 rounded-xl" />
              </span>
            </div>
          ))}
          {/* playhead */}
          <div className="absolute inset-y-0 w-0.5 bg-white pointer-events-none" style={{ left: pct(now) }} />
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="font-mono text-slate-300">
          {fmtTime(s)} → {fmtTime(e)} · <span className="text-white font-bold">{(e - s).toFixed(1)} s</span>
          {original && (
            <span className="text-slate-500"> (was {(original[1] - original[0]).toFixed(1)} s)</span>
          )}
        </span>
        <span className="flex items-center gap-2 text-slate-400">
          Drag the ends. Arrow keys move a handle 0.1 s (Shift: 1 s).
          {changed && (
            <button
              type="button"
              onClick={() => original && onChange(original)}
              className="inline-flex items-center gap-1 text-slate-300 hover:text-slate-300 font-semibold cursor-pointer"
            >
              <RotateCcw className="w-3 h-3" /> Reset
            </button>
          )}
        </span>
      </div>
    </div>
  );
}
