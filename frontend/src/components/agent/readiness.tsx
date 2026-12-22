'use client';

import React from 'react';
import { Check } from 'lucide-react';
import type { TrainingReadiness } from '@/types';

const FRAMES = 30;
const GOAL = 20;

/**
 * The training meter: thirty Reel-shaped frames, one per Reel the agent could learn from.
 * Solid = has two days of numbers, half tone = known but still too young or without numbers.
 */
export function ReelStrip({ readiness }: { readiness: TrainingReadiness }) {
  const ready = Math.min(FRAMES, readiness.counts.reels_with_48h_metrics);
  const known = Math.min(FRAMES, Math.max(ready, readiness.details.total_known_reels));
  const pct = readiness.progress_percent;
  return (
    <div>
      <div
        role="progressbar"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label="Training readiness"
        aria-valuetext={`${pct}% ready. ${readiness.counts.reels_with_48h_metrics} Reels with two days of numbers, ${GOAL} needed.`}
        className="flex gap-[3px]"
      >
        {Array.from({ length: FRAMES }, (_, i) => (
          <span
            key={i}
            aria-hidden
            style={{ animationDelay: `${i * 14}ms` }}
            className={`frame-in aspect-[9/16] min-w-0 flex-1 rounded-[3px] border border-[var(--sign-ink)] ${
              i < ready ? 'bg-[var(--sign-ink)]' : i < known ? 'bg-[var(--sign-ink)]/35' : 'border-[var(--sign-ink)]/40'
            } ${i === GOAL ? 'ml-2' : ''}`}
          />
        ))}
      </div>
      <div aria-hidden className="mt-1.5 flex justify-between text-xs">
        <span>1</span>
        <span className="ml-[30%]">{GOAL} is enough</span>
        <span>{FRAMES} is ideal</span>
      </div>
    </div>
  );
}

export function ReadinessCounts({ readiness }: { readiness: TrainingReadiness }) {
  const c = readiness.counts;
  const rows: { label: string; value: number; missing?: boolean }[] = [
    { label: 'Posted Reels', value: c.posted_reels },
    { label: 'Reels on this computer', value: c.local_reels },
    { label: 'Reels with 48+ hours of numbers', value: c.reels_with_48h_metrics },
    { label: 'Missing the source video', value: c.reels_missing_source_video, missing: true },
    { label: 'Missing a transcript', value: c.reels_missing_transcript, missing: true },
  ];
  return (
    <dl className="text-sm">
      {rows.map((r) => (
        <div key={r.label} className="flex items-baseline justify-between gap-4 border-t border-slate-800 py-2 first:border-t-0">
          <dt className="text-slate-300">{r.label}</dt>
          <dd className={`sign-type text-xl tabular-nums ${r.missing && r.value > 0 ? 'text-amber-400' : 'text-slate-50'}`}>{r.value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function ReadinessTargets({ readiness }: { readiness: TrainingReadiness }) {
  return (
    <ul className="space-y-4">
      {readiness.targets.map((t) => (
        <li key={t.id} className="flex gap-3">
          <span
            aria-hidden
            className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded border ${
              t.met ? 'border-emerald-500 bg-emerald-500 text-slate-950' : 'border-slate-600'
            }`}
          >
            {t.met && <Check className="h-4 w-4" />}
          </span>
          <div className="min-w-0 flex-1 text-sm">
            <p className="flex flex-wrap justify-between gap-x-3 font-semibold text-slate-100">
              <span>
                {t.label}
                <span className="sr-only">{t.met ? ' (done)' : ' (not done yet)'}</span>
              </span>
              <span className="font-normal tabular-nums text-slate-400">
                {t.met ? 'Done' : `${t.current} of ${t.target}${t.ideal_max ? ` to ${t.ideal_max}` : ''}`}
              </span>
            </p>
            {!t.met && t.note && <p className="mt-0.5 text-slate-400">{t.note}</p>}
          </div>
        </li>
      ))}
    </ul>
  );
}

export function SampleFolders({ readiness }: { readiness: TrainingReadiness }) {
  const rows = [
    { path: readiness.samples_folders.exports, text: 'The finished Reels you posted (.mp4). Name each file after its Instagram post ID or link code.' },
    { path: readiness.samples_folders.sources, text: 'The original videos or streams they were cut from.' },
    { path: readiness.samples_folders.metadata, text: 'Optional: a CSV or JSON with captions and posting times.' },
  ];
  return (
    <dl className="space-y-3 text-sm">
      {rows.map((r) => (
        <div key={r.path}>
          <dt className="break-all font-mono text-xs text-slate-100">{r.path}</dt>
          <dd className="mt-0.5 text-slate-400">{r.text}</dd>
        </div>
      ))}
    </dl>
  );
}
