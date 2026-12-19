'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  Camera as Instagram,
  ExternalLink,
  Loader2,
  Lock,
  RefreshCw,
  Send,
  SquarePlay as Youtube,
} from 'lucide-react';
import { getInsights, getYouTubeAuthUrl } from '@/lib/api';
import InsightsChart, { type ChartMetric } from './InsightsChart';
import type { InsightsData, InsightsItem, InsightsPlatform, InsightsPlatformData } from '@/types';

interface InsightsProps {
  apiBase: string;
  notify: (type: 'success' | 'error' | 'info', title: string, message?: string) => void;
  /** opens the Posting page (connect accounts, paste a new Instagram token) */
  onOpenPosting: () => void;
}

type SortKey = 'published_at' | 'views' | 'likes' | 'comments' | 'shares' | 'saved' | 'watch_minutes' | 'avg_view_sec';
type Filter = 'all' | InsightsPlatform;

const PLATFORM_META: Record<InsightsPlatform, { label: string; icon: React.ElementType; color: string }> = {
  youtube: { label: 'YouTube Shorts', icon: Youtube, color: 'text-rose-400' },
  instagram: { label: 'Instagram Reels', icon: Instagram, color: 'text-fuchsia-400' },
};

/** Table columns. `extra` = needs the stats permission (Analytics / insights), so it can be locked. */
const COLUMNS: { key: SortKey; label: string; hint: string; extra?: InsightsPlatform[] }[] = [
  { key: 'views', label: 'Views', hint: 'Times the video was played', extra: ['instagram'] },
  { key: 'likes', label: 'Likes', hint: 'Likes' },
  { key: 'comments', label: 'Comments', hint: 'Comments' },
  { key: 'shares', label: 'Shares', hint: 'Instagram only: times the Reel was shared', extra: ['instagram'] },
  { key: 'saved', label: 'Saves', hint: 'Instagram only: times the Reel was saved', extra: ['instagram'] },
  { key: 'watch_minutes', label: 'Watch time', hint: 'Total minutes watched', extra: ['youtube', 'instagram'] },
  { key: 'avg_view_sec', label: 'Avg view', hint: 'Average seconds watched per view', extra: ['youtube', 'instagram'] },
];

const fmt = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 });
const full = new Intl.NumberFormat();

function num(v: number | null | undefined) {
  return v === null || v === undefined ? null : fmt.format(v);
}

function ago(iso: string, now: number) {
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  return `${Math.floor(s / 3600)} h ago`;
}

function shortDate(iso?: string | null) {
  if (!iso) return '';
  const d = new Date(iso);
  return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

function cellValue(it: InsightsItem, key: SortKey): string | null {
  if (key === 'watch_minutes') {
    const m = it.watch_minutes;
    return m === null || m === undefined ? null : m >= 60 ? `${(m / 60).toFixed(1)} h` : `${Math.round(m)} min`;
  }
  if (key === 'avg_view_sec') {
    const s = it.avg_view_sec;
    if (s === null || s === undefined) return null;
    return it.avg_view_pct ? `${Math.round(s)}s · ${Math.round(it.avg_view_pct)}%` : `${Math.round(s)}s`;
  }
  return num(it[key] as number | null | undefined);
}

function sum(items: InsightsItem[], key: keyof InsightsItem): number | null {
  const vals = items.map((i) => i[key]).filter((v): v is number => typeof v === 'number');
  return vals.length ? vals.reduce((a, b) => a + b, 0) : null;
}

/**
 * Insights: channel / account totals and per-post numbers for clips posted to YouTube Shorts and
 * Instagram Reels, matched back to our clips through the post queue.
 */
interface ReelsReport {
  generated_at: string;
  total_reels: number;
  eligible_48h_reels: number;
  suggested_posting_time: string;
  rule_gate: {
    min_eligible_reels: number;
    min_age_hours: number;
    eligible_count: number;
    total_count: number;
    unlocked: boolean;
    message: string;
  };
  top_reels: { post_id: string; title: string; views?: number | null; reach?: number | null; avg_watch_sec?: number | null; saved?: number | null; shares?: number | null; hook_type?: string; caption_style?: string; duration_sec?: number | null; posting_hour?: number | null }[];
  bottom_reels: { post_id: string; title: string; views?: number | null; reach?: number | null; avg_watch_sec?: number | null; saved?: number | null; shares?: number | null; hook_type?: string; caption_style?: string; duration_sec?: number | null; posting_hour?: number | null }[];
  patterns: {
    top: { common_hook_type?: string | null; avg_duration_sec?: number | null; common_length_bucket?: string | null; common_caption_style?: string | null; common_posting_hours?: number[] };
    bottom: { common_hook_type?: string | null; avg_duration_sec?: number | null; common_length_bucket?: string | null; common_caption_style?: string | null; common_posting_hours?: number[] };
  };
}

export default function Insights({ apiBase, notify, onOpenPosting }: InsightsProps) {
  const [data, setData] = useState<InsightsData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [syncingReport, setSyncingReport] = useState(false);
  const [report, setReport] = useState<ReelsReport | null>(null);
  const [rulesPreview, setRulesPreview] = useState<string>('');
  const [filter, setFilter] = useState<Filter>('all');
  const [onlyOurs, setOnlyOurs] = useState(false);
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'published_at', desc: true });
  const [now, setNow] = useState(() => Date.now());

  const loadReport = useCallback(async () => {
    try {
      const [repRes, rulesRes] = await Promise.all([
        fetch(`${apiBase}/api/reels/analytics/report`),
        fetch(`${apiBase}/api/reels/rules`),
      ]);
      if (repRes.ok) setReport(await repRes.json());
      if (rulesRes.ok) {
        const rj = await rulesRes.json();
        setRulesPreview(rj.content || '');
      }
    } catch {
      /* ignore offline here; main load handles error state */
    }
  }, [apiBase]);

  const load = useCallback(async (refresh: boolean) => {
    setRefreshing(true);
    try {
      setData(await getInsights(refresh));
      setError(null);
    } catch {
      setError('offline');
    } finally {
      setRefreshing(false);
      setNow(Date.now());
    }
    void loadReport();
  }, [loadReport]);

  const syncReelsReport = async () => {
    setSyncingReport(true);
    try {
      const r = await fetch(`${apiBase}/api/reels/analytics/sync`, { method: 'POST' });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
      if (j.report) setReport(j.report);
      await loadReport();
      await load(false);
      notify('success', 'Reels analytics synced', j.report?.rule_gate?.message || 'Saved to SQLite, CSV, and RULES.md.');
    } catch (e) {
      notify('error', 'Sync failed', e instanceof Error ? e.message : String(e));
    } finally {
      setSyncingReport(false);
    }
  };

  useEffect(() => {
    const first = window.setTimeout(() => void load(false), 0);
    const tick = window.setInterval(() => setNow(Date.now()), 30000);
    // the Google sign-in popup posts this when it finishes
    const onMsg = (e: MessageEvent) => e.data === 'autoshorts-social' && void load(true);
    window.addEventListener('message', onMsg);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(tick);
      window.removeEventListener('message', onMsg);
    };
  }, [load]);

  const reconnectYouTube = async (accountId?: string) => {
    try {
      window.open(await getYouTubeAuthUrl(accountId), '_blank', 'width=520,height=680');
      notify('info', 'Sign in to Google in the new window', 'Tick every box Google shows, then come back here.');
    } catch (e) {
      notify('error', 'Could not start the YouTube sign-in', e instanceof Error ? e.message : String(e));
    }
  };

  const rows = useMemo(() => {
    if (!data) return [];
    const all = [...data.youtube.items, ...data.instagram.items].filter(
      (i) => (filter === 'all' || i.platform === filter) && (!onlyOurs || i.clip_id),
    );
    const { key, desc } = sort;
    return all.sort((a, b) => {
      const av = a[key] ?? null;
      const bv = b[key] ?? null;
      if (av === bv) return 0;
      if (av === null) return 1; // empty values always last
      if (bv === null) return -1;
      return (av < bv ? -1 : 1) * (desc ? -1 : 1);
    });
  }, [data, filter, onlyOurs, sort]);

  if (error && !data) {
    return (
      <p className="text-sm text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-xl p-6">
        Could not reach the backend. Start it with <span className="font-mono text-[11px]">.\start.ps1</span> (or{' '}
        <span className="font-mono text-[11px]">backend\venv\Scripts\python.exe backend\run.py</span>) and press Refresh.
      </p>
    );
  }
  if (!data) {
    return (
      <div className="space-y-6">
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="h-44 bg-neutral-800/80 animate-pulse rounded-xl" />
          <div className="h-44 bg-neutral-800/80 animate-pulse rounded-xl" />
        </div>
        <div className="h-80 bg-neutral-800/80 animate-pulse rounded-xl" />
      </div>
    );
  }

  const { youtube: yt, instagram: ig } = data;
  if (!yt.connected && !ig.connected) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-8 space-y-4 text-center">
        <Send className="w-8 h-8 text-violet-400 mx-auto" />
        <div className="space-y-1">
          <h3 className="text-base font-bold text-white">No accounts connected</h3>
          <p className="text-sm text-slate-400">Connect YouTube or Instagram on the Posting page and their numbers show up here.</p>
        </div>
        <button
          onClick={onOpenPosting}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 text-white text-sm font-semibold cursor-pointer"
        >
          Open Posting
        </button>
      </div>
    );
  }

  const extraLocked = (p: InsightsPlatform) => (p === 'youtube' ? yt : ig).analytics?.state !== 'ok';
  const visibleCols = COLUMNS.filter((c) => filter === 'all' || !c.extra || c.extra.includes(filter) || c.key === 'views');
  const ours = (p: InsightsPlatformData) => p.items.filter((i) => i.clip_id);

  const platformCard = (p: InsightsPlatform, d: InsightsPlatformData) => {
    const meta = PLATFORM_META[p];
    const Icon = meta.icon;
    const totals = d.totals || {};
    const kpis: { label: string; value: number | null | undefined; hint: string; locked?: boolean }[] =
      p === 'youtube'
        ? [
            { label: 'Subscribers', value: totals.subscribers, hint: 'Channel subscribers (YouTube rounds big numbers)' },
            { label: 'Channel views', value: totals.views, hint: 'All-time views of every video on the channel' },
            { label: 'Videos', value: totals.videos, hint: 'Public videos on the channel' },
            ours(d).length
              ? { label: 'Views on our clips', value: sum(ours(d), 'views'), hint: 'Views of videos posted from AutoShorts' }
              : { label: 'Latest videos views', value: sum(d.items, 'views'), hint: 'Views of the latest videos listed below' },
          ]
        : [
            { label: 'Followers', value: totals.followers, hint: 'Account followers' },
            { label: 'Posts', value: totals.posts, hint: 'Everything on the account, not only Reels' },
            { label: 'Reel views', value: sum(d.items, 'views'), hint: 'Views of the latest Reels listed below', locked: extraLocked('instagram') },
            { label: 'Reel likes', value: sum(d.items, 'likes'), hint: 'Likes on the latest Reels listed below' },
          ];
    const extra = d.analytics;
    return (
      <section key={`${p}-${d.account_id || 'all'}`} className="rounded-xl border border-slate-800 bg-slate-900 p-6 space-y-5 flex flex-col justify-between">
        <div className="flex items-center gap-2">
          <Icon className={`w-5 h-5 ${meta.color}`} />
          <h3 className="text-sm font-bold text-white">{meta.label}</h3>
          {d.name && <span className="text-xs text-slate-400 truncate">{p === 'instagram' ? `@${d.name}` : d.name}</span>}
        </div>

        {d.state === 'not_connected' ? (
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-800 bg-slate-950/40 p-4">
            <p className="text-sm text-slate-400">Not connected.</p>
            <button onClick={onOpenPosting} className="text-sm font-semibold text-violet-300 hover:text-violet-200 cursor-pointer">
              Connect on Posting
            </button>
          </div>
        ) : d.state !== 'ok' ? (
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4">
            <p className="text-sm text-amber-200 flex-1 min-w-48">{d.message}</p>
            {d.state === 'reconnect' && (
              <button
                onClick={p === 'youtube' ? () => void reconnectYouTube(d.account_id) : onOpenPosting}
                className="px-4 py-2 rounded-xl bg-amber-500/20 hover:bg-amber-500/30 text-amber-100 text-sm font-semibold cursor-pointer"
              >
                Reconnect
              </button>
            )}
          </div>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-4">
              {kpis.map((k) => (
                <div key={k.label} title={k.hint} className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 space-y-1.5">
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">{k.label}</p>
                  {k.locked ? (
                    <p className="flex items-center gap-1.5 text-sm text-slate-500">
                      <Lock className="w-3.5 h-3.5" /> Needs permission
                    </p>
                  ) : (
                    <p className="text-2xl font-extrabold font-mono text-white" title={k.value != null ? full.format(k.value) : undefined}>
                      {num(k.value) ?? '—'}
                    </p>
                  )}
                </div>
              ))}
            </div>
            {extra && extra.state !== 'ok' && (
              <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4">
                <p className="text-xs text-amber-200 flex-1 min-w-48">{extra.message}</p>
                {extra.state === 'reconnect' && (
                  <button
                    onClick={p === 'youtube' ? () => void reconnectYouTube(d.account_id) : onOpenPosting}
                    className="px-4 py-2 rounded-xl bg-amber-500/20 hover:bg-amber-500/30 text-amber-100 text-xs font-semibold cursor-pointer"
                  >
                    {p === 'youtube' ? 'Reconnect YouTube' : 'Update token'}
                  </button>
                )}
                {extra.state === 'api_disabled' && extra.enable_url && (
                  <a
                    href={extra.enable_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-amber-500/20 hover:bg-amber-500/30 text-amber-100 text-xs font-semibold"
                  >
                    Turn it on <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                )}
              </div>
            )}
            {p === 'instagram' && d.token_health && (
              <div className={`rounded-xl border px-3.5 py-2.5 text-xs flex flex-wrap items-center justify-between gap-2 ${
                d.token_health.expired || d.token_health.warning
                  ? 'border-amber-500/40 bg-amber-500/10 text-amber-200'
                  : 'border-slate-800 bg-slate-950/60 text-slate-300'
              }`}>
                <span>
                  Token ({d.token_health.source === 'env' ? '.env' : 'local'}):{' '}
                  {d.token_health.age_days != null
                    ? `${d.token_health.age_days}d old (${d.token_health.expires_in_days}d left of 60d)`
                    : 'age unknown'}
                  {d.token_health.warning ? ` — ${d.token_health.warning}` : ''}
                </span>
              </div>
            )}
          </>
        )}
      </section>
    );
  };

  const chartLockedNote = (m: ChartMetric) => {
    const col = COLUMNS.find((c) => c.key === m);
    const locked = (col?.extra ?? []).filter((p) => (filter === 'all' || filter === p) && (p === 'youtube' ? yt : ig).connected && extraLocked(p));
    if (!locked.length) return null;
    return `${col?.label} for ${locked.map((p) => PLATFORM_META[p].label).join(' and ')} needs an extra permission; see the notice above.`;
  };
  const anyItems = yt.items.length + ig.items.length > 0;
  const multiAccount = (yt.accounts?.length || 0) + (ig.accounts?.length || 0) > 2;
  const toggleSort = (key: SortKey) =>
    setSort((s) => (s.key === key ? { key, desc: !s.desc } : { key, desc: true }));
  const chip = (active: boolean) =>
    `px-3.5 py-2 rounded-xl text-xs font-semibold cursor-pointer transition-colors ${
      active ? 'bg-blue-600 text-white border border-blue-500' : 'bg-slate-950/60 text-slate-400 hover:text-slate-100 border border-slate-800'
    }`;

  return (
    <div className="space-y-8">
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 flex flex-wrap items-center justify-end gap-4">
        <div className="flex flex-wrap items-center gap-2 mr-auto">
          {(['all', 'youtube', 'instagram'] as Filter[]).map((f) => (
            <button key={f} onClick={() => setFilter(f)} className={chip(filter === f)}>
              {f === 'all' ? 'All' : f === 'youtube' ? 'YouTube' : 'Instagram'}
            </button>
          ))}
          <button
            onClick={() => setOnlyOurs((v) => !v)}
            className={chip(onlyOurs)}
            title="Only videos that went out through the AutoShorts post queue"
          >
            From AutoShorts only
          </button>
        </div>
        {error && <span className="text-xs text-rose-300">Refresh failed: the backend did not answer.</span>}
        <span className="text-[11px] font-mono text-slate-400" title={new Date(data.updated_at).toLocaleString()}>
          Updated {ago(data.updated_at, now)}
        </span>
        <button
          onClick={() => void load(true)}
          disabled={refreshing}
          title="Stats are kept for 5 minutes to save YouTube's daily quota; this fetches them again."
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl border border-slate-700 bg-slate-800 hover:bg-slate-700 text-sm font-semibold text-slate-100 cursor-pointer disabled:opacity-60"
        >
          {refreshing ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
          Refresh
        </button>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        {(yt.accounts?.length ? yt.accounts : [yt]).map((d) => platformCard('youtube', d))}
        {(ig.accounts?.length ? ig.accounts : [ig]).map((d) => platformCard('instagram', d))}
      </div>

      {anyItems && <InsightsChart items={rows} lockedNote={chartLockedNote} />}

      {/* Phase 1: Reels Analytics Report & RULES.md */}
      <section className="rounded-xl border border-slate-800 bg-slate-900 p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-white">Reels Analytics Report &amp; RULES.md</h3>
            <p className="text-xs text-slate-400">
              {report?.rule_gate?.message || 'Sync Instagram Reels insights to SQLite + CSV and analyze top vs. bottom patterns.'}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <a
              href={`${apiBase}/api/reels/analytics/export.csv`}
              className="px-3.5 py-2 rounded-xl border border-slate-700 bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-100"
            >
              Download CSV
            </a>
            <button
              type="button"
              onClick={() => void syncReelsReport()}
              disabled={syncingReport}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-fuchsia-600 hover:bg-fuchsia-500 text-xs font-bold text-white cursor-pointer disabled:opacity-50"
            >
              {syncingReport ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
              Sync Reels &amp; Update RULES.md
            </button>
          </div>
        </div>

        {report && report.total_reels > 0 && (
          <div className="grid gap-4 md:grid-cols-2">
            <div className="rounded-xl border border-emerald-500/20 bg-slate-950/60 p-4 space-y-2">
              <p className="text-xs font-bold uppercase tracking-wide text-emerald-300">Top Reels Patterns</p>
              <p className="text-xs text-slate-300">
                Hook: <span className="font-mono text-white">{report.patterns.top.common_hook_type || '—'}</span> ·
                Length: <span className="font-mono text-white">{report.patterns.top.avg_duration_sec ? `${report.patterns.top.avg_duration_sec}s` : (report.patterns.top.common_length_bucket || '—')}</span> ·
                Caption: <span className="font-mono text-white">{report.patterns.top.common_caption_style || '—'}</span> ·
                Best hour: <span className="font-mono text-white">{report.suggested_posting_time}</span>
              </p>
              <ul className="space-y-1 text-xs text-slate-300">
                {report.top_reels.map((r) => (
                  <li key={r.post_id} className="flex justify-between gap-2 border-t border-slate-800/70 pt-1">
                    <span className="truncate">{r.title}</span>
                    <span className="font-mono text-emerald-300 shrink-0">{r.views ?? 0} views</span>
                  </li>
                ))}
              </ul>
            </div>
            <div className="rounded-xl border border-rose-500/20 bg-slate-950/60 p-4 space-y-2">
              <p className="text-xs font-bold uppercase tracking-wide text-rose-300">Bottom Reels Patterns</p>
              <p className="text-xs text-slate-300">
                Hook: <span className="font-mono text-white">{report.patterns.bottom.common_hook_type || '—'}</span> ·
                Length: <span className="font-mono text-white">{report.patterns.bottom.avg_duration_sec ? `${report.patterns.bottom.avg_duration_sec}s` : (report.patterns.bottom.common_length_bucket || '—')}</span> ·
                Caption: <span className="font-mono text-white">{report.patterns.bottom.common_caption_style || '—'}</span>
              </p>
              <ul className="space-y-1 text-xs text-slate-300">
                {report.bottom_reels.map((r) => (
                  <li key={r.post_id} className="flex justify-between gap-2 border-t border-slate-800/70 pt-1">
                    <span className="truncate">{r.title}</span>
                    <span className="font-mono text-rose-300 shrink-0">{r.views ?? 0} views</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        )}

        {rulesPreview && (
          <details className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
            <summary className="text-xs font-semibold text-slate-200 cursor-pointer">
              Preview RULES.md (Approved rules + Suggested section)
            </summary>
            <pre className="mt-3 text-[11px] text-slate-300 whitespace-pre-wrap font-mono overflow-x-auto">{rulesPreview}</pre>
          </details>
        )}
      </section>

      <section className="rounded-xl border border-slate-800 bg-slate-900 p-6 space-y-5">
        <h3 className="text-sm font-bold text-white">Posted videos</h3>

        {!anyItems ? (
          <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-8 text-center space-y-2">
            <p className="text-sm font-semibold text-white">Nothing posted yet</p>
            <p className="text-sm text-slate-400">
              Add clips to the post queue from the clip editor; once they go out, their numbers show up here.
            </p>
          </div>
        ) : rows.length === 0 ? (
          <p className="text-sm text-slate-400 rounded-xl border border-slate-800 bg-slate-950/60 p-8 text-center">
            {onlyOurs
              ? 'No videos from the AutoShorts post queue here yet. Videos posted before the queue, or by hand, show with the filter off.'
              : 'No videos on this platform yet.'}
          </p>
        ) : (
          <div className="overflow-x-auto -mx-2">
            <table className="w-full min-w-[720px] text-sm">
              <thead>
                <tr className="text-left text-[11px] uppercase tracking-wide text-slate-400">
                  <th className="px-2 py-2 font-semibold">
                    <button onClick={() => toggleSort('published_at')} className="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                      Video {sort.key === 'published_at' && (sort.desc ? <ArrowDown className="w-3 h-3" /> : <ArrowUp className="w-3 h-3" />)}
                    </button>
                  </th>
                  {visibleCols.map((c) => (
                    <th key={c.key} className="px-2 py-2 font-semibold text-right" title={c.hint}>
                      <button onClick={() => toggleSort(c.key)} className="inline-flex items-center gap-1 cursor-pointer hover:text-slate-200">
                        {c.label}
                        {sort.key === c.key && (sort.desc ? <ArrowDown className="w-3 h-3" /> : <ArrowUp className="w-3 h-3" />)}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((it) => {
                  const meta = PLATFORM_META[it.platform];
                  const Icon = meta.icon;
                  const poster = it.clip_id && it.clip_in_library
                    ? `${apiBase}/api/clips/${encodeURIComponent(it.clip_id)}/poster`
                    : it.thumbnail || null;
                  return (
                    <tr key={`${it.platform}-${it.post_id}`} className="border-t border-slate-800/80 hover:bg-slate-900/40">
                      <td className="px-2 py-2">
                        <div className="flex items-center gap-4 min-w-0">
                          {poster ? (
                            // eslint-disable-next-line @next/next/no-img-element -- poster from the local backend or the platform CDN
                            <img src={poster} alt="" loading="lazy" referrerPolicy="no-referrer"
                              className="w-10 aspect-[9/16] object-cover rounded-xl bg-slate-900 shrink-0" />
                          ) : (
                            <div className="w-10 aspect-[9/16] rounded-xl bg-slate-900 shrink-0" />
                          )}
                          <div className="min-w-0 space-y-1">
                            <a href={it.url || undefined} target="_blank" rel="noreferrer"
                              className="block max-w-xs truncate font-semibold text-slate-100 hover:text-blue-300"
                              title={it.title || undefined}>
                              {it.hook || it.title || 'Untitled'}
                            </a>
                            <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                              <Icon className={`w-3.5 h-3.5 ${meta.color}`} />
                              {multiAccount && it.account && (
                                <span className="truncate max-w-32">{it.platform === 'instagram' ? `@${it.account}` : it.account}</span>
                              )}
                              <span className="font-mono">{shortDate(it.published_at)}</span>
                              {it.duration_sec ? <span className="font-mono">{it.duration_sec}s</span> : null}
                              {it.privacy && it.privacy !== 'public' && (
                                <span className="px-2 py-0.5 rounded-xl bg-amber-500/15 text-amber-300 font-semibold">{it.privacy}</span>
                              )}
                              {it.clip_id && (
                                <span className="px-2 py-0.5 rounded-xl bg-blue-500/15 text-blue-300 font-semibold"
                                  title={it.clip_in_library ? 'Posted from AutoShorts' : 'Posted from AutoShorts; the clip was later deleted from My Clips'}>
                                  AutoShorts
                                </span>
                              )}
                            </div>
                          </div>
                        </div>
                      </td>
                      {visibleCols.map((c) => {
                        const v = cellValue(it, c.key);
                        const applies = !c.extra || c.extra.includes(it.platform) || c.key === 'views';
                        const locked = applies && c.extra?.includes(it.platform) && extraLocked(it.platform);
                        return (
                          <td key={c.key} className="px-2 py-2 text-right font-mono text-[11px] text-slate-200 whitespace-nowrap">
                            {v !== null ? (
                              <span title={typeof it[c.key] === 'number' ? full.format(it[c.key] as number) : undefined}>{v}</span>
                            ) : locked ? (
                              <Lock className="w-3.5 h-3.5 inline text-slate-500" aria-label="Needs permission" />
                            ) : (
                              <span className="text-slate-500">—</span>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
