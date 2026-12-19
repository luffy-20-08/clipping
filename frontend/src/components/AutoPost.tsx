'use client';

import React, { useCallback, useEffect, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  Camera as Instagram,
  CheckCircle2,
  Clock,
  ExternalLink,
  Loader2,
  Megaphone,
  Plus,
  RefreshCw,
  Send,
  Trash2,
  X,
  SquarePlay as Youtube,
} from 'lucide-react';
import ClockPicker from '@/components/ClockPicker';

type Platform = 'youtube' | 'instagram';

import type { TokenHealth } from '@/types';

interface ConnectedAccount {
  id: string;
  platform: Platform;
  name?: string | null;
  connected_at?: string | null;
  source?: string;
  token_health?: TokenHealth | null;
}

interface AccountStatus {
  connected: boolean;
  name?: string | null;
  connected_at?: string | null;
  has_client?: boolean;
  redirect_uri?: string;
  graph_version?: string;
  token_health?: TokenHealth | null;
  /** every connected channel / account of this platform */
  accounts?: ConnectedAccount[];
}

interface ReelDraftOption {
  index: number;
  label: string;
  style: string;
  caption: string;
  hashtags: string[];
  full_caption: string;
}

interface ReelDraft {
  id: string;
  clip_id?: string | null;
  reel_path: string;
  title?: string | null;
  options: ReelDraftOption[];
  selected_option: number;
  approved_caption?: string | null;
  suggested_time?: string | null;
  suggested_hhmm?: string | null;
  suggested_reason?: string | null;
  approved_time?: string | null;
  status: 'draft' | 'approved' | 'publishing' | 'published' | 'failed' | 'rejected';
  publish_status?: string | null;
  post_id?: string | null;
  permalink?: string | null;
  error?: string | null;
  created_at: string;
}

interface DraftsQuota {
  daily_cap: number;
  posts_today: number;
  remaining_today: number;
  api_limit?: { quota_usage: number; quota_total: number; quota_remaining: number } | null;
}

interface PublishLogEntry {
  id: number;
  draft_id?: string | null;
  reel_path?: string | null;
  post_id?: string | null;
  permalink?: string | null;
  publish_status?: string | null;
  result_status: string;
  error?: string | null;
  logged_at: string;
}

interface PlatformResult {
  status: 'posted' | 'failed';
  platform?: Platform;
  account?: string;
  url?: string;
  note?: string | null;
  error?: string;
  at?: string;
}

interface QueueItem {
  id: string;
  clip_id: string;
  clip_title: string;
  platforms: Platform[];
  /** account ids it goes to (older items only have platforms) */
  accounts?: string[];
  title: string;
  caption: string;
  hashtags: string[];
  status: 'queued' | 'posting' | 'posted' | 'partial' | 'failed';
  error?: string | null;
  added_at: string;
  posted_at?: string;
  /** keyed by account id (older results by platform) */
  results?: Record<string, PlatformResult | undefined>;
  campaign?: { id: string; title?: string; source_name?: string; url?: string | null } | null;
}

interface Schedule {
  enabled: boolean;
  times: string[];
  platforms: Platform[];
  /** null = every connected account of the platforms above */
  accounts?: string[] | null;
  youtube_privacy: 'public' | 'unlisted' | 'private';
  queue_edits_by_default: boolean;
}

interface QueueState {
  items: QueueItem[];
  schedule: Schedule;
  next_slot: string | null;
}

interface AutoPostProps {
  apiBase: string;
  notify: (type: 'success' | 'error' | 'info', title: string, message?: string) => void;
}

const PLATFORM_META: Record<Platform, { label: string; icon: React.ElementType; color: string }> = {
  youtube: { label: 'YouTube Shorts', icon: Youtube, color: 'text-rose-400' },
  instagram: { label: 'Instagram Reels', icon: Instagram, color: 'text-fuchsia-400' },
};

const STATUS_LABEL: Record<QueueItem['status'], { text: string; cls: string }> = {
  queued: { text: 'Waiting', cls: 'bg-slate-800 text-slate-300' },
  posting: { text: 'Posting...', cls: 'bg-violet-500/20 text-violet-300' },
  posted: { text: 'Posted', cls: 'bg-emerald-500/15 text-emerald-300' },
  partial: { text: 'Partly posted', cls: 'bg-amber-500/15 text-amber-300' },
  failed: { text: 'Failed', cls: 'bg-rose-500/15 text-rose-300' },
};

const LEGACY_IDS: Record<Platform, string> = { youtube: 'yt_legacy', instagram: 'ig_legacy' };

const input =
  'w-full bg-slate-950/60 border border-slate-800 rounded-xl px-3 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-violet-500';

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, { headers: { 'Content-Type': 'application/json' }, ...init });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || `HTTP ${r.status}`);
  return data as T;
}

/** "15:30" -> "3:30 PM" */
function to12h(hhmm: string) {
  const [h, m] = hhmm.split(':').map((x) => parseInt(x, 10) || 0);
  return `${h % 12 === 0 ? 12 : h % 12}:${String(m).padStart(2, '0')} ${h >= 12 ? 'PM' : 'AM'}`;
}

function fmtSlot(iso: string | null) {
  if (!iso) return null;
  const d = new Date(iso);
  const today = new Date().toDateString() === d.toDateString();
  return `${today ? 'today' : 'tomorrow'} at ${to12h(d.toTimeString().slice(0, 5))}`;
}

/**
 * Posting: connect YouTube / Instagram once, set the times of day to post, and manage the queue of
 * edited clips waiting to go out (one clip per time slot, oldest first).
 */
export default function AutoPost({ apiBase, notify }: AutoPostProps) {
  const [accounts, setAccounts] = useState<Record<Platform, AccountStatus> | null>(null);
  const [queue, setQueue] = useState<QueueState | null>(null);
  const [offline, setOffline] = useState(false);
  const [ytId, setYtId] = useState('');
  const [ytSecret, setYtSecret] = useState('');
  const [igToken, setIgToken] = useState('');
  const [igBusiness, setIgBusiness] = useState('');
  const [changeClient, setChangeClient] = useState(false);
  /** Instagram token form open for adding one more account */
  const [addIg, setAddIg] = useState(false);
  const [draftAccounts, setDraftAccounts] = useState<string[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  /** open clock picker: 'new' for Add time, or the "HH:MM" being changed */
  const [picker, setPicker] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState<{ title: string; caption: string; hashtags: string }>({ title: '', caption: '', hashtags: '' });
  const [reelDrafts, setReelDrafts] = useState<ReelDraft[]>([]);
  const [quota, setQuota] = useState<DraftsQuota | null>(null);
  const [publishLogs, setPublishLogs] = useState<PublishLogEntry[]>([]);
  const [draftChoices, setDraftChoices] = useState<Record<string, { option: number; caption: string; time: string }>>({});

  const refresh = useCallback(async () => {
    try {
      const [a, q, d] = await Promise.all([
        call<Record<Platform, AccountStatus>>(`${apiBase}/api/social/accounts`),
        call<QueueState>(`${apiBase}/api/post-queue`),
        call<{ drafts: ReelDraft[]; quota: DraftsQuota; logs: PublishLogEntry[] }>(`${apiBase}/api/reels/drafts`).catch(() => null),
      ]);
      setAccounts(a);
      setQueue(q);
      if (d) {
        setReelDrafts(d.drafts || []);
        setQuota(d.quota || null);
        setPublishLogs(d.logs || []);
      }
      setOffline(false);
    } catch {
      setOffline(true);
    }
  }, [apiBase]);

  useEffect(() => {
    // first load + poll while the page is open, so posting results show up by themselves
    const first = window.setTimeout(() => void refresh(), 0);
    const t = window.setInterval(() => void refresh(), 5000);
    const onMsg = (e: MessageEvent) => e.data === 'autoshorts-social' && void refresh();
    window.addEventListener('message', onMsg);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(t);
      window.removeEventListener('message', onMsg);
    };
  }, [refresh]);

  const run = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    try {
      await fn();
      await refresh();
    } catch (e) {
      notify('error', 'That did not work', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const saveSchedule = (changes: Partial<Schedule>) =>
    run('schedule', async () => {
      const q = await call<QueueState>(`${apiBase}/api/post-queue/schedule`, { method: 'PUT', body: JSON.stringify(changes) });
      setQueue(q);
    });

  /** accountId: reconnect that channel; none: add a channel (Google shows its channel picker) */
  const connectYouTube = (accountId?: string) =>
    run(accountId ? `yt-${accountId}` : 'yt', async () => {
      const { url } = await call<{ url: string }>(`${apiBase}/api/social/youtube/auth-url`, {
        method: 'POST',
        body: JSON.stringify({ client_id: ytId, client_secret: ytSecret, account_id: accountId }),
      });
      window.open(url, '_blank', 'width=520,height=680');
      setYtSecret('');
      setChangeClient(false);
      notify(
        'info',
        'Sign in to Google in the new window',
        accountId ? 'Pick the same channel again, then come back here.' : 'Pick the channel to add (Google lists your brand channels too), then come back here.',
      );
    });

  const connectInstagram = () =>
    run('ig', async () => {
      const r = await call<{ name: string }>(`${apiBase}/api/social/instagram/connect`, {
        method: 'POST',
        body: JSON.stringify({ access_token: igToken, business_id: igBusiness }),
      });
      setIgToken('');
      setIgBusiness('');
      setAddIg(false);
      notify('success', 'Instagram connected', `Reels can now post to @${r.name} (stored in .env).`);
    });

  const refreshIgToken = (accountId?: string) =>
    run('ig-refresh', async () => {
      const r = await call<{ token_health: TokenHealth }>(`${apiBase}/api/social/instagram/refresh`, {
        method: 'POST',
        body: JSON.stringify({ account_id: accountId }),
      });
      notify(
        'success',
        'Instagram token refreshed',
        r.token_health?.expires_in_days != null
          ? `Reset to ${r.token_health.expires_in_days} days remaining.`
          : 'Token refreshed.',
      );
    });

  const approveDraft = (d: ReelDraft, publishNow: boolean) =>
    run(`draft-${d.id}`, async () => {
      const choice = draftChoices[d.id];
      const optIdx = choice?.option ?? d.selected_option ?? 0;
      const cap = choice?.caption ?? d.options?.[optIdx]?.full_caption ?? '';
      const time = choice?.time ?? d.suggested_time ?? '';
      const res = await call<ReelDraft>(`${apiBase}/api/reels/drafts/${encodeURIComponent(d.id)}/approve`, {
        method: 'POST',
        body: JSON.stringify({ option_index: optIdx, custom_caption: cap, approved_time: time, publish_now: publishNow }),
      });
      notify(
        'success',
        publishNow ? 'Reel published!' : 'Draft approved',
        publishNow ? `Status: ${res.publish_status || 'PUBLISHED'}` : 'Saved as approved.',
      );
    });

  const rejectDraft = (id: string) =>
    run(`draft-${id}`, async () => {
      await call(`${apiBase}/api/reels/drafts/${encodeURIComponent(id)}/reject`, { method: 'POST' });
    });

  const removeAccount = (a: ConnectedAccount) => {
    const label = a.platform === 'instagram' ? `@${a.name}` : a.name;
    if (!window.confirm(`Disconnect ${label}? Clips waiting in the queue will no longer post to it.`)) return;
    void run(`dc-${a.id}`, async () => {
      await call(`${apiBase}/api/social/accounts/${encodeURIComponent(a.id)}`, { method: 'DELETE' });
    });
  };

  const itemAction = (id: string, init: RequestInit, path = '') =>
    run(`item-${id}`, async () => {
      await call(`${apiBase}/api/post-queue/${id}${path}`, init);
    });

  const startEdit = (it: QueueItem) => {
    setEditing(it.id);
    setDraft({ title: it.title, caption: it.caption, hashtags: it.hashtags.join(' ') });
    setDraftAccounts(targetsOf(it));
  };

  const saveEdit = (id: string) =>
    run(`item-${id}`, async () => {
      await call(`${apiBase}/api/post-queue/${id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          title: draft.title,
          caption: draft.caption,
          hashtags: draft.hashtags.split(/[\s,]+/).filter(Boolean).map((t) => (t.startsWith('#') ? t : `#${t}`)),
          ...(draftAccounts.length ? { accounts: draftAccounts } : {}),
        }),
      });
      setEditing(null);
    });

  if (offline && !queue) {
    return (
      <p className="text-sm text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-xl p-6">
        Could not reach the backend. Start it with <span className="font-mono text-[11px]">.\start.ps1</span> (or{' '}
        <span className="font-mono text-[11px]">backend\venv\Scripts\python.exe backend\run.py</span>) and this page will load.
      </p>
    );
  }
  if (!accounts || !queue) {
    return (
      <div className="space-y-4">
        <div className="h-40 bg-neutral-800/80 animate-pulse rounded-xl" />
        <div className="h-64 bg-neutral-800/80 animate-pulse rounded-xl" />
      </div>
    );
  }

  const sch = queue.schedule;
  const waiting = queue.items.filter((i) => i.status === 'queued' || i.status === 'posting');
  const done = queue.items.filter((i) => !(i.status === 'queued' || i.status === 'posting')).slice().reverse();
  const anyConnected = accounts.youtube.connected || accounts.instagram.connected;
  const allAccounts: ConnectedAccount[] = [
    ...(accounts.youtube.accounts || []).map((a) => ({ ...a, platform: 'youtube' as const })),
    ...(accounts.instagram.accounts || []).map((a) => ({ ...a, platform: 'instagram' as const })),
  ];
  const accById = new Map(allAccounts.map((a) => [a.id, a]));
  const accLabel = (a: ConnectedAccount) => (a.platform === 'instagram' ? `@${a.name}` : a.name || 'YouTube channel');
  /** accounts the schedule posts to by default */
  const defaultTargets = sch.accounts
    ? sch.accounts.filter((id) => accById.get(id) && sch.platforms.includes(accById.get(id)!.platform))
    : allAccounts.filter((a) => sch.platforms.includes(a.platform)).map((a) => a.id);
  const toggleDefault = (id: string) => {
    const next = defaultTargets.includes(id) ? defaultTargets.filter((x) => x !== id) : [...defaultTargets, id];
    const plats = (['youtube', 'instagram'] as Platform[]).filter((p) => next.some((x) => accById.get(x)?.platform === p));
    void saveSchedule({ accounts: next, platforms: plats });
  };
  /** accounts a queue item goes to: its own list, or (older items) every account of its platforms */
  function targetsOf(it: QueueItem): string[] {
    const own = (it.accounts || []).filter((id) => accById.has(id));
    if (own.length) return own;
    return allAccounts.filter((a) => it.platforms.includes(a.platform)).map((a) => a.id);
  }
  const resultFor = (it: QueueItem, a: ConnectedAccount) =>
    it.results?.[a.id] || (a.id === LEGACY_IDS[a.platform] ? it.results?.[a.platform] : undefined);

  const renderItem = (it: QueueItem, idx: number) => {
    const st = STATUS_LABEL[it.status];
    const isBusy = busy === `item-${it.id}`;
    return (
      <li key={it.id} className="flex gap-4 p-5 rounded-xl border border-slate-800 bg-slate-950/60">
        {/* eslint-disable-next-line @next/next/no-img-element -- poster comes from the local backend */}
        <img
          src={`${apiBase}/api/clips/${encodeURIComponent(it.clip_id)}/poster`}
          alt=""
          loading="lazy"
          className="w-16 aspect-[9/16] object-cover rounded-xl bg-slate-900 shrink-0"
        />
        <div className="flex-1 min-w-0 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`px-2 py-0.5 rounded-xl text-[11px] font-bold ${st.cls}`}>{st.text}</span>
            {(targetsOf(it).length
              ? targetsOf(it).map((id) => accById.get(id)!)
              : it.platforms.map((p) => ({ id: p, platform: p, name: PLATFORM_META[p].label }) as ConnectedAccount)
            ).map((a) => {
              const M = PLATFORM_META[a.platform];
              const res = accById.has(a.id) ? resultFor(it, a) : it.results?.[a.platform];
              return (
                <span key={a.id} className="flex items-center gap-1 text-[11px] text-slate-400" title={res?.error || res?.note || M.label}>
                  <M.icon className={`w-3.5 h-3.5 ${M.color}`} />
                  <span className="truncate max-w-28">{accById.has(a.id) ? accLabel(a) : M.label}</span>
                  {res?.status === 'posted' && res.url ? (
                    <a href={res.url} target="_blank" rel="noreferrer" className="text-emerald-300 hover:underline flex items-center gap-0.5">
                      open <ExternalLink className="w-3 h-3" />
                    </a>
                  ) : res?.status === 'failed' ? (
                    <span className="text-rose-300">failed</span>
                  ) : null}
                </span>
              );
            })}
            {it.campaign && (
              <span className="flex items-center gap-1 px-2 py-0.5 rounded-xl bg-amber-500/15 text-amber-300 text-[11px] font-bold" title={`Made for the campaign "${it.campaign.title}"`}>
                <Megaphone className="w-3 h-3" /> <span className="truncate max-w-40">{it.campaign.title}</span>
              </span>
            )}
            <span className="ml-auto text-[11px] font-mono text-slate-500">
              {it.posted_at ? `posted ${it.posted_at.replace('T', ' ')}` : `added ${it.added_at.replace('T', ' ')}`}
            </span>
          </div>

          {editing === it.id ? (
            <div className="space-y-2">
              <input value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} maxLength={100} placeholder="Title (YouTube)" className={input} />
              <textarea value={draft.caption} onChange={(e) => setDraft({ ...draft, caption: e.target.value })} rows={2} maxLength={1800} placeholder="Caption / description" className={input} />
              <input value={draft.hashtags} onChange={(e) => setDraft({ ...draft, hashtags: e.target.value })} placeholder="#gta6 #gaming" className={input} />
              {allAccounts.length > 1 && (
                <div className="flex flex-wrap gap-2">
                  {allAccounts.map((a) => {
                    const on = draftAccounts.includes(a.id);
                    const M = PLATFORM_META[a.platform];
                    return (
                      <button
                        key={a.id}
                        type="button"
                        onClick={() => setDraftAccounts(on ? draftAccounts.filter((x) => x !== a.id) : [...draftAccounts, a.id])}
                        className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border text-[11px] cursor-pointer ${on ? 'border-blue-500 bg-blue-500/15 text-white' : 'border-slate-800 text-slate-400'}`}
                      >
                        <M.icon className={`w-3 h-3 ${M.color}`} /> {accLabel(a)}
                      </button>
                    );
                  })}
                </div>
              )}
              <div className="flex gap-2">
                <button type="button" onClick={() => void saveEdit(it.id)} className="px-3 py-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold cursor-pointer">
                  Save text
                </button>
                <button type="button" onClick={() => setEditing(null)} className="px-3 py-1.5 rounded-xl text-xs text-slate-300 hover:bg-slate-800 cursor-pointer">
                  Cancel
                </button>
              </div>
            </div>
          ) : (
            <div className="min-w-0">
              <p className="text-sm font-bold text-white truncate">{it.title}</p>
              <p className="text-xs text-slate-400 line-clamp-2">{it.caption}</p>
              <p className="text-[11px] text-cyan-400 truncate">{it.hashtags.join(' ')}</p>
            </div>
          )}

          {it.campaign?.url && Object.values(it.results || {}).some((r) => r?.status === 'posted') && (
            <p className="text-[11px] text-amber-200">
              Posted for a campaign: submit the post link on{' '}
              <a href={it.campaign.url} target="_blank" rel="noreferrer" className="underline hover:text-amber-100">
                {it.campaign.source_name || 'the campaign page'}
              </a>{' '}
              to get paid for its views.
            </p>
          )}
          {(it.error || Object.values(it.results || {}).some((r) => r?.note)) && (
            <p className="text-[11px] text-amber-300">
              {it.error || Object.values(it.results || {}).map((r) => r?.note).filter(Boolean).join(' ')}
            </p>
          )}

          <div className="flex flex-wrap gap-2">
            {it.status !== 'posting' && it.status !== 'posted' && (
              <button
                type="button"
                disabled={isBusy || !anyConnected}
                onClick={() => void itemAction(it.id, { method: 'POST' }, '/post-now')}
                title={anyConnected ? 'Post this clip right away' : 'Connect an account first'}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold disabled:opacity-40 cursor-pointer"
              >
                {isBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : it.status === 'queued' ? <Send className="w-3.5 h-3.5" /> : <RefreshCw className="w-3.5 h-3.5" />}
                {it.status === 'queued' ? 'Post now' : 'Retry'}
              </button>
            )}
            {it.status === 'queued' && editing !== it.id && (
              <>
                <button type="button" onClick={() => startEdit(it)} className="px-3 py-1.5 rounded-xl text-xs text-slate-300 hover:text-white hover:bg-slate-800 cursor-pointer">
                  Edit text
                </button>
                <button type="button" disabled={idx === 0} onClick={() => void itemAction(it.id, { method: 'PATCH', body: JSON.stringify({ move: -1 }) })} className="p-1.5 rounded-xl text-slate-400 hover:text-white hover:bg-slate-800 disabled:opacity-30 cursor-pointer" aria-label="Post earlier">
                  <ArrowUp className="w-3.5 h-3.5" />
                </button>
                <button type="button" disabled={idx === waiting.length - 1} onClick={() => void itemAction(it.id, { method: 'PATCH', body: JSON.stringify({ move: 1 }) })} className="p-1.5 rounded-xl text-slate-400 hover:text-white hover:bg-slate-800 disabled:opacity-30 cursor-pointer" aria-label="Post later">
                  <ArrowDown className="w-3.5 h-3.5" />
                </button>
              </>
            )}
            {it.status !== 'posting' && (
              <button
                type="button"
                onClick={() => void itemAction(it.id, { method: 'DELETE' })}
                className="flex items-center gap-1 px-3 py-1.5 rounded-xl text-xs text-slate-400 hover:text-rose-300 hover:bg-rose-500/10 cursor-pointer"
                title="Take it off the list (the clip stays in My Clips and on any platform it was posted to)"
              >
                <Trash2 className="w-3.5 h-3.5" /> Remove
              </button>
            )}
          </div>
        </div>
      </li>
    );
  };

  return (
    <div className="space-y-6">
      {/* Accounts: several YouTube channels and Instagram accounts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <section className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-5">
          <header className="flex items-center justify-between gap-3">
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <Youtube className="w-4 h-4 text-rose-400" /> YouTube Shorts
            </h3>
            {accounts.youtube.connected && (
              <span className="text-[11px] font-mono text-slate-400">{accounts.youtube.accounts?.length || 1} connected</span>
            )}
          </header>
          {(accounts.youtube.accounts || []).length > 0 && (
            <ul className="space-y-2">
              {(accounts.youtube.accounts || []).map((a) => (
                <li key={a.id} className="flex items-center gap-3 px-3 py-2.5 rounded-xl border border-slate-800 bg-slate-950/40">
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                  <span className="text-sm text-white truncate flex-1">{a.name}</span>
                  <button
                    type="button"
                    disabled={busy === `yt-${a.id}`}
                    onClick={() => void connectYouTube(a.id)}
                    title="Sign in again (e.g. after Google asked for more permissions)"
                    className="text-[11px] text-slate-400 hover:text-white cursor-pointer disabled:opacity-40"
                  >
                    Reconnect
                  </button>
                  <button
                    type="button"
                    disabled={busy === `dc-${a.id}`}
                    onClick={() => removeAccount({ ...a, platform: 'youtube' })}
                    className="text-[11px] text-slate-400 hover:text-rose-300 cursor-pointer disabled:opacity-40"
                  >
                    Disconnect
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="space-y-4">
            {!accounts.youtube.has_client && (
              <ol className="text-[11px] text-slate-400 list-decimal pl-4 space-y-1">
                <li>
                  In{' '}
                  <a href="https://console.cloud.google.com/apis/library/youtube.googleapis.com" target="_blank" rel="noreferrer" className="text-violet-400 hover:underline">
                    Google Cloud Console
                  </a>
                  , make a project and enable <b>YouTube Data API v3</b>.
                </li>
                <li>Set up the OAuth consent screen (External) and add every Google account you will connect as a test user.</li>
                <li>
                  Credentials → Create OAuth client → <b>Desktop app</b>. Paste its ID and secret here.
                </li>
              </ol>
            )}
            {(!accounts.youtube.has_client || changeClient) && (
              <>
                <input value={ytId} onChange={(e) => setYtId(e.target.value)} placeholder="Client ID (….apps.googleusercontent.com)" className={input} />
                <input value={ytSecret} onChange={(e) => setYtSecret(e.target.value)} type="password" placeholder="Client secret" className={input} />
              </>
            )}
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                disabled={busy === 'yt' || ((!accounts.youtube.has_client || changeClient) && (!ytId.trim() || !ytSecret.trim()))}
                onClick={() => void connectYouTube()}
                className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-rose-600 text-white text-xs font-bold disabled:opacity-40 cursor-pointer"
              >
                {busy === 'yt' ? <Loader2 className="w-4 h-4 animate-spin" /> : accounts.youtube.connected ? <Plus className="w-4 h-4" /> : <Youtube className="w-4 h-4" />}
                {accounts.youtube.connected ? 'Add another channel' : 'Connect YouTube'}
              </button>
              {accounts.youtube.has_client && !changeClient && (
                <button type="button" onClick={() => setChangeClient(true)} className="text-[11px] text-violet-400 hover:text-violet-300 cursor-pointer">
                  Use a different OAuth client
                </button>
              )}
            </div>
            <p className="text-[11px] text-slate-500">
              Each channel signs in on its own; Google&apos;s picker also lists brand channels. Until Google audits your project, API uploads stay private. About 6 uploads a day fit in the free quota, shared by every channel on the same project.
            </p>
          </div>
        </section>

        <section className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-5">
          <header className="flex items-center justify-between gap-3">
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <Instagram className="w-4 h-4 text-fuchsia-400" /> Instagram Reels
            </h3>
            {accounts.instagram.connected && (
              <span className="text-[11px] font-mono text-slate-400">{accounts.instagram.accounts?.length || 1} connected</span>
            )}
          </header>
          {(accounts.instagram.accounts || []).length > 0 && (
            <ul className="space-y-2">
              {(accounts.instagram.accounts || []).map((a) => (
                <li key={a.id} className="space-y-1.5 px-3 py-2.5 rounded-xl border border-slate-800 bg-slate-950/40">
                  <div className="flex items-center gap-3">
                    <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                    <span className="text-sm text-white truncate flex-1">
                      @{a.name}
                      <span className="ml-2 text-[10px] font-mono text-slate-400">
                        ({a.source === 'env' ? '.env' : 'local'}{accounts.instagram.graph_version ? ` · ${accounts.instagram.graph_version}` : ''})
                      </span>
                    </span>
                    {a.token_health?.auto_refreshable && (
                      <button
                        type="button"
                        disabled={busy === 'ig-refresh'}
                        onClick={() => void refreshIgToken(a.id)}
                        className="text-[11px] text-cyan-300 hover:text-cyan-200 cursor-pointer disabled:opacity-40"
                      >
                        Refresh token
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={busy === `dc-${a.id}`}
                      onClick={() => removeAccount({ ...a, platform: 'instagram' })}
                      className="text-[11px] text-slate-400 hover:text-rose-300 cursor-pointer disabled:opacity-40"
                    >
                      Disconnect
                    </button>
                  </div>
                  {a.token_health && (
                    <p className={`text-[11px] ${a.token_health.expired || a.token_health.warning ? 'text-amber-300' : 'text-slate-400'}`}>
                      {a.token_health.age_days != null
                        ? `Token age: ${a.token_health.age_days}d / 60d (${a.token_health.expires_in_days}d left)`
                        : 'Token age unknown'}
                      {a.token_health.warning ? ` — ${a.token_health.warning}` : ''}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
          {accounts.instagram.connected && !addIg ? (
            <div className="space-y-2">
              <button
                type="button"
                onClick={() => setAddIg(true)}
                className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-fuchsia-600 text-white text-xs font-bold cursor-pointer"
              >
                <Plus className="w-4 h-4" /> Add another account
              </button>
              <p className="text-[11px] text-slate-500">To renew a token, paste a new one for the same account; it replaces the old one.</p>
            </div>
          ) : (
            <div className="space-y-4">
              <ol className="text-[11px] text-slate-400 list-decimal pl-4 space-y-1">
                <li>Switch the Instagram account to Creator or Business (Instagram app → Settings → Account type).</li>
                <li>
                  On{' '}
                  <a href="https://developers.facebook.com/apps" target="_blank" rel="noreferrer" className="text-violet-400 hover:underline">
                    Meta for Developers
                  </a>
                  , create an app and add <b>Instagram API with Instagram Login</b>.
                </li>
                <li>Add the account under &quot;Generate access tokens&quot;, press Generate token and paste it here. One token per account.</li>
              </ol>
              <input value={igToken} onChange={(e) => setIgToken(e.target.value)} type="password" placeholder="Instagram access token" className={input} />
              <input value={igBusiness} onChange={(e) => setIgBusiness(e.target.value)} inputMode="numeric" placeholder="Instagram account ID or portfolio ID (only if asked)" title="Business settings → Accounts → Instagram accounts → your account (the number under its name). Needed when your Instagram is not linked to a Facebook Page." className={input} />
              <div className="flex items-center gap-4">
                <button
                  type="button"
                  disabled={busy === 'ig' || !igToken}
                  onClick={() => void connectInstagram()}
                  className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-fuchsia-600 text-white text-xs font-bold disabled:opacity-40 cursor-pointer"
                >
                  {busy === 'ig' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Instagram className="w-4 h-4" />} Connect Instagram
                </button>
                {addIg && (
                  <button type="button" onClick={() => setAddIg(false)} className="text-xs text-slate-400 hover:text-white cursor-pointer">
                    Cancel
                  </button>
                )}
              </div>
              <p className="text-[11px] text-slate-500">Tokens are kept on this PC only and renewed by themselves before they run out.</p>
            </div>
          )}
        </section>
      </div>

      {/* Schedule */}
      <section className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-5">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <Clock className="w-4 h-4 text-cyan-400" /> Posting times
            </h3>
            <p className="text-[11px] text-slate-400">
              One waiting clip goes out at each time, oldest first.
              {sch.enabled && queue.next_slot && waiting.length > 0 && <> Next post {fmtSlot(queue.next_slot)}.</>}
              {!sch.enabled && ' Paused: clips wait until you turn it back on or press Post now.'}
            </p>
          </div>
          <button
            type="button"
            onClick={() => void saveSchedule({ enabled: !sch.enabled })}
            className={`px-4 py-2 rounded-xl text-xs font-bold cursor-pointer ${sch.enabled ? 'bg-emerald-500/15 text-emerald-300' : 'bg-slate-800 text-slate-300'}`}
          >
            {sch.enabled ? 'On' : 'Paused'}
          </button>
        </header>

        <div className="flex flex-wrap items-center gap-2">
          {sch.times.map((t) => (
            <span key={t} className="relative">
              <span
                className={`flex items-center gap-1 pl-1 pr-1.5 py-1 rounded-xl border text-xs font-mono text-slate-200 ${
                  picker === t ? 'border-violet-500 bg-violet-500/10' : 'border-slate-800 bg-slate-950/60'
                }`}
              >
                <button
                  type="button"
                  onClick={() => setPicker(picker === t ? null : t)}
                  className="flex items-center gap-1.5 px-2 py-0.5 rounded-xl hover:bg-slate-800 cursor-pointer"
                  title="Change this time"
                >
                  <Clock className="w-3 h-3 text-cyan-400" /> {to12h(t)}
                </button>
                <button type="button" onClick={() => void saveSchedule({ times: sch.times.filter((x) => x !== t) })} className="p-0.5 rounded-xl text-slate-500 hover:text-rose-300 cursor-pointer" aria-label={`Remove ${t}`}>
                  <X className="w-3 h-3" />
                </button>
              </span>
              {picker === t && (
                <ClockPicker
                  value={t}
                  confirmLabel="Change time"
                  taken={sch.times.filter((x) => x !== t)}
                  onCancel={() => setPicker(null)}
                  onConfirm={(v) => {
                    setPicker(null);
                    void saveSchedule({ times: [...sch.times.filter((x) => x !== t), v] });
                  }}
                />
              )}
            </span>
          ))}
          <span className="relative">
            <button
              type="button"
              onClick={() => setPicker(picker === 'new' ? null : 'new')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-dashed text-xs font-bold cursor-pointer ${
                picker === 'new' ? 'border-blue-500 text-blue-300 bg-blue-500/10' : 'border-slate-700 text-blue-300 hover:bg-blue-500/10'
              }`}
            >
              <Plus className="w-3.5 h-3.5" /> Add time
            </button>
            {picker === 'new' && (
              <ClockPicker
                value="15:00"
                confirmLabel="Add time"
                taken={sch.times}
                onCancel={() => setPicker(null)}
                onConfirm={(v) => {
                  setPicker(null);
                  void saveSchedule({ times: [...sch.times, v] });
                }}
              />
            )}
          </span>
        </div>

        <div className="flex flex-wrap gap-6 text-xs">
          <div className="space-y-2">
            <span className="block font-bold text-slate-200">Post to</span>
            {allAccounts.length ? (
              <div className="flex flex-wrap gap-2">
                {allAccounts.map((a) => {
                  const on = defaultTargets.includes(a.id);
                  const M = PLATFORM_META[a.platform];
                  return (
                    <button
                      key={a.id}
                      type="button"
                      onClick={() => toggleDefault(a.id)}
                      title={on ? 'New clips in the queue post here. Click to stop.' : 'Click to post new clips here too.'}
                      className={`flex items-center gap-1.5 px-3 py-2 rounded-xl border cursor-pointer ${on ? 'border-blue-500 bg-blue-500/15 text-white' : 'border-slate-800 text-slate-400'}`}
                    >
                      <M.icon className={`w-3.5 h-3.5 ${M.color}`} /> {accLabel(a)}
                    </button>
                  );
                })}
              </div>
            ) : (
              <p className="text-[11px] text-amber-300">Connect a YouTube channel or Instagram account above first.</p>
            )}
            <p className="text-[11px] text-slate-500">Each clip goes to every account ticked here. Change it per clip with Edit text.</p>
          </div>
          <div className="space-y-2">
            <span className="block font-bold text-slate-200">YouTube visibility</span>
            <div className="flex gap-2">
              {(['public', 'unlisted', 'private'] as const).map((v) => (
                <button
                  key={v}
                  type="button"
                  onClick={() => void saveSchedule({ youtube_privacy: v })}
                  className={`px-3 py-2 rounded-xl border capitalize cursor-pointer ${sch.youtube_privacy === v ? 'border-blue-500 bg-blue-500/15 text-white' : 'border-slate-800 text-slate-400'}`}
                >
                  {v}
                </button>
              ))}
            </div>
          </div>
          <label className="flex items-center gap-2 self-end pb-2 text-slate-300 cursor-pointer">
            <input type="checkbox" checked={sch.queue_edits_by_default} onChange={(e) => void saveSchedule({ queue_edits_by_default: e.target.checked })} className="accent-blue-500" />
            Tick &quot;Add to post queue&quot; in the clip editor by default
          </label>
        </div>
      </section>

      {/* Phase 2: Instagram Reel Drafts (Approval Required, max 2/day) */}
      <section className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-5">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <Instagram className="w-4 h-4 text-fuchsia-400" /> Instagram Reel Drafts (Approval Required)
            </h3>
            <p className="text-[11px] text-slate-400">
              Exported reels wait here with 3 caption + hashtag options and a suggested time. Nothing publishes without your approval.
            </p>
          </div>
          {quota && (
            <div className="flex items-center gap-2 text-xs font-mono">
              <span className={`px-3 py-1.5 rounded-xl border ${quota.remaining_today > 0 ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' : 'border-rose-500/30 bg-rose-500/10 text-rose-300'}`}>
                Daily cap: {quota.posts_today}/{quota.daily_cap} today
              </span>
              {quota.api_limit && (
                <span className="px-3 py-1.5 rounded-xl border border-slate-800 bg-slate-950/60 text-slate-300">
                  API 24h: {quota.api_limit.quota_usage}/{quota.api_limit.quota_total}
                </span>
              )}
            </div>
          )}
        </header>

        {reelDrafts.filter((d) => d.status !== 'rejected').length === 0 ? (
          <p className="text-xs text-slate-400">
            No Reel drafts yet. Export or re-render a clip to generate 3 caption options and a suggested posting time.
          </p>
        ) : (
          <ul className="space-y-4">
            {reelDrafts.filter((d) => d.status !== 'rejected').slice(0, 15).map((d) => {
              const choice = draftChoices[d.id];
              const optIdx = choice?.option ?? d.selected_option ?? 0;
              const currentCaption = choice?.caption ?? d.approved_caption ?? d.options?.[optIdx]?.full_caption ?? '';
              const currentTime = choice?.time ?? d.approved_time ?? d.suggested_time ?? '';
              const isBusy = busy === `draft-${d.id}`;
              return (
                <li key={d.id} className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-sm font-bold text-white truncate">{d.title || 'Exported Reel'}</span>
                    <span className={`px-2.5 py-0.5 rounded-xl text-[11px] font-bold uppercase ${
                      d.status === 'published' ? 'bg-emerald-500/15 text-emerald-300' :
                      d.status === 'failed' ? 'bg-rose-500/15 text-rose-300' :
                      d.status === 'approved' ? 'bg-cyan-500/15 text-cyan-300' :
                      'bg-amber-500/15 text-amber-300'
                    }`}>
                      {d.status === 'draft' ? 'awaiting approval' : d.status}
                    </span>
                  </div>
                  <p className="text-[11px] font-mono text-slate-400 break-all">Reel path: {d.reel_path}</p>
                  {d.suggested_reason && (
                    <p className="text-[11px] text-cyan-300">Suggested time ({d.suggested_hhmm}): {d.suggested_reason}</p>
                  )}

                  {d.status !== 'published' ? (
                    <>
                      <div className="flex flex-wrap gap-2">
                        {(d.options || []).map((opt) => (
                          <button
                            key={opt.index}
                            type="button"
                            onClick={() => setDraftChoices((prev) => ({
                              ...prev,
                              [d.id]: { option: opt.index, caption: opt.full_caption, time: currentTime },
                            }))}
                            className={`px-3 py-1.5 rounded-xl border text-xs font-semibold cursor-pointer ${
                              optIdx === opt.index
                                ? 'border-fuchsia-500 bg-fuchsia-500/15 text-white'
                                : 'border-slate-800 text-slate-300 hover:border-slate-700'
                            }`}
                          >
                            {opt.index + 1}. {opt.label}
                          </button>
                        ))}
                      </div>
                      <textarea
                        rows={4}
                        value={currentCaption}
                        onChange={(e) => setDraftChoices((prev) => ({
                          ...prev,
                          [d.id]: { option: optIdx, caption: e.target.value, time: currentTime },
                        }))}
                        className={input}
                      />
                      <div className="flex flex-wrap items-center gap-3">
                        <label className="text-xs text-slate-400 flex items-center gap-2">
                          Suggested time:
                          <input
                            value={currentTime}
                            onChange={(e) => setDraftChoices((prev) => ({
                              ...prev,
                              [d.id]: { option: optIdx, caption: currentCaption, time: e.target.value },
                            }))}
                            className="bg-slate-950 border border-slate-800 rounded-xl px-2.5 py-1.5 text-xs font-mono text-slate-100"
                          />
                        </label>
                        <button
                          type="button"
                          disabled={isBusy || !accounts.instagram.connected || (quota?.remaining_today ?? 1) <= 0}
                          onClick={() => void approveDraft(d, true)}
                          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-fuchsia-600 hover:bg-fuchsia-500 text-white text-xs font-bold disabled:opacity-40 cursor-pointer"
                        >
                          {isBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
                          Approve &amp; Publish Reel
                        </button>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void rejectDraft(d.id)}
                          className="px-3 py-2 rounded-xl text-xs text-slate-400 hover:text-rose-300 cursor-pointer"
                        >
                          Dismiss
                        </button>
                      </div>
                    </>
                  ) : (
                    <div className="text-xs text-emerald-300 flex flex-wrap items-center gap-3">
                      <span>Published ({d.publish_status || 'PUBLISHED'}) · Post ID: {d.post_id}</span>
                      {d.permalink && (
                        <a href={d.permalink} target="_blank" rel="noreferrer" className="underline inline-flex items-center gap-1">
                          View on Instagram <ExternalLink className="w-3 h-3" />
                        </a>
                      )}
                    </div>
                  )}
                  {d.error && <p className="text-xs text-rose-300">{d.error}</p>}
                </li>
              );
            })}
          </ul>
        )}

        {publishLogs.length > 0 && (
          <details className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
            <summary className="text-xs font-semibold text-slate-200 cursor-pointer">
              Instagram Publish Log ({publishLogs.length})
            </summary>
            <ul className="mt-3 space-y-1.5 text-[11px] font-mono text-slate-300">
              {publishLogs.slice(0, 15).map((lg) => (
                <li key={lg.id} className="flex flex-wrap justify-between gap-2 border-t border-slate-800/60 pt-1">
                  <span>{lg.logged_at} · {lg.result_status} ({lg.publish_status || '—'})</span>
                  <span className="text-slate-400 truncate max-w-md">{lg.post_id ? `post_id=${lg.post_id}` : lg.error || lg.reel_path}</span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </section>

      {/* Queue */}
      <section className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-5">
        <h3 className="text-sm font-bold text-white flex items-center gap-2">
          <Send className="w-4 h-4 text-blue-400" /> Waiting to post <span className="font-mono text-[11px] text-slate-400">{waiting.length}</span>
        </h3>
        {waiting.length === 0 ? (
          <p className="text-xs text-slate-400">
            Nothing waiting. Edit a clip in My Clips and tick &quot;Add to post queue&quot; before saving; it shows up here once the edit is done.
          </p>
        ) : (
          <ul className="space-y-3">{waiting.map((it, i) => renderItem(it, i))}</ul>
        )}
      </section>

      {done.length > 0 && (
        <section className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-5">
          <h3 className="text-sm font-bold text-white">Posted and failed</h3>
          <ul className="space-y-3">{done.slice(0, 30).map((it, i) => renderItem(it, i))}</ul>
        </section>
      )}
    </div>
  );
}
