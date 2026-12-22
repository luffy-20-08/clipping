'use client';

import React, { useMemo, useState } from 'react';
import Link from 'next/link';
import { ChevronDown, Download, ExternalLink, RefreshCw } from 'lucide-react';
import { getReelsAnalysis, getTrainingReadiness, runReelsAnalysis, syncReelsAnalytics } from '@/lib/api';
import type { ReelsAnalysisItem } from '@/types';
import { useAgent } from './AgentContext';
import AgentShell from './AgentShell';
import { BACKEND_URL } from './constants';
import { FeatureTable } from './features';
import { ReadinessTargets, SampleFolders } from './readiness';
import { EmptyNote, ErrorNote, Panel, Skeleton, Spinner, Switch } from './ui';
import { useLoad } from './useLoad';

const compact = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 });
const NONE = <span className="text-slate-500">No data</span>;
const fixed = (v: number | null | undefined, d = 1, unit = '') =>
  v === null || v === undefined ? NONE : `${v.toFixed(d).replace(/\.0+$/, '')}${unit}`;
const whole = (v: number | null | undefined) => (v === null || v === undefined ? NONE : compact.format(v));

const ORIGIN: Record<string, string> = {
  publish_log: 'Publish log',
  post_queue: 'Post queue',
  samples_metadata: 'Samples folder',
  samples_exports: 'Samples folder',
  clips_library: 'Clip library',
  storage_output: 'Clip library',
  ig_api_cache: 'Your Instagram',
  ig_api_download: 'Your Instagram',
};

const measured = (it: ReelsAnalysisItem) => Boolean(it.analyzed_at) && it.length_seconds != null;

function musicText(it: ReelsAnalysisItem) {
  if (!measured(it) || it.music_present == null) return NONE;
  return it.music_present ? 'Yes' : 'No';
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-slate-400">{label}</dt>
      <dd className="font-semibold tabular-nums text-slate-100">{children}</dd>
    </div>
  );
}

function ReelRow({ it }: { it: ReelsAnalysisItem }) {
  const [open, setOpen] = useState(false);
  const title = it.hook_text || it.hook || it.title || 'Reel without an opening line';
  const panelId = `reel-${it.post_id}`;
  return (
    <li className="border-t border-slate-800 first:border-t-0">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((v) => !v)}
        className="grid w-full cursor-pointer grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 py-3.5 text-left md:grid-cols-[minmax(0,1fr)_6rem_6rem_7rem_7rem_1.25rem]"
      >
        <span className="min-w-0">
          <span className="block truncate text-[0.9375rem] font-semibold text-slate-50">{title}</span>
          <span className="block truncate text-xs text-slate-400">
            {it.analysis_error
              ? 'Could not be measured'
              : measured(it)
              ? `Found in: ${ORIGIN[it.file_origin || ''] || 'this computer'}`
              : 'Video file not found on this computer'}
          </span>
        </span>
        <span className="text-right text-sm tabular-nums text-slate-100">
          {whole(it.views)} <span className="text-xs text-slate-400 md:hidden">views</span>
        </span>
        <span className="hidden text-right text-sm tabular-nums text-slate-300 md:block">{fixed(it.length_seconds, 0, ' s')}</span>
        <span className="hidden text-right text-sm tabular-nums text-slate-300 md:block">{fixed(it.cuts_per_minute, 0)}</span>
        <span className="hidden text-right text-sm text-slate-300 md:block">{musicText(it)}</span>
        <ChevronDown aria-hidden className={`hidden h-5 w-5 text-slate-400 transition-transform md:block ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && (
        <div id={panelId} className="grid gap-6 pb-5 lg:grid-cols-2">
          <div className="space-y-4 text-sm">
            <div>
              <h3 className="text-xs font-semibold text-slate-400">First 3 seconds</h3>
              <p className="mt-1 text-slate-100">{it.hook_text || (measured(it) ? 'Nobody speaks in the first 3 seconds.' : 'Not measured yet.')}</p>
            </div>
            <div>
              <h3 className="text-xs font-semibold text-slate-400">Transcript</h3>
              <p tabIndex={0} className="mt-1 max-h-48 overflow-y-auto whitespace-pre-wrap text-slate-300">
                {it.transcript || (measured(it) ? 'No speech found.' : 'Not measured yet.')}
              </p>
            </div>
            {it.analysis_error && (
              <p role="alert" className="break-words rounded-lg bg-rose-500/10 px-3 py-2 text-rose-300">{it.analysis_error}</p>
            )}
          </div>
          <div className="space-y-4">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm sm:grid-cols-3">
              <Fact label="Length">{fixed(it.length_seconds, 1, ' s')}</Fact>
              <Fact label="Cuts per minute">{fixed(it.cuts_per_minute)}</Fact>
              <Fact label="Caption words per second">{fixed(it.caption_density)}</Fact>
              <Fact label="Loudness">{fixed(it.loudness_lufs, 1, ' LUFS')}</Fact>
              <Fact label="Music">{musicText(it)}</Fact>
              <Fact label="Silence">{it.silence_ratio == null ? NONE : `${Math.round(it.silence_ratio * 100)}%`}</Fact>
              <Fact label="Views">{whole(it.views)}</Fact>
              <Fact label="Reached">{whole(it.reach)}</Fact>
              <Fact label="Average watch time">{fixed(it.avg_watch_sec, 1, ' s')}</Fact>
              <Fact label="Shares">{whole(it.shares)}</Fact>
              <Fact label="Saves">{whole(it.saved)}</Fact>
              <Fact label="Comments">{whole(it.comments)}</Fact>
            </dl>
            <dl className="space-y-2 text-sm">
              <div>
                <dt className="text-xs text-slate-400">Finished Reel</dt>
                <dd className="break-all font-mono text-xs text-slate-300">{it.local_file_path || 'Not on this computer'}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-400">Source video</dt>
                <dd className="break-all font-mono text-xs text-slate-300">{it.source_video_path || 'Not on this computer'}</dd>
              </div>
            </dl>
            {it.url && (
              <a href={it.url} target="_blank" rel="noreferrer" className="btn btn-sm btn-line">
                Open on Instagram <ExternalLink aria-hidden className="h-4 w-4" />
              </a>
            )}
          </div>
        </div>
      )}
    </li>
  );
}

export default function AnalysisWorkspace() {
  const { notify } = useAgent();
  const analysis = useLoad(getReelsAnalysis);
  const readiness = useLoad(getTrainingReadiness);
  const [busy, setBusy] = useState<'measure' | 'numbers' | null>(null);
  const [downloadMissing, setDownloadMissing] = useState(false);
  const [again, setAgain] = useState(false);
  const [query, setQuery] = useState('');

  const items = useMemo(() => analysis.data?.items || [], [analysis.data]);
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter((it) =>
      [it.post_id, it.title, it.hook, it.hook_text, it.transcript].some((v) => (v || '').toLowerCase().includes(q))
    );
  }, [items, query]);

  const reload = () => Promise.all([analysis.reload(), readiness.reload()]);

  const measure = async () => {
    setBusy('measure');
    try {
      const r = await runReelsAnalysis({ download_missing: downloadMissing, force: again });
      const extra = [
        r.skipped ? `${r.skipped} already done` : '',
        r.missing_media ? `${r.missing_media} without a video file` : '',
        r.failed ? `${r.failed} failed` : '',
      ].filter(Boolean);
      notify(
        r.failed ? 'error' : r.total_targets ? 'success' : 'info',
        r.total_targets ? `Measured ${r.analyzed} of ${r.total_targets} Reels` : 'No Reels to measure yet',
        r.total_targets ? extra.join(', ') || undefined : 'Add finished Reels to samples/exports or connect Instagram.'
      );
      await reload();
    } catch (e) {
      notify('error', 'Could not measure the Reels', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const numbers = async () => {
    setBusy('numbers');
    try {
      const r = await syncReelsAnalytics({ refresh: true, analyze_local: false });
      if (r.instagram_state === 'ok') notify('success', 'Numbers updated', `${r.synced_count} Reels checked on Instagram.`);
      else notify('error', 'No new numbers', r.instagram_message || 'Connect Instagram in Settings first.');
      await reload();
    } catch (e) {
      notify('error', 'Could not get the numbers', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const fi = analysis.data?.feature_insights;

  return (
    <AgentShell
      title="Your posted Reels"
      intro="The agent watches and listens to each Reel on this computer. No video or transcript is sent to anyone."
      actions={
        <>
          <button type="button" onClick={() => void numbers()} disabled={busy !== null} className="btn btn-line">
            {busy === 'numbers' ? <Spinner /> : <RefreshCw aria-hidden className="h-4 w-4" />}
            Get new numbers
          </button>
          <button type="button" onClick={() => void measure()} disabled={busy !== null} className="btn btn-main">
            {busy === 'measure' && <Spinner />}
            {busy === 'measure' ? 'Measuring' : 'Measure my Reels'}
          </button>
        </>
      }
    >
      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <Panel
          id="reels"
          title={items.length ? `${items.length} ${items.length === 1 ? 'Reel' : 'Reels'}` : 'Reels'}
          actions={
            items.length > 0 ? (
              <>
                <label className="block">
                  <span className="sr-only">Search Reels by words or ID</span>
                  <input
                    type="search"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder="Search words"
                    className="field w-52"
                  />
                </label>
                <a href={`${BACKEND_URL}/api/reels/analytics/export.csv`} download className="btn btn-line">
                  <Download aria-hidden className="h-4 w-4" /> CSV
                </a>
              </>
            ) : undefined
          }
        >
          {analysis.error && (
            <div className="mb-4">
              <ErrorNote title="Could not load your Reels" message={analysis.error} onRetry={() => void analysis.reload()} />
            </div>
          )}
          {!analysis.data ? (
            !analysis.error && <Skeleton className="h-72" label="Loading Reels" />
          ) : !items.length ? (
            <EmptyNote
              title="No Reels yet"
              action={
                <Link href="/settings" className="btn btn-sm btn-main">
                  Connect Instagram
                </Link>
              }
            >
              Connect Instagram, or put finished Reels in the samples folder and press “Measure my Reels”.
            </EmptyNote>
          ) : !shown.length ? (
            <EmptyNote
              title={`No Reel matches “${query.trim()}”`}
              action={
                <button type="button" onClick={() => setQuery('')} className="btn btn-sm btn-line">
                  Clear search
                </button>
              }
            />
          ) : (
            <>
              <div aria-hidden className="hidden grid-cols-[minmax(0,1fr)_6rem_6rem_7rem_7rem_1.25rem] gap-x-4 pb-2 text-xs font-semibold text-slate-400 md:grid">
                <span>Opening line</span>
                <span className="text-right">Views</span>
                <span className="text-right">Length</span>
                <span className="text-right">Cuts per minute</span>
                <span className="text-right">Music</span>
                <span />
              </div>
              <ul>
                {shown.map((it) => (
                  <ReelRow key={it.post_id} it={it} />
                ))}
              </ul>
            </>
          )}
        </Panel>

        <div className="space-y-6">
          <Panel id="compare" title="Best against weakest">
            {!analysis.data ? (
              analysis.error ? <p className="text-sm text-slate-400">Not loaded.</p> : <Skeleton className="h-56" label="Loading comparison" />
            ) : fi && fi.analyzed_count > 0 ? (
              <FeatureTable insights={fi} />
            ) : (
              <EmptyNote title="Nothing to compare yet">This needs measured Reels that also have Instagram numbers.</EmptyNote>
            )}
          </Panel>

          <Panel id="options" title="How to measure">
            <Switch
              label="Fetch missing videos from my Instagram"
              hint="Only your own Reels, through Instagram's official API, and only when the file is not on this computer."
              checked={downloadMissing}
              onChange={setDownloadMissing}
            />
            <Switch label="Measure everything again" hint="Also redo Reels that are already done." checked={again} onChange={setAgain} />
          </Panel>

          <Panel id="samples" title="What to add">
            {readiness.data ? (
              <div className="space-y-6">
                <ReadinessTargets readiness={readiness.data} />
                <SampleFolders readiness={readiness.data} />
              </div>
            ) : readiness.error ? (
              <ErrorNote title="Could not load the checklist" message={readiness.error} onRetry={() => void readiness.reload()} />
            ) : (
              <Skeleton className="h-48" label="Loading checklist" />
            )}
          </Panel>
        </div>
      </div>
    </AgentShell>
  );
}
