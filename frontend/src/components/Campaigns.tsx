'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  BadgeCheck,
  Bookmark,
  BookmarkCheck,
  CheckCircle2,
  ExternalLink,
  Link2,
  Loader2,
  Lock,
  Megaphone,
  Plus,
  RefreshCw,
  Scissors,
  Search,
  Trash2,
  X,
} from 'lucide-react';

/** Rules a campaign's clips follow (backend pipeline/campaigns.py build_rules). */
export interface CampaignRules {
  min_sec?: number;
  max_sec?: number;
  hashtags?: string[];
  disclosure_tags?: string[];
  mentions?: string[];
  subtitles_required?: boolean;
  no_watermark?: boolean;
  discord_required?: boolean;
  platforms?: string[];
  languages?: string[];
  min_views?: number;
  min_payout?: number;
  max_payout?: number;
  rate_per_1k?: number;
  requires_application?: boolean;
  source_links?: string[];
  notes?: string[];
  caption_text?: string;
}

export interface StreamMoment {
  t: number;
  end?: number | null;
  label?: string;
}

export interface Campaign {
  id: string;
  source: string;
  source_name: string;
  title: string;
  brand?: string | null;
  avatar?: string | null;
  thumbnail?: string | null;
  category?: string | null;
  description?: string;
  platforms: string[];
  rate_per_1k?: number | null;
  budget_total?: number | null;
  budget_spent?: number | null;
  budget_left?: number | null;
  progress?: number | null;
  creators?: number | null;
  max_payout?: number | null;
  requires_application?: boolean;
  verified?: boolean;
  url?: string | null;
  join_url?: string | null;
  launched_at?: string | null;
  /** 'soon' = announced, not taking clips yet */
  status?: string | null;
  /** payout currency (ClipKontrast pays in INR); USD when missing */
  currency?: string | null;
  /** creator streams with moments worth clipping (ClipKontrast) */
  streams?: { name: string; url: string; moments: StreamMoment[] }[];
  ends_at?: string | null;
  payouts?: { platform: string; rate_per_1k?: number | null; min_payout?: number | null; max_payout?: number | null }[];
  rules: CampaignRules;
  rules_text?: string;
  saved?: boolean;
  import_note?: string | null;
}

/** What the dashboard keeps of the campaign it is clipping for. */
export interface CampaignPick {
  id: string;
  title: string;
  source_name: string;
  url?: string | null;
  rules: CampaignRules;
}

interface Source {
  id: string;
  name: string;
  by?: string;
  url: string;
  live: boolean;
  about: string;
  count: number | null;
  error: string | null;
}

interface CampaignsProps {
  apiBase: string;
  notify: (type: 'success' | 'error' | 'info', title: string, message?: string) => void;
  activeId?: string | null;
  /** start clipping for this campaign (optionally with one of its source links in the link box) */
  onUse: (c: CampaignPick, sourceUrl?: string, moments?: string) => void;
}

type PlatformFilter = 'all' | 'youtube' | 'instagram' | 'tiktok';
type SortKey = 'rate' | 'budget' | 'new';

const PLATFORM_LABEL: Record<string, string> = {
  youtube: 'YouTube',
  instagram: 'Instagram',
  tiktok: 'TikTok',
  x: 'X',
  facebook: 'Facebook',
  snapchat: 'Snapchat',
};
const POSTABLE = ['youtube', 'instagram'];

const CURRENCY_SIGN: Record<string, string> = { USD: '$', INR: '₹', EUR: '€', GBP: '£' };

const money = (v?: number | null, currency?: string | null) => {
  if (v === null || v === undefined) return '—';
  const sign = CURRENCY_SIGN[currency || 'USD'] ?? `${currency} `;
  return v >= 1000
    ? `${sign}${new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(v)}`
    : `${sign}${v % 1 ? v.toFixed(2) : v.toFixed(0)}`;
};

/** seconds -> h:mm:ss / m:ss, as the Clip-worthy moments box reads it */
const clock = (t: number) => {
  const s = Math.max(0, Math.round(t));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`;
};

/** A stream's listed moments as lines for the Clip-worthy moments box. */
export const momentsText = (moments: StreamMoment[]) =>
  moments
    .map((m) => `${clock(m.t)}${m.end ? `-${clock(m.end)}` : ''}${m.label ? ` ${m.label}` : ''}`)
    .join('\n');

const input =
  'w-full bg-slate-950/60 border border-slate-800 rounded-xl px-3 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-[var(--sign)]';

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, { headers: { 'Content-Type': 'application/json' }, ...init });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || `HTTP ${r.status}`);
  return data as T;
}

/** Short list of the rules, for the dashboard chip and the cards. */
export function rulesSummary(r: CampaignRules): string[] {
  const out: string[] = [];
  if (r.min_sec && r.max_sec) out.push(`${r.min_sec}-${r.max_sec} s`);
  else if (r.min_sec) out.push(`at least ${r.min_sec} s`);
  else if (r.max_sec) out.push(`at most ${r.max_sec} s`);
  const tags = [...(r.hashtags || []), ...(r.disclosure_tags || [])];
  if (tags.length) out.push(tags.slice(0, 3).join(' ') + (tags.length > 3 ? ' …' : ''));
  if (r.mentions?.length) out.push(`tag ${r.mentions.slice(0, 2).join(' ')}`);
  if (r.subtitles_required) out.push('captions');
  if (r.no_watermark) out.push('no watermark');
  return out;
}

export const toPick = (c: Campaign): CampaignPick => ({
  id: c.id,
  title: c.title,
  source_name: c.source_name,
  url: c.url,
  rules: c.rules,
});

const splitList = (v: string, pre: string) =>
  v
    .split(/[\s,]+/)
    .map((x) => x.trim())
    .filter((x) => x && x !== pre)
    .map((x) => (x.startsWith(pre) ? x : `${pre}${x}`));

/**
 * Campaigns: paid clipping campaigns from Content Rewards (Whop) and Vyro, plus any campaign added by
 * link or pasted rules. Pick one and the dashboard clips by its rules.
 */
export default function Campaigns({ apiBase, notify, activeId, onUse }: CampaignsProps) {
  const [tab, setTab] = useState<'find' | 'mine'>('find');
  const [browse, setBrowse] = useState<{ campaigns: Campaign[]; sources: Source[]; updated_at: string } | null>(null);
  const [saved, setSaved] = useState<Campaign[]>([]);
  const [offline, setOffline] = useState(false);
  const [loading, setLoading] = useState(false);
  const [query, setQuery] = useState('');
  const [platform, setPlatform] = useState<PlatformFilter>('all');
  const [postableOnly, setPostableOnly] = useState(false);
  const [sort, setSort] = useState<SortKey>('rate');
  const [openId, setOpenId] = useState<string | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [addUrl, setAddUrl] = useState('');
  const [addRules, setAddRules] = useState('');
  const [busy, setBusy] = useState<string | null>(null);

  const loadSaved = useCallback(async () => {
    try {
      setSaved((await call<{ campaigns: Campaign[] }>(`${apiBase}/api/campaigns/saved`)).campaigns);
    } catch {
      /* the browse call reports offline */
    }
  }, [apiBase]);

  const load = useCallback(
    async (refresh: boolean) => {
      setLoading(true);
      try {
        const [b] = await Promise.all([
          call<{ campaigns: Campaign[]; sources: Source[]; updated_at: string }>(`${apiBase}/api/campaigns${refresh ? '?refresh=true' : ''}`),
          loadSaved(),
        ]);
        setBrowse(b);
        setOffline(false);
      } catch {
        setOffline(true);
      } finally {
        setLoading(false);
      }
    },
    [apiBase, loadSaved],
  );

  useEffect(() => {
    const t = window.setTimeout(() => void load(false), 0);
    return () => window.clearTimeout(t);
  }, [load]);

  const savedIds = useMemo(() => new Set(saved.map((c) => c.id)), [saved]);
  const list = useMemo(() => {
    const src = tab === 'find' ? browse?.campaigns || [] : saved;
    const q = query.trim().toLowerCase();
    const out = src.filter((c) => {
      if (platform !== 'all' && !c.platforms.includes(platform)) return false;
      if (postableOnly && !c.platforms.some((p) => POSTABLE.includes(p))) return false;
      if (!q) return true;
      return [c.title, c.brand, c.category, c.description, c.source_name].some((x) => (x || '').toLowerCase().includes(q));
    });
    if (tab === 'mine') return out;
    // campaigns that have not opened yet go after the ones taking clips now
    return out.slice().sort((a, b) =>
      Number(a.status === 'soon') - Number(b.status === 'soon') ||
      (sort === 'rate'
        ? (b.rate_per_1k || 0) - (a.rate_per_1k || 0) || (b.budget_left || 0) - (a.budget_left || 0)
        : sort === 'budget'
          ? (b.budget_left || 0) - (a.budget_left || 0)
          : (b.launched_at || '').localeCompare(a.launched_at || '')),
    );
  }, [tab, browse, saved, query, platform, postableOnly, sort]);

  const toggleSave = async (c: Campaign) => {
    setBusy(`save-${c.id}`);
    try {
      if (savedIds.has(c.id)) {
        await call(`${apiBase}/api/campaigns/${encodeURIComponent(c.id)}`, { method: 'DELETE' });
      } else {
        await call(`${apiBase}/api/campaigns/${encodeURIComponent(c.id)}/save`, { method: 'POST' });
        notify('success', 'Saved to My campaigns', c.title);
      }
      await loadSaved();
    } catch (e) {
      notify('error', 'That did not work', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const addFromLink = async () => {
    setBusy('add');
    try {
      const c = await call<Campaign>(`${apiBase}/api/campaigns/import`, {
        method: 'POST',
        body: JSON.stringify({ url: addUrl, rules_text: addRules }),
      });
      setAddUrl('');
      setAddRules('');
      setAddOpen(false);
      await loadSaved();
      setTab('mine');
      setOpenId(c.id);
      notify('success', 'Campaign added', c.import_note || 'Check the rules it found and fix anything that is off.');
    } catch (e) {
      notify('error', 'Could not add the campaign', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const chip = (active: boolean) =>
    `px-3.5 py-2 rounded-xl text-xs font-semibold cursor-pointer transition-colors border ${
      active ? 'bg-blue-600 text-white border-[var(--sign)]' : 'bg-slate-950/60 text-slate-400 hover:text-slate-100 border-slate-800'
    }`;

  if (offline && !browse) {
    return (
      <p className="text-sm text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-xl p-6">
        Could not reach the backend. Start it with <span className="font-mono text-xs">.\start.ps1</span> (or{' '}
        <span className="font-mono text-xs">backend\venv\Scripts\python.exe backend\run.py</span>) and press Refresh.
      </p>
    );
  }

  return (
    <div className="space-y-8">
      {/* Sources */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {(browse?.sources || []).map((s) => (
          <div key={s.id} className="rounded-xl border border-slate-800 bg-slate-900 p-5 space-y-1.5" title={s.about}>
            <div className="flex items-center gap-2">
              <span className="text-sm font-bold text-white">{s.name}</span>
              {s.by && <span className="text-xs text-slate-500">by {s.by}</span>}
              <a href={s.url} target="_blank" rel="noreferrer" className="ml-auto text-slate-400 hover:text-white" aria-label={`Open ${s.name}`}>
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
            </div>
            {s.live ? (
              s.error ? (
                <p className="text-xs text-rose-300 line-clamp-2">{s.error}</p>
              ) : (
                <p className="text-xs text-slate-400">
                  <span className="font-mono text-emerald-300">{s.count}</span> live campaigns
                </p>
              )
            ) : (
              <p className="text-xs text-slate-400">Add by link (the site can&apos;t be listed here)</p>
            )}
          </div>
        ))}
        {!browse &&
          [0, 1, 2, 3].map((i) => <div key={i} className="h-20 bg-neutral-800/80 animate-pulse rounded-xl" />)}
      </div>

      {/* Toolbar + Search */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={() => setTab('find')} className={chip(tab === 'find')}>
            Find campaigns
          </button>
          <button type="button" onClick={() => setTab('mine')} className={chip(tab === 'mine')}>
            My campaigns <span className="font-mono text-xs">{saved.length}</span>
          </button>
          <span className="w-px h-6 bg-slate-800 mx-1" />
          {(['all', 'youtube', 'instagram', 'tiktok'] as PlatformFilter[]).map((p) => (
            <button key={p} type="button" onClick={() => setPlatform(p)} className={chip(platform === p)}>
              {p === 'all' ? 'All platforms' : PLATFORM_LABEL[p]}
            </button>
          ))}
          <button
            type="button"
            onClick={() => setPostableOnly((v) => !v)}
            className={chip(postableOnly)}
            title="Only campaigns that pay on YouTube or Instagram, where Hookline can post for you"
          >
            Auto-postable
          </button>
          <div className="ml-auto flex items-center gap-2">
            {tab === 'find' && (
              <select
                value={sort}
                onChange={(e) => setSort(e.target.value as SortKey)}
                className="bg-slate-950/70 border border-slate-800 rounded-xl px-3 py-2 text-xs text-slate-200 cursor-pointer"
                aria-label="Sort campaigns"
              >
                <option value="rate">Highest pay</option>
                <option value="budget">Most budget left</option>
                <option value="new">Newest</option>
              </select>
            )}
            <button
              type="button"
              onClick={() => void load(true)}
              disabled={loading}
              title="Campaign lists are kept for 10 minutes; this reads the sites again."
              className="inline-flex items-center gap-2 px-4 py-2 rounded-xl border border-slate-700 bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-100 cursor-pointer disabled:opacity-60"
            >
              {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
              Refresh
            </button>
          </div>
        </div>

        <div className="flex flex-wrap gap-3">
          <div className="relative flex-1 min-w-64">
            <Search className="w-4 h-4 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              aria-label="Search campaigns" placeholder="Search: GTA 6, a streamer, a brand…"
              className={`${input} pl-9`}
            />
          </div>
          <button
            type="button"
            onClick={() => setAddOpen((v) => !v)}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold cursor-pointer transition"
          >
            <Plus className="w-4 h-4" /> Add from link
          </button>
        </div>
      </div>

      {addOpen && (
        <section className="rounded-xl border border-[var(--sign)] bg-slate-900 p-6 space-y-4">
          <div className="space-y-1">
            <h3 className="text-base sign-type text-white flex items-center gap-2">
              <Link2 className="w-4 h-4 text-slate-300" /> Add a campaign from any site
            </h3>
            <p className="text-xs text-slate-400">
              Paste the campaign&apos;s link (ClipAffiliates, Elev8or, a Discord post…) and/or its rules. Length, hashtags, @tags, watermark and caption rules are read from the text; you can fix them afterwards.
            </p>
          </div>
          <input value={addUrl} onChange={(e) => setAddUrl(e.target.value)} placeholder="https://… campaign link" className={input} />
          <textarea
            value={addRules}
            onChange={(e) => setAddRules(e.target.value)}
            rows={5}
            placeholder={'Rules, copied from the campaign page. For example:\nClips 15-60 seconds. Use #gta6 and tag @creator. No watermarks. Captions required.'}
            className={input}
          />
          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy === 'add' || (!addUrl.trim() && !addRules.trim())}
              onClick={() => void addFromLink()}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold disabled:opacity-40 cursor-pointer"
            >
              {busy === 'add' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plus className="w-4 h-4" />} Add campaign
            </button>
            <button type="button" onClick={() => setAddOpen(false)} className="px-4 py-2 rounded-xl text-xs text-slate-300 hover:bg-slate-800 cursor-pointer">
              Cancel
            </button>
          </div>
        </section>
      )}

      {/* Campaign cards */}
      {!browse && tab === 'find' ? (
        <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-3">
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <div key={i} className="h-64 bg-neutral-800/80 animate-pulse rounded-xl" />
          ))}
        </div>
      ) : list.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-8 text-center space-y-2">
          <Megaphone className="w-8 h-8 text-slate-300 mx-auto" />
          <p className="text-sm font-semibold text-white">{tab === 'mine' ? 'No saved campaigns yet' : browse?.campaigns.length ? 'No campaigns match' : 'No campaigns could be loaded'}</p>
          <p className="text-xs text-slate-400">
            {tab === 'mine'
              ? 'Save a campaign from Find campaigns, or add one with Add from link.'
              : browse?.campaigns.length
                ? 'Try another search or platform.'
                : 'The cards above say why. Check your internet connection and press Refresh, or add a campaign from its link.'}
          </p>
        </div>
      ) : (
        <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-3">
          {list.map((c) => (
            <CampaignCard
              key={c.id}
              c={c}
              active={activeId === c.id}
              isSaved={savedIds.has(c.id)}
              busy={busy === `save-${c.id}`}
              onOpen={() => setOpenId(c.id)}
              onSave={() => void toggleSave(c)}
              onUse={() => onUse(toPick(c))}
            />
          ))}
        </div>
      )}

      {openId && (
        <CampaignDetail
          apiBase={apiBase}
          id={openId}
          notify={notify}
          active={activeId === openId}
          onClose={() => setOpenId(null)}
          onChanged={() => void loadSaved()}
          onUse={onUse}
        />
      )}
    </div>
  );
}

function PlatformTags({ platforms }: { platforms: string[] }) {
  return (
    <div className="flex flex-wrap gap-1">
      {platforms.map((p) => (
        <span
          key={p}
          className={`px-2 py-0.5 rounded-xl text-xs font-bold ${
            POSTABLE.includes(p) ? 'bg-emerald-500/15 text-emerald-300' : 'bg-slate-800 text-slate-400'
          }`}
          title={POSTABLE.includes(p) ? 'Hookline can post here for you' : 'Post here by hand'}
        >
          {PLATFORM_LABEL[p] || p}
        </span>
      ))}
    </div>
  );
}

function CampaignCard({
  c,
  active,
  isSaved,
  busy,
  onOpen,
  onSave,
  onUse,
}: {
  c: Campaign;
  active: boolean;
  isSaved: boolean;
  busy: boolean;
  onOpen: () => void;
  onSave: () => void;
  onUse: () => void;
}) {
  const left = c.budget_left;
  const pctLeft = c.budget_total ? Math.max(0, Math.min(100, ((left ?? 0) / c.budget_total) * 100)) : null;
  const summary = rulesSummary(c.rules);
  return (
    <article
      className={`lift flex flex-col rounded-xl border bg-slate-900 overflow-hidden transition-colors ${active ? 'border-amber-400/70 ring-1 ring-amber-400/40' : 'border-slate-800 hover:border-[var(--sign)]'}`}
    >
      <button type="button" onClick={onOpen} className="text-left cursor-pointer">
        {c.thumbnail ? (
          // eslint-disable-next-line @next/next/no-img-element -- campaign art from the marketplace CDN
          <img src={c.thumbnail} alt="" loading="lazy" className="w-full aspect-[16/7] object-cover bg-slate-950" />
        ) : (
          <div className="w-full aspect-[16/7] bg-[var(--sign)]/15 flex items-center justify-center">
            <Megaphone className="w-8 h-8 text-slate-300" />
          </div>
        )}
      </button>
      <div className="flex-1 flex flex-col p-6 gap-4">
        <div className="flex items-start gap-3">
          {c.avatar && (
            // eslint-disable-next-line @next/next/no-img-element -- brand logo from the marketplace CDN
            <img src={c.avatar} alt="" loading="lazy" className="w-9 h-9 rounded-xl object-cover bg-slate-950 shrink-0" />
          )}
          <div className="min-w-0 flex-1">
            <button type="button" onClick={onOpen} className="block text-left text-sm font-bold text-white hover:text-slate-300 line-clamp-2 cursor-pointer">
              {c.title}
            </button>
            <p className="text-xs text-slate-400 truncate flex items-center gap-1">
              {c.brand || c.source_name}
              {c.verified && <BadgeCheck className="w-3 h-3 text-cyan-400" />}
              <span className="text-slate-600">·</span> {c.source_name}
            </p>
          </div>
        </div>

        <div className="flex items-end justify-between gap-4">
          <div>
            <p className="text-2xl font-extrabold font-mono text-white">{c.rate_per_1k ? money(c.rate_per_1k, c.currency) : '—'}</p>
            <p className="text-xs text-slate-400">per 1,000 views{c.max_payout ? ` · up to ${money(c.max_payout, c.currency)} a clip` : ''}</p>
          </div>
          {left !== null && left !== undefined && (
            <div className="text-right">
              <p className="text-sm font-bold font-mono text-emerald-300">{money(left, c.currency)}</p>
              <p className="text-xs text-slate-400">budget left</p>
            </div>
          )}
        </div>
        {pctLeft !== null && (
          <div className="h-1.5 rounded-xl bg-slate-800 overflow-hidden" title={`${money(c.budget_spent, c.currency)} of ${money(c.budget_total, c.currency)} paid out`}>
            <div className="h-full bg-emerald-400/70 rounded-xl" style={{ width: `${pctLeft}%` }} />
          </div>
        )}

        <PlatformTags platforms={c.platforms} />
        {summary.length > 0 && <p className="text-xs text-cyan-300 line-clamp-2">{summary.join(' · ')}</p>}
        {c.status === 'soon' && (
          <p className="text-xs text-cyan-300">
            Starts {c.launched_at ? new Date(c.launched_at).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }) : 'soon'}: clips count from then
          </p>
        )}
        {c.requires_application && (
          <p className="text-xs text-amber-300 flex items-center gap-1">
            <Lock className="w-3 h-3" /> Apply on {c.source_name} first
          </p>
        )}

        <div className="mt-auto flex items-center gap-2">
          <button
            type="button"
            onClick={onUse}
            className={`flex-1 inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold cursor-pointer transition ${
              active ? 'bg-amber-500/20 text-amber-200 border border-amber-500/35' : 'bg-blue-600 hover:bg-blue-500 text-white'
            }`}
          >
            {active ? <CheckCircle2 className="w-4 h-4" /> : <Scissors className="w-4 h-4" />}
            {active ? 'Clipping for this' : 'Clip for this'}
          </button>
          <button type="button" onClick={onOpen} className="px-3 py-2.5 rounded-xl text-xs text-slate-300 hover:text-white hover:bg-slate-800 cursor-pointer">
            Rules
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onSave}
            title={isSaved ? 'Remove from My campaigns' : 'Save to My campaigns'}
            className="p-2.5 rounded-xl text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer disabled:opacity-40"
          >
            {isSaved ? <BookmarkCheck className="w-4 h-4 text-slate-300" /> : <Bookmark className="w-4 h-4" />}
          </button>
        </div>
      </div>
    </article>
  );
}

interface RuleDraft {
  min_sec: string;
  max_sec: string;
  hashtags: string;
  disclosure_tags: string;
  mentions: string;
  subtitles_required: boolean;
  no_watermark: boolean;
  caption_text: string;
  rules_text: string;
}

const draftOf = (c: Campaign): RuleDraft => ({
  min_sec: c.rules.min_sec ? String(c.rules.min_sec) : '',
  max_sec: c.rules.max_sec ? String(c.rules.max_sec) : '',
  hashtags: (c.rules.hashtags || []).join(' '),
  disclosure_tags: (c.rules.disclosure_tags || []).join(' '),
  mentions: (c.rules.mentions || []).join(' '),
  subtitles_required: Boolean(c.rules.subtitles_required),
  no_watermark: Boolean(c.rules.no_watermark),
  caption_text: c.rules.caption_text || '',
  rules_text: c.rules_text || '',
});

function CampaignDetail({
  apiBase,
  id,
  notify,
  active,
  onClose,
  onChanged,
  onUse,
}: {
  apiBase: string;
  id: string;
  notify: CampaignsProps['notify'];
  active: boolean;
  onClose: () => void;
  onChanged: () => void;
  onUse: CampaignsProps['onUse'];
}) {
  const [c, setC] = useState<Campaign | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [draft, setDraft] = useState<RuleDraft | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let gone = false;
    call<Campaign>(`${apiBase}/api/campaigns/${encodeURIComponent(id)}`)
      .then((x) => {
        if (gone) return;
        setC(x);
        setDraft(draftOf(x));
      })
      .catch((e) => !gone && setErr(e instanceof Error ? e.message : String(e)));
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => {
      gone = true;
      window.removeEventListener('keydown', onKey);
    };
  }, [apiBase, id, onClose]);

  const changed = c && draft && JSON.stringify(draft) !== JSON.stringify(draftOf(c));

  const saveRules = async (reset = false): Promise<Campaign | null> => {
    if (!c || !draft) return null;
    setSaving(true);
    try {
      const body = reset
        ? { reset_rules: true }
        : {
            rules: {
              min_sec: draft.min_sec ? Number(draft.min_sec) : null,
              max_sec: draft.max_sec ? Number(draft.max_sec) : null,
              hashtags: splitList(draft.hashtags, '#'),
              disclosure_tags: splitList(draft.disclosure_tags, '#'),
              mentions: splitList(draft.mentions, '@'),
              subtitles_required: draft.subtitles_required,
              no_watermark: draft.no_watermark,
              caption_text: draft.caption_text,
            },
            rules_text: draft.rules_text,
          };
      const x = await call<Campaign>(`${apiBase}/api/campaigns/${encodeURIComponent(c.id)}`, { method: 'PATCH', body: JSON.stringify(body) });
      setC({ ...c, ...x });
      setDraft(draftOf({ ...c, ...x }));
      onChanged();
      notify('success', reset ? 'Rules reset to what the campaign says' : 'Rules saved', 'New clips for this campaign follow them.');
      return { ...c, ...x };
    } catch (e) {
      notify('error', 'Could not save the rules', e instanceof Error ? e.message : String(e));
      return null;
    } finally {
      setSaving(false);
    }
  };

  const startClipping = async (sourceUrl?: string, moments?: string) => {
    let cur = c;
    if (changed) cur = await saveRules();
    if (!cur) return;
    onUse(toPick(cur), sourceUrl, moments);
    onClose();
  };

  const field = (label: string, el: React.ReactNode, hint?: string) => (
    <label className="block space-y-1.5" title={hint}>
      <span className="text-xs font-semibold text-slate-300">{label}</span>
      {el}
    </label>
  );
  const noPost = c && c.platforms.length > 0 && !c.platforms.some((p) => POSTABLE.includes(p));

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/80 backdrop-blur-sm flex items-start justify-center p-4 md:p-8 overflow-y-auto" onClick={onClose}>
      <div
        className="w-full max-w-3xl rounded-xl border border-slate-800 bg-slate-900 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label="Campaign rules"
      >
        <header className="flex items-start gap-4 p-6 border-b border-slate-800">
          <div className="min-w-0 flex-1 space-y-1">
            <p className="text-xs text-slate-400">{c ? `${c.brand || ''}${c.brand ? ' · ' : ''}${c.source_name}` : 'Loading…'}</p>
            <h3 className="text-lg sign-type text-white">{c?.title || ' '}</h3>
            {c && (
              <p className="text-xs text-slate-300">
                <span className="font-mono font-bold text-white">{c.rate_per_1k ? money(c.rate_per_1k, c.currency) : '—'}</span> per 1,000 views
                {c.budget_left != null && (
                  <>
                    {' '}
                    · <span className="font-mono text-emerald-300">{money(c.budget_left, c.currency)}</span> budget left
                  </>
                )}
              </p>
            )}
          </div>
          <button type="button" onClick={onClose} className="p-2 rounded-xl text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer" aria-label="Close">
            <X className="w-5 h-5" />
          </button>
        </header>

        {err ? (
          <p className="m-6 text-sm text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-xl p-4">{err}</p>
        ) : !c || !draft ? (
          <div className="p-6 space-y-4">
            <div className="h-24 bg-neutral-800/80 animate-pulse rounded-xl" />
            <div className="h-48 bg-neutral-800/80 animate-pulse rounded-xl" />
          </div>
        ) : (
          <div className="p-6 space-y-6">
            {noPost && (
              <p className="flex items-start gap-2 text-xs text-amber-200 bg-amber-500/10 border border-amber-500/30 rounded-xl p-4">
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                This campaign pays on {c.platforms.map((p) => PLATFORM_LABEL[p] || p).join(', ')} only. Hookline makes the clips; upload them there yourself.
              </p>
            )}
            {c.import_note && <p className="text-xs text-amber-200">{c.import_note}</p>}

            {c.description && (
              <section className="space-y-2">
                <h4 className="text-xs font-bold text-slate-200">What the campaign says</h4>
                <p className="text-xs text-slate-300 whitespace-pre-line max-h-48 overflow-y-auto rounded-xl bg-slate-950/40 border border-slate-800 p-4">
                  {c.description}
                </p>
              </section>
            )}

            <div className="grid gap-4 sm:grid-cols-3">
              <div className="rounded-xl border border-slate-800 bg-slate-950/40 p-4">
                <p className="text-xs text-slate-400">Pays on</p>
                <PlatformTags platforms={c.platforms} />
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/40 p-4">
                <p className="text-xs text-slate-400">Per clip</p>
                <p className="text-xs font-mono text-white">
                  {c.rules.min_payout ? `from ${money(c.rules.min_payout, c.currency)}` : ''}
                  {c.rules.min_payout && (c.max_payout || c.rules.max_payout) ? ' · ' : ''}
                  {c.max_payout || c.rules.max_payout ? `up to ${money(c.max_payout || c.rules.max_payout, c.currency)}` : !c.rules.min_payout ? '—' : ''}
                </p>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/40 p-4">
                <p className="text-xs text-slate-400">Before it pays</p>
                <p className="text-xs text-white">
                  {c.rules.min_views ? <span className="font-mono">{c.rules.min_views.toLocaleString()} views</span> : 'Any views'}
                  {c.requires_application ? ' · apply first' : ''}
                  {c.rules.discord_required ? ' · join their Discord' : ''}
                </p>
              </div>
            </div>

            <section className="space-y-4">
              <div className="flex items-center justify-between gap-4">
                <h4 className="text-xs font-bold text-slate-200">Rules your clips follow</h4>
                <button type="button" disabled={saving} onClick={() => void saveRules(true)} className="text-xs text-slate-400 hover:text-white cursor-pointer" title="Forget your changes and use what the campaign says">
                  Reset
                </button>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                {field(
                  'Shortest clip (seconds)',
                  <input value={draft.min_sec} onChange={(e) => setDraft({ ...draft, min_sec: e.target.value.replace(/[^\d.]/g, '') })} inputMode="numeric" placeholder="no limit" className={input} />,
                  'Clips are cut to fit this range',
                )}
                {field(
                  'Longest clip (seconds)',
                  <input value={draft.max_sec} onChange={(e) => setDraft({ ...draft, max_sec: e.target.value.replace(/[^\d.]/g, '') })} inputMode="numeric" placeholder="no limit" className={input} />,
                )}
                {field(
                  'Hashtags to use',
                  <input value={draft.hashtags} onChange={(e) => setDraft({ ...draft, hashtags: e.target.value })} placeholder="#gta6 #brand" className={input} />,
                  'Put first in every post for this campaign',
                )}
                {field(
                  'Ad disclosure tags',
                  <input value={draft.disclosure_tags} onChange={(e) => setDraft({ ...draft, disclosure_tags: e.target.value })} placeholder="#ad #paidpartner" className={input} />,
                  'Paid partnership tags some campaigns require (FTC)',
                )}
                {field(
                  'Accounts to tag',
                  <input value={draft.mentions} onChange={(e) => setDraft({ ...draft, mentions: e.target.value })} placeholder="@creator" className={input} />,
                  'Added to the caption',
                )}
                {field(
                  'Text to add to every caption',
                  <input value={draft.caption_text} onChange={(e) => setDraft({ ...draft, caption_text: e.target.value })} placeholder="e.g. Full stream on twitch.tv/…" className={input} />,
                )}
              </div>
              <div className="flex flex-wrap gap-6 text-xs text-slate-200">
                <label className="flex items-center gap-2 cursor-pointer">
                  <input type="checkbox" checked={draft.subtitles_required} onChange={(e) => setDraft({ ...draft, subtitles_required: e.target.checked })} className="accent-[var(--sign)]" />
                  Captions required (always burned in)
                </label>
                <label className="flex items-center gap-2 cursor-pointer">
                  <input type="checkbox" checked={draft.no_watermark} onChange={(e) => setDraft({ ...draft, no_watermark: e.target.checked })} className="accent-[var(--sign)]" />
                  No watermark (your logo is left off)
                </label>
              </div>
              {field(
                'More rules (paste the full brief here)',
                <textarea value={draft.rules_text} onChange={(e) => setDraft({ ...draft, rules_text: e.target.value })} rows={4} placeholder="Paste the campaign's brief; length, hashtags, @tags and watermark rules in it are read too." className={input} />,
              )}
              {changed && (
                <button type="button" disabled={saving} onClick={() => void saveRules()} className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-violet-600 text-white text-xs font-bold disabled:opacity-40 cursor-pointer">
                  {saving && <Loader2 className="w-3.5 h-3.5 animate-spin" />} Save rules
                </button>
              )}
            </section>

            {(c.rules.notes?.length || 0) > 0 && (
              <section className="space-y-2">
                <h4 className="text-xs font-bold text-slate-200">Other things the brief asks for</h4>
                <ul className="space-y-1 text-xs text-slate-300 list-disc pl-5">
                  {c.rules.notes!.map((n) => (
                    <li key={n}>{n}</li>
                  ))}
                </ul>
                <p className="text-xs text-slate-500">These can&apos;t be checked automatically; keep them in mind when you pick clips.</p>
              </section>
            )}

            {(c.streams?.length || 0) > 0 && (
              <section className="space-y-2">
                <h4 className="text-xs font-bold text-slate-200">Streams and moments the campaign suggests</h4>
                <ul className="space-y-2">
                  {c.streams!.map((st) => (
                    <li key={st.url} className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-800 bg-slate-950/40 p-3 text-xs">
                      <div className="min-w-0 flex-1">
                        <a href={st.url} target="_blank" rel="noreferrer" className="block font-semibold text-slate-100 hover:text-slate-300 truncate">
                          {st.name}
                        </a>
                        <p className="text-xs text-slate-400">
                          <span className="font-mono">{st.moments.length}</span> moments
                          {st.moments.length > 0 && <span className="font-mono"> · {clock(st.moments[0].t)}–{clock(st.moments[st.moments.length - 1].end || st.moments[st.moments.length - 1].t)}</span>}
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => void startClipping(st.url, st.moments.length ? momentsText(st.moments) : undefined)}
                        title="Puts this stream in the link box and its moments in Clip-worthy moments, so each clip is cut around one of them"
                        className="shrink-0 px-3 py-1.5 rounded-xl bg-violet-600 hover:bg-violet-500 text-white font-semibold cursor-pointer"
                      >
                        {st.moments.length ? `Clip these ${st.moments.length} moments` : 'Clip this stream'}
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {(c.rules.source_links?.length || 0) > 0 && !(c.streams?.length) && (
              <section className="space-y-2">
                <h4 className="text-xs font-bold text-slate-200">Content to clip</h4>
                <ul className="space-y-2">
                  {c.rules.source_links!.map((u) => (
                    <li key={u} className="flex items-center gap-3 text-xs">
                      <a href={u} target="_blank" rel="noreferrer" className="font-mono text-xs text-slate-300 hover:underline truncate flex-1">
                        {u}
                      </a>
                      {/(youtube\.com|youtu\.be|twitch\.tv|kick\.com)/i.test(u) && (
                        <button type="button" onClick={() => void startClipping(u)} className="shrink-0 px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 font-semibold cursor-pointer">
                          Clip this video
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            )}

            <footer className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-800">
              <button
                type="button"
                onClick={() => void startClipping()}
                className={`inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold cursor-pointer ${
                  active ? 'bg-amber-500/20 text-amber-200' : 'bg-violet-600 hover:bg-violet-500 text-white'
                }`}
              >
                {active ? <CheckCircle2 className="w-4 h-4" /> : <Scissors className="w-4 h-4" />}
                {active ? 'Clipping for this (update rules)' : 'Clip for this campaign'}
              </button>
              {(c.join_url || c.url) && (
                <a
                  href={c.join_url || c.url || undefined}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl text-xs font-semibold text-slate-200 hover:bg-slate-800"
                >
                  {c.requires_application ? 'Apply' : 'Join'} on {c.source_name} <ExternalLink className="w-3.5 h-3.5" />
                </a>
              )}
              {c.saved && (
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      await call(`${apiBase}/api/campaigns/${encodeURIComponent(c.id)}`, { method: 'DELETE' });
                      onChanged();
                      onClose();
                    } catch (e) {
                      notify('error', 'Could not remove it', e instanceof Error ? e.message : String(e));
                    }
                  }}
                  className="ml-auto inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs text-slate-400 hover:text-rose-300 hover:bg-rose-500/10 cursor-pointer"
                >
                  <Trash2 className="w-3.5 h-3.5" /> Remove from My campaigns
                </button>
              )}
            </footer>
          </div>
        )}
      </div>
    </div>
  );
}
