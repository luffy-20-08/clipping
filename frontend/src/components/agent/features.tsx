import React from 'react';
import type { FeatureGroupSummary, FeatureInsights } from '@/types';

const num = (v: number | null | undefined, digits = 1) =>
  v === null || v === undefined || Number.isNaN(v) ? null : v.toFixed(digits).replace(/\.0+$/, '');
const pct = (v: number | null | undefined) => (v === null || v === undefined ? null : `${Math.round(v * 100)}%`);
const unit = (v: string | null, u: string) => (v === null ? null : `${v} ${u}`);

/** All eight things the local analysis measures, in words a creator uses. */
export const FEATURE_ROWS: { label: string; read: (g?: FeatureGroupSummary) => string | null }[] = [
  { label: 'Words in the first 3 seconds', read: (g) => num(g?.avg_hook_words) },
  { label: 'Words spoken', read: (g) => num(g?.avg_word_count, 0) },
  { label: 'Cuts per minute', read: (g) => num(g?.avg_cuts_per_minute) },
  { label: 'Length', read: (g) => unit(num(g?.avg_length_seconds), 's') },
  { label: 'Caption words per second', read: (g) => num(g?.avg_caption_density) },
  { label: 'Loudness', read: (g) => unit(num(g?.avg_loudness_lufs), 'LUFS') },
  { label: 'Reels with music', read: (g) => pct(g?.music_present_rate) },
  { label: 'Silence', read: (g) => pct(g?.avg_silence_ratio) },
];

/** Uses only Reels older than 48 hours once there are any, because younger numbers still move. */
export function groupsOf(fi?: FeatureInsights | null): { top?: FeatureGroupSummary; bottom?: FeatureGroupSummary } {
  if (!fi) return {};
  const old = Boolean(fi.eligible_top?.analyzed_count || fi.eligible_bottom?.analyzed_count);
  return old ? { top: fi.eligible_top, bottom: fi.eligible_bottom } : { top: fi.top, bottom: fi.bottom };
}

export function FeatureTable({ insights }: { insights: FeatureInsights }) {
  const { top, bottom } = groupsOf(insights);
  const hook = (g?: FeatureGroupSummary) => g?.sample_hooks?.find(Boolean);
  return (
    <div>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs text-slate-400">
            <th scope="col" className="pb-2 font-semibold">On average</th>
            <th scope="col" className="pb-2 pl-3 text-right font-semibold">Best Reels</th>
            <th scope="col" className="pb-2 pl-3 text-right font-semibold">Weakest Reels</th>
          </tr>
        </thead>
        <tbody>
          {FEATURE_ROWS.map((r) => (
            <tr key={r.label} className="border-t border-slate-800">
              <th scope="row" className="py-2 text-left font-normal text-slate-300">{r.label}</th>
              <td className="py-2 pl-3 text-right font-semibold tabular-nums text-slate-50">{r.read(top) ?? 'No data'}</td>
              <td className="py-2 pl-3 text-right tabular-nums text-slate-300">{r.read(bottom) ?? 'No data'}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {(hook(top) || hook(bottom)) && (
        <dl className="mt-4 grid gap-4 border-t border-slate-800 pt-4 text-sm sm:grid-cols-2">
          {hook(top) && (
            <div>
              <dt className="text-xs font-semibold text-slate-400">A best Reel opens with</dt>
              <dd className="mt-1 text-slate-100">“{hook(top)}”</dd>
            </div>
          )}
          {hook(bottom) && (
            <div>
              <dt className="text-xs font-semibold text-slate-400">A weak Reel opens with</dt>
              <dd className="mt-1 text-slate-100">“{hook(bottom)}”</dd>
            </div>
          )}
        </dl>
      )}
    </div>
  );
}
