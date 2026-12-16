'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import type { InsightsItem, InsightsPlatform } from '@/types';

/**
 * Interactive chart for the Insights page: one bar per posted video (by publish date), or the
 * running total per platform over time. Hover / focus shows the numbers, a click opens the video.
 * Plain SVG, no chart library. Colours: rose = YouTube, azure = Instagram (checked with the
 * dataviz palette validator in both themes; rose next to magenta was too close to tell apart).
 */

export type ChartMetric = 'views' | 'likes' | 'comments' | 'shares' | 'saved' | 'watch_minutes';
type Mode = 'each' | 'total';

const METRICS: { key: ChartMetric; label: string; hint: string }[] = [
  { key: 'views', label: 'Views', hint: 'Times the video was played' },
  { key: 'likes', label: 'Likes', hint: 'Likes' },
  { key: 'comments', label: 'Comments', hint: 'Comments' },
  { key: 'shares', label: 'Shares', hint: 'Instagram only: times the Reel was shared' },
  { key: 'saved', label: 'Saves', hint: 'Instagram only: times the Reel was saved' },
  { key: 'watch_minutes', label: 'Watch time', hint: 'YouTube only: minutes watched (YouTube Analytics)' },
];

const SERIES: Record<InsightsPlatform, { label: string; color: string }> = {
  youtube: { label: 'YouTube', color: 'var(--color-rose-500)' },
  instagram: { label: 'Instagram', color: 'var(--color-violet-500)' },
};

const HEIGHT = 260;
const PAD = { top: 16, right: 16, bottom: 28, left: 48 };
const compact = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 });
const full = new Intl.NumberFormat();

function fmtValue(metric: ChartMetric, v: number) {
  if (metric === 'watch_minutes') return v >= 60 ? `${(v / 60).toFixed(1)} h` : `${Math.round(v)} min`;
  return full.format(Math.round(v));
}

function shortDate(t: number) {
  return new Date(t).toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

/** 0 .. a round number at or above max, with ~4 steps */
function niceTicks(max: number): number[] {
  if (max <= 0) return [0, 1];
  const raw = max / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const ticks: number[] = [];
  for (let v = 0; v < max + step * 0.999; v += step) ticks.push(v);
  return ticks;
}

interface Point {
  item: InsightsItem;
  t: number;
  value: number;
}

interface Props {
  /** already filtered by the page's platform / "From AutoShorts only" chips */
  items: InsightsItem[];
  /** metrics that need a permission the platform has not given (shown as locked) */
  lockedNote?: (metric: ChartMetric) => string | null;
}

export default function InsightsChart({ items, lockedNote }: Props) {
  const [metric, setMetric] = useState<ChartMetric>('views');
  const [mode, setMode] = useState<Mode>('each');
  const [hover, setHover] = useState<number | null>(null);
  const [width, setWidth] = useState(720);
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(320, Math.round(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const points: Point[] = useMemo(
    () =>
      items
        .filter((i) => i.published_at && typeof i[metric] === 'number')
        .map((i) => ({ item: i, t: new Date(i.published_at as string).getTime(), value: i[metric] as number }))
        .sort((a, b) => a.t - b.t),
    [items, metric],
  );
  const platforms = useMemo(
    () => (['youtube', 'instagram'] as InsightsPlatform[]).filter((p) => points.some((pt) => pt.item.platform === p)),
    [points],
  );

  // running totals: one stepped series per platform, a point at every post
  const totals = useMemo(() => {
    const out: Record<string, { t: number; v: number; item: InsightsItem }[]> = {};
    for (const p of platforms) {
      let acc = 0;
      out[p] = points.filter((pt) => pt.item.platform === p).map((pt) => ({ t: pt.t, v: (acc += pt.value), item: pt.item }));
    }
    return out;
  }, [points, platforms]);

  const plotW = width - PAD.left - PAD.right;
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const maxV =
    mode === 'each'
      ? Math.max(0, ...points.map((p) => p.value))
      : Math.max(0, ...platforms.map((p) => totals[p].at(-1)?.v ?? 0));
  const ticks = niceTicks(maxV);
  const top = ticks[ticks.length - 1] || 1;
  const y = (v: number) => PAD.top + plotH - (v / top) * plotH;

  // each-video mode: evenly spaced columns in publish order
  const step = points.length ? plotW / points.length : plotW;
  const barW = Math.max(3, Math.min(28, step - 2));
  const colX = (i: number) => PAD.left + step * i + step / 2;

  // running-total mode: real time axis
  const t0 = points[0]?.t ?? 0;
  const t1 = points.at(-1)?.t ?? 1;
  const span = t1 - t0 || 86400000;
  const tx = (t: number) => PAD.left + (points.length > 1 && t1 > t0 ? ((t - t0) / span) * plotW : plotW / 2);

  const totalAt = (p: InsightsPlatform, t: number) => {
    let v = 0;
    for (const pt of totals[p] ?? []) if (pt.t <= t) v = pt.v;
    return v;
  };

  const xLabels: { x: number; text: string }[] = useMemo(() => {
    if (!points.length) return [];
    const n = Math.max(2, Math.min(6, Math.floor(plotW / 90)));
    if (mode === 'each') {
      const idx = points.length <= n ? points.map((_, i) => i) : Array.from({ length: n }, (_, k) => Math.round((k * (points.length - 1)) / (n - 1)));
      return [...new Set(idx)].map((i) => ({ x: colX(i), text: shortDate(points[i].t) }));
    }
    if (t1 === t0) return [{ x: tx(t0), text: shortDate(t0) }];
    return Array.from({ length: n }, (_, k) => {
      const t = t0 + (k * span) / (n - 1);
      return { x: tx(t), text: shortDate(t) };
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- colX / tx derive from these
  }, [points, mode, plotW, t0, t1, span]);

  const onMove = (e: React.MouseEvent<SVGRectElement>) => {
    if (!points.length) return;
    const rect = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
    const mx = e.clientX - rect.left;
    if (mode === 'each') {
      setHover(Math.max(0, Math.min(points.length - 1, Math.floor((mx - PAD.left) / step))));
    } else {
      let best = 0;
      points.forEach((p, i) => {
        if (Math.abs(tx(p.t) - mx) < Math.abs(tx(points[best].t) - mx)) best = i;
      });
      setHover(best);
    }
  };

  const open = (it: InsightsItem) => it.url && window.open(it.url, '_blank', 'noopener,noreferrer');
  const h = hover !== null && hover < points.length ? points[hover] : null;
  const hx = h ? (mode === 'each' ? colX(hover as number) : tx(h.t)) : 0;

  const chip = (active: boolean) =>
    `px-3 py-1.5 rounded-xl text-xs font-semibold cursor-pointer transition-colors ${
      active ? 'bg-violet-500/20 text-violet-200 border border-violet-500/40' : 'text-slate-400 hover:text-slate-200 border border-slate-800'
    }`;
  const metricLabel = METRICS.find((m) => m.key === metric)?.label ?? '';
  const note = lockedNote?.(metric);

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h3 className="text-sm font-bold text-white">{mode === 'each' ? `${metricLabel} per video` : `${metricLabel} over time`}</h3>
        <div className="flex flex-wrap items-center gap-2">
          {METRICS.map((m) => (
            <button key={m.key} onClick={() => { setMetric(m.key); setHover(null); }} className={chip(metric === m.key)} title={m.hint}>
              {m.label}
            </button>
          ))}
          <span className="w-px h-5 bg-slate-800 mx-1" />
          <button onClick={() => { setMode('each'); setHover(null); }} className={chip(mode === 'each')} title="One bar per video, oldest on the left">
            Each video
          </button>
          <button onClick={() => { setMode('total'); setHover(null); }} className={chip(mode === 'total')} title="Everything added up, by publish date">
            Running total
          </button>
        </div>
      </div>

      {platforms.length > 1 && (
        <div className="flex items-center gap-4 text-xs text-slate-300">
          {platforms.map((p) => (
            <span key={p} className="inline-flex items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-xl" style={{ background: SERIES[p].color }} />
              {SERIES[p].label}
            </span>
          ))}
        </div>
      )}

      <div ref={boxRef} className="relative" onMouseLeave={() => setHover(null)}>
        {points.length === 0 ? (
          <div className="h-[260px] flex items-center justify-center rounded-xl border border-slate-800 bg-slate-950/40 p-6 text-center">
            <p className="text-sm text-slate-400 max-w-md">
              {note || `No ${metricLabel.toLowerCase()} numbers for these videos yet. Try another number or platform.`}
            </p>
          </div>
        ) : (
          <svg width={width} height={HEIGHT} role="img" aria-label={`${metricLabel} chart`} className="block select-none">
            {ticks.map((v) => (
              <g key={v}>
                <line x1={PAD.left} x2={width - PAD.right} y1={y(v)} y2={y(v)} className="stroke-slate-800" strokeWidth={1} />
                <text x={PAD.left - 8} y={y(v)} dy="0.32em" textAnchor="end" className="fill-slate-400 font-mono" fontSize={11}>
                  {metric === 'watch_minutes' && v >= 60 ? `${compact.format(v / 60)}h` : compact.format(v)}
                </text>
              </g>
            ))}
            {xLabels.map((l, i) => (
              <text
                key={i}
                x={l.x}
                y={HEIGHT - 8}
                // keep the first / last date inside the chart instead of clipped at its edge
                textAnchor={l.x - PAD.left < 24 ? 'start' : width - PAD.right - l.x < 24 ? 'end' : 'middle'}
                className="fill-slate-400 font-mono"
                fontSize={11}
              >
                {l.text}
              </text>
            ))}

            {mode === 'each' &&
              points.map((p, i) => {
                const x = colX(i) - barW / 2;
                const y0 = y(0);
                const hh = Math.max(p.value > 0 ? 2 : 0, y0 - y(p.value));
                const r = Math.min(4, barW / 2, hh);
                const d = `M${x},${y0} V${y0 - hh + r} Q${x},${y0 - hh} ${x + r},${y0 - hh} H${x + barW - r} Q${x + barW},${y0 - hh} ${x + barW},${y0 - hh + r} V${y0} Z`;
                return (
                  <path
                    key={`${p.item.platform}-${p.item.post_id}`}
                    d={d}
                    fill={SERIES[p.item.platform].color}
                    opacity={hover === null || hover === i ? 1 : 0.35}
                    className="transition-opacity"
                  />
                );
              })}

            {mode === 'total' &&
              platforms.map((p) => {
                const s = totals[p];
                const pts = [`${tx(t0)},${y(0)}`];
                let prev = 0;
                for (const pt of s) {
                  pts.push(`${tx(pt.t)},${y(prev)}`, `${tx(pt.t)},${y(pt.v)}`);
                  prev = pt.v;
                }
                pts.push(`${tx(t1)},${y(prev)}`);
                const last = s.at(-1);
                return (
                  <g key={p}>
                    <polyline points={pts.join(' ')} fill="none" stroke={SERIES[p].color} strokeWidth={2} strokeLinejoin="round" />
                    {last && platforms.length > 1 && (
                      <text x={Math.min(tx(t1), width - PAD.right) - 4} y={y(last.v) - 8} textAnchor="end" className="fill-slate-300" fontSize={11}>
                        {SERIES[p].label}
                      </text>
                    )}
                  </g>
                );
              })}

            {h && (
              <line x1={hx} x2={hx} y1={PAD.top} y2={PAD.top + plotH} className="stroke-slate-500" strokeWidth={1} strokeDasharray="3 3" pointerEvents="none" />
            )}
            {h && mode === 'total' &&
              platforms.map((p) => (
                <circle
                  key={p}
                  cx={hx}
                  cy={y(totalAt(p, h.t))}
                  r={5}
                  fill={SERIES[p].color}
                  className="stroke-slate-950"
                  strokeWidth={2}
                  pointerEvents="none"
                />
              ))}

            {/* one hit area for the whole plot: the nearest video wins, so thin bars are easy to hit */}
            <rect
              x={PAD.left}
              y={PAD.top}
              width={plotW}
              height={plotH}
              fill="transparent"
              className={h?.item.url ? 'cursor-pointer' : undefined}
              onMouseMove={onMove}
              onClick={() => h && open(h.item)}
              tabIndex={0}
              aria-label="Chart: use the left and right arrow keys to step through videos, Enter to open one"
              onFocus={() => setHover((v) => v ?? points.length - 1)}
              onBlur={() => setHover(null)}
              onKeyDown={(e) => {
                if (e.key === 'ArrowRight') setHover((v) => Math.min(points.length - 1, (v ?? -1) + 1));
                else if (e.key === 'ArrowLeft') setHover((v) => Math.max(0, (v ?? points.length) - 1));
                else if (e.key === 'Enter' && h) open(h.item);
                else return;
                e.preventDefault();
              }}
              style={{ outline: 'none' }}
            />
          </svg>
        )}

        {h && (
          <div
            className="pointer-events-none absolute z-10 w-60 rounded-xl border border-slate-700 bg-slate-950/95 p-4 space-y-2 shadow-xl"
            style={{ left: Math.max(0, Math.min(width - 240, hx + 12 > width - 240 ? hx - 252 : hx + 12)), top: PAD.top }}
          >
            {mode === 'each' ? (
              <>
                <p className="text-xs font-semibold text-slate-100 line-clamp-2">{h.item.hook || h.item.title || 'Untitled'}</p>
                <div className="flex items-center gap-2 text-[11px] text-slate-400">
                  <span className="w-2 h-2 rounded-xl" style={{ background: SERIES[h.item.platform].color }} />
                  {SERIES[h.item.platform].label}
                  <span className="font-mono">{shortDate(h.t)}</span>
                </div>
                <p className="text-lg font-extrabold font-mono text-white">
                  {fmtValue(metric, h.value)} <span className="text-xs font-semibold text-slate-400">{metricLabel.toLowerCase()}</span>
                </p>
                {h.item.url && <p className="text-[11px] text-slate-500">Click to open the video</p>}
              </>
            ) : (
              <>
                <p className="text-[11px] font-mono text-slate-400">Up to {shortDate(h.t)}</p>
                {platforms.map((p) => (
                  <div key={p} className="flex items-center justify-between gap-2 text-xs">
                    <span className="inline-flex items-center gap-2 text-slate-300">
                      <span className="w-2 h-2 rounded-xl" style={{ background: SERIES[p].color }} />
                      {SERIES[p].label}
                    </span>
                    <span className="font-mono text-white">{fmtValue(metric, totalAt(p, h.t))}</span>
                  </div>
                ))}
                <p className="text-[11px] text-slate-500 truncate">Latest: {h.item.hook || h.item.title || 'Untitled'}</p>
              </>
            )}
          </div>
        )}
      </div>
      {note && points.length > 0 && <p className="text-[11px] text-amber-300">{note}</p>}
    </section>
  );
}
