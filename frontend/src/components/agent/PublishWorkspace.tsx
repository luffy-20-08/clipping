'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { ArrowDown, ArrowUp, ExternalLink, Pencil, Plus, Send, Trash2, X } from 'lucide-react';
import {
  addToPostQueue,
  createReelDraft,
  getLibrary,
  getPostQueue,
  getReelsDrafts,
  getSocialAccounts,
  postQueueItemNow,
  removePostQueueItem,
  updatePostQueueItem,
  updatePostQueueSchedule,
} from '@/lib/api';
import ClockPicker from '@/components/ClockPicker';
import type { QueueItem, QueueSchedule, SocialPlatform } from '@/types';
import { useAgent } from './AgentContext';
import AgentShell from './AgentShell';
import { Choice, EmptyNote, ErrorNote, Panel, Skeleton, Spinner, Switch } from './ui';
import { Poster, QueueApprovalCard, ReelDraftCard, needsReview, platformNames, queueNeedsApproval } from './reviews';
import { useLoad } from './useLoad';

const STATUS: Record<QueueItem['status'], string> = {
  queued: 'Next in line',
  posting: 'Posting now',
  posted: 'Posted',
  partial: 'Partly posted',
  failed: 'Not posted',
  draft: 'Needs your OK',
};

function clock(hhmm: string) {
  const [h, m] = hhmm.split(':').map(Number);
  return new Date(2000, 0, 1, h, m).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
}
const when = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }) : '';

function QueueRow({
  item: it,
  first,
  last,
  canPost,
  onChanged,
}: {
  item: QueueItem;
  first: boolean;
  last: boolean;
  canPost: boolean;
  onChanged: () => Promise<void>;
}) {
  const { notify } = useAgent();
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState({ title: '', caption: '', hashtags: '' });
  const isReel = Boolean(it.approved_draft_id);
  const waiting = it.status === 'queued';

  const run = async (fail: string, fn: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await fn();
      await onChanged();
      return true;
    } catch (e) {
      notify('error', fail, e instanceof Error ? e.message : String(e));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const postNow = () => {
    if (!window.confirm(`Post "${it.title}" to ${platformNames(it)} now?`)) return;
    void run('Not posted', async () => {
      await postQueueItemNow(it.id);
      notify('info', 'Posting started', it.title);
    });
  };

  const links = Object.values(it.results || {}).filter((r) => r?.url);

  return (
    <li className="flex gap-4 border-t border-slate-800 py-4 first:border-t-0 first:pt-0 last:pb-0">
      <Poster clipId={it.clip_id} className="w-12 self-start" />
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-baseline justify-between gap-x-4">
          <span className="min-w-0 truncate text-[0.9375rem] font-semibold text-slate-50">{it.title || it.clip_title}</span>
          <span
            className={`text-xs font-semibold ${
              it.status === 'failed' ? 'text-rose-400' : it.status === 'partial' ? 'text-amber-400' : it.status === 'posted' ? 'text-emerald-400' : 'text-slate-300'
            }`}
          >
            {STATUS[it.status]}
          </span>
        </p>
        <p className="text-xs text-slate-400">
          {platformNames(it)}
          {it.posted_at ? `, ${when(it.posted_at)}` : ''}
          {it.campaign?.title ? `, campaign ${it.campaign.title}` : ''}
        </p>
        {it.error && <p className="mt-2 break-words text-sm text-rose-300">{it.error}</p>}

        {editing ? (
          <form
            className="mt-3 space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              void run('Could not save the text', () =>
                updatePostQueueItem(it.id, {
                  title: text.title,
                  caption: text.caption,
                  hashtags: text.hashtags.split(/[\s,]+/).filter(Boolean).map((t) => (t.startsWith('#') ? t : `#${t}`)),
                })
              ).then((ok) => ok && setEditing(false));
            }}
          >
            {(
              [
                ['title', 'Title'],
                ['caption', 'Description'],
                ['hashtags', 'Hashtags'],
              ] as const
            ).map(([key, label]) => (
              <label key={key} className="block">
                <span className="mb-1 block text-xs font-semibold text-slate-300">{label}</span>
                {key === 'caption' ? (
                  <textarea rows={3} value={text[key]} onChange={(e) => setText({ ...text, [key]: e.target.value })} className="field" />
                ) : (
                  <input value={text[key]} onChange={(e) => setText({ ...text, [key]: e.target.value })} className="field" />
                )}
              </label>
            ))}
            <div className="flex gap-2">
              <button type="submit" disabled={busy} className="btn btn-sm btn-main">Save</button>
              <button type="button" onClick={() => setEditing(false)} className="btn btn-sm btn-bare">Cancel</button>
            </div>
          </form>
        ) : (
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {links.map((r) => (
              <a key={r?.url} href={r?.url} target="_blank" rel="noreferrer" className="btn btn-sm btn-line">
                Open post <ExternalLink aria-hidden className="h-3.5 w-3.5" />
              </a>
            ))}
            {['queued', 'failed', 'partial'].includes(it.status) && (
              <button type="button" disabled={busy || !canPost} onClick={postNow} className="btn btn-sm btn-line">
                {busy ? <Spinner /> : <Send aria-hidden className="h-3.5 w-3.5" />}
                {waiting ? 'Post now' : 'Try again'}
              </button>
            )}
            {waiting && !isReel && (
              <button
                type="button"
                onClick={() => {
                  setText({ title: it.title, caption: it.caption, hashtags: (it.hashtags || []).join(' ') });
                  setEditing(true);
                }}
                className="btn btn-sm btn-bare"
              >
                <Pencil aria-hidden className="h-3.5 w-3.5" /> Edit text
              </button>
            )}
            {waiting && !(first && last) && (
              <>
                <button type="button" disabled={busy || first} aria-label={`Move ${it.title} earlier`} onClick={() => void run('Could not move it', () => updatePostQueueItem(it.id, { move: -1 }))} className="btn btn-sm btn-bare w-9 px-0">
                  <ArrowUp aria-hidden className="h-4 w-4" />
                </button>
                <button type="button" disabled={busy || last} aria-label={`Move ${it.title} later`} onClick={() => void run('Could not move it', () => updatePostQueueItem(it.id, { move: 1 }))} className="btn btn-sm btn-bare w-9 px-0">
                  <ArrowDown aria-hidden className="h-4 w-4" />
                </button>
              </>
            )}
            {it.status !== 'posting' && (
              <button type="button" disabled={busy} onClick={() => void run('Could not remove it', () => removePostQueueItem(it.id))} className="btn btn-sm btn-bare">
                <Trash2 aria-hidden className="h-3.5 w-3.5" /> {waiting ? 'Take off the schedule' : 'Remove from list'}
              </button>
            )}
          </div>
        )}
      </div>
    </li>
  );
}

export default function PublishWorkspace() {
  const { notify, aiProvider, apiKey } = useAgent();
  const accounts = useLoad(getSocialAccounts);
  const queue = useLoad(getPostQueue, 8000);
  const drafts = useLoad(() => getReelsDrafts(), 15000);
  const library = useLoad(getLibrary);

  const [clipId, setClipId] = useState('');
  const [target, setTarget] = useState<SocialPlatform>('instagram');
  const [preparing, setPreparing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [picker, setPicker] = useState<string | null>(null);

  const reload = () => Promise.all([queue.reload(), drafts.reload()]).then(() => undefined);
  const clips = library.data?.clips || [];
  const chosen = clipId || clips[0]?.id || '';
  const schedule = queue.data?.schedule;
  const quota = drafts.data?.quota || null;
  const igConnected = Boolean(accounts.data?.instagram?.connected);
  const ytConnected = Boolean(accounts.data?.youtube?.connected);
  const connected = [...(accounts.data?.instagram?.accounts || []), ...(accounts.data?.youtube?.accounts || [])];
  const items = queue.data?.items || [];
  const scheduledDrafts = new Set(items.map((i) => i.approved_draft_id).filter(Boolean));

  const review = (drafts.data?.drafts || []).filter(needsReview);
  // Approved earlier but in no queue (its post was taken off the schedule): offer it again.
  const loose = (drafts.data?.drafts || []).filter((d) => d.status === 'approved' && !scheduledDrafts.has(d.id));
  const queueReview = items.filter(queueNeedsApproval);
  const waiting = items.filter((i) => i.status === 'queued' || i.status === 'posting');
  const done = items.filter((i) => ['posted', 'partial', 'failed'].includes(i.status)).reverse();
  const logs = drafts.data?.logs || [];
  const reviewCount = review.length + loose.length + queueReview.length;

  const prepare = async () => {
    setPreparing(true);
    try {
      if (target === 'instagram') {
        await createReelDraft({ clip_id: chosen, ai_provider: aiProvider !== 'local' ? aiProvider : undefined, api_key: apiKey || undefined });
        notify('success', 'Draft ready', 'Pick one of the three captions below.');
      } else {
        await addToPostQueue({ clip_id: chosen, platforms: ['youtube'] });
        notify('success', 'Draft ready', 'Check it below.');
      }
      await reload();
    } catch (e) {
      notify('error', 'Could not prepare the post', e instanceof Error ? e.message : String(e));
    } finally {
      setPreparing(false);
    }
  };

  const saveSchedule = async (changes: Partial<QueueSchedule>) => {
    setPicker(null);
    setSaving(true);
    try {
      queue.setData(await updatePostQueueSchedule(changes));
    } catch (e) {
      notify('error', 'Schedule not saved', e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <AgentShell title="Publish" intro="Prepare a post, check it, and let it go out on your schedule. Nothing leaves without your OK.">
      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]">
        <div className="space-y-6">
          <Panel id="prepare" title="Prepare a post">
            {library.error && !library.data ? (
              <ErrorNote title="Could not load your clips" message={library.error} onRetry={() => void library.reload()} />
            ) : !library.data ? (
              <Skeleton className="h-24" label="Loading clips" />
            ) : !clips.length ? (
              <EmptyNote title="No clips yet" action={<Link href="/studio" className="btn btn-sm btn-main">Clip a video</Link>}>
                Make a clip first. It then shows up here.
              </EmptyNote>
            ) : (
              <div className="flex gap-4">
                <Poster key={chosen} clipId={chosen} className="w-16 self-start" />
                <div className="min-w-0 flex-1 space-y-4">
                  <label className="block">
                    <span className="mb-1 block text-xs font-semibold text-slate-300">Clip</span>
                    <select value={chosen} onChange={(e) => setClipId(e.target.value)} className="field">
                      {clips.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.hook_caption || c.post_title || c.title || c.id}
                          {c.duration ? ` (${Math.round(c.duration)} s)` : ''}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="flex flex-wrap items-center gap-3">
                    <Choice
                      label="Where to post"
                      value={target}
                      onChange={setTarget}
                      options={[
                        { id: 'instagram', label: 'Instagram Reel' },
                        { id: 'youtube', label: 'YouTube Short' },
                      ]}
                    />
                    <button type="button" disabled={!chosen || preparing} onClick={() => void prepare()} className="btn btn-main">
                      {preparing ? <Spinner /> : <Plus aria-hidden className="h-4 w-4" />}
                      {preparing ? 'Writing the text' : 'Prepare draft'}
                    </button>
                  </div>
                </div>
              </div>
            )}
          </Panel>

          <Panel id="review" title={reviewCount ? `${reviewCount} waiting for your OK` : 'Waiting for your OK'}>
            {(drafts.error || queue.error) && (
              <div className="mb-4">
                <ErrorNote title="Could not load the drafts" message={drafts.error || queue.error} onRetry={() => void reload()} />
              </div>
            )}
            {!drafts.data || !queue.data ? (
              !drafts.error && !queue.error && <Skeleton className="h-56" label="Loading drafts" />
            ) : reviewCount ? (
              <div>
                {[...review, ...loose].map((d) => (
                  <ReelDraftCard key={d.id} draft={d} quota={quota} igConnected={igConnected} scheduleOn={Boolean(schedule?.enabled)} onChanged={reload} />
                ))}
                {queueReview.map((i) => (
                  <QueueApprovalCard key={i.id} item={i} onChanged={reload} />
                ))}
              </div>
            ) : (
              <EmptyNote title="No drafts to check">Prepare a post above. You get three captions to choose from for Instagram.</EmptyNote>
            )}
          </Panel>

          <Panel id="log" title="Already sent">
            {!queue.data || !drafts.data ? (
              queue.error || drafts.error ? <p className="text-sm text-slate-400">Not loaded.</p> : <Skeleton className="h-24" label="Loading sent posts" />
            ) : !done.length && !logs.length ? (
              <EmptyNote title="Nothing sent yet">Every post and every failed try is listed here.</EmptyNote>
            ) : (
              <>
                {done.length > 0 && (
                  <ul>
                    {done.slice(0, 15).map((i) => (
                      <QueueRow key={i.id} item={i} first last canPost={igConnected || ytConnected} onChanged={reload} />
                    ))}
                  </ul>
                )}
                {logs.length > 0 && (
                  <details className={done.length ? 'mt-5 border-t border-slate-800 pt-4 text-sm' : 'text-sm'} open={!done.length}>
                    <summary className="cursor-pointer font-semibold text-slate-200">Instagram publish log</summary>
                    <ul className="mt-2">
                      {logs.map((l) => (
                        <li key={l.id} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-t border-slate-800 py-2 first:border-t-0">
                          <span className="min-w-0 flex-1 basis-56 break-words text-slate-300">
                            {l.error || (l.caption_used || '').split('\n')[0] || 'Reel'}
                          </span>
                          <span className={`text-xs font-semibold ${l.result_status === 'published' ? 'text-emerald-400' : 'text-rose-400'}`}>
                            {l.result_status === 'published' ? 'Posted' : l.result_status === 'rate_limited' ? 'Daily limit' : 'Failed'}
                          </span>
                          <span className="text-xs text-slate-400">{when(l.logged_at)}</span>
                          {l.permalink && (
                            <a href={l.permalink} target="_blank" rel="noreferrer" className="text-xs font-semibold text-sky-400 underline">
                              Open
                            </a>
                          )}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </>
            )}
          </Panel>
        </div>

        <div className="space-y-6 lg:sticky lg:top-22">
          {accounts.data?.instagram?.token_health?.expired && (
            <ErrorNote
              title="Instagram sign-in has expired"
              message="Reels cannot go out until you paste a new token."
              action={{ href: '/settings#instagram', label: 'Renew in Settings' }}
            />
          )}
          {accounts.error && !accounts.data ? (
            <ErrorNote title="Could not load your accounts" message={accounts.error} onRetry={() => void accounts.reload()} />
          ) : (
            accounts.data &&
            !igConnected &&
            !ytConnected && (
              <Panel id="connect" title="No account connected">
                <p className="mb-4 text-sm text-slate-300">You can prepare drafts now. To post them, connect Instagram or YouTube.</p>
                <Link href="/settings" className="btn btn-main">Connect an account</Link>
              </Panel>
            )
          )}

          <Panel id="schedule" title="Schedule">
            {!queue.data || !schedule ? (
              queue.error ? <p className="text-sm text-slate-400">Not loaded.</p> : <Skeleton className="h-40" label="Loading schedule" />
            ) : (
              <div className="space-y-5">
                <Switch
                  label="Post approved clips by themselves"
                  hint={
                    schedule.enabled
                      ? queue.data.next_slot
                        ? `Next: ${when(queue.data.next_slot)}`
                        : 'Add a time below.'
                      : 'Off. Approved posts wait until you turn this on.'
                  }
                  checked={schedule.enabled}
                  disabled={saving}
                  onChange={(enabled) => void saveSchedule({ enabled })}
                />
                <div className="relative">
                  <h3 className="mb-2 text-xs font-semibold text-slate-300">Times each day</h3>
                  {!schedule.times.length && <p className="mb-2 text-sm text-slate-400">No times yet.</p>}
                  <ul className="flex flex-wrap gap-2">
                    {schedule.times.map((t) => (
                      <li key={t} className="flex items-center rounded-lg border border-slate-700">
                        <button type="button" aria-label={`Change ${clock(t)}`} aria-expanded={picker === t} onClick={() => setPicker(picker === t ? null : t)} className="min-h-9 cursor-pointer pl-3 pr-1 text-sm font-semibold tabular-nums text-slate-100">
                          {clock(t)}
                        </button>
                        <button type="button" disabled={saving} aria-label={`Remove ${clock(t)}`} onClick={() => void saveSchedule({ times: schedule.times.filter((x) => x !== t) })} className="flex min-h-9 w-8 cursor-pointer items-center justify-center text-slate-400 hover:text-rose-400">
                          <X aria-hidden className="h-4 w-4" />
                        </button>
                      </li>
                    ))}
                    <li>
                      <button type="button" aria-expanded={picker === 'new'} onClick={() => setPicker(picker === 'new' ? null : 'new')} className="btn btn-sm btn-line">
                        <Plus aria-hidden className="h-4 w-4" /> Add time
                      </button>
                    </li>
                  </ul>
                  {picker && (
                    <ClockPicker
                      key={picker}
                      value={picker === 'new' ? ['18:00', '15:00', '20:00', '10:00'].find((x) => !schedule.times.includes(x)) || '18:00' : picker}
                      confirmLabel={picker === 'new' ? 'Add time' : 'Change time'}
                      taken={schedule.times.filter((x) => x !== picker)}
                      onCancel={() => setPicker(null)}
                      onConfirm={(v) => void saveSchedule({ times: [...schedule.times.filter((x) => x !== picker), v] })}
                    />
                  )}
                </div>
                <label className="block">
                  <span className="mb-1 block text-xs font-semibold text-slate-300">Who sees YouTube Shorts</span>
                  <select
                    value={schedule.youtube_privacy}
                    disabled={saving}
                    onChange={(e) => void saveSchedule({ youtube_privacy: e.target.value as QueueSchedule['youtube_privacy'] })}
                    className="field"
                  >
                    <option value="public">Everyone</option>
                    <option value="unlisted">Only people with the link</option>
                    <option value="private">Only me</option>
                  </select>
                </label>
                {connected.length > 1 && (
                  <fieldset>
                    <legend className="mb-1 text-xs font-semibold text-slate-300">Post to</legend>
                    {connected.map((a) => {
                      const picked = schedule.accounts ?? connected.map((x) => x.id);
                      const on = picked.includes(a.id);
                      return (
                        <label key={a.id} className="flex min-h-9 cursor-pointer items-center gap-3 text-sm text-slate-100">
                          <input
                            type="checkbox"
                            checked={on}
                            disabled={saving || (on && picked.length === 1)}
                            onChange={() => void saveSchedule({ accounts: on ? picked.filter((x) => x !== a.id) : [...picked, a.id] })}
                            className="h-4 w-4 accent-[var(--sign)]"
                          />
                          {a.name || 'Unnamed account'}
                          <span className="text-xs text-slate-400">{a.platform === 'youtube' ? 'YouTube' : 'Instagram'}</span>
                        </label>
                      );
                    })}
                  </fieldset>
                )}
                <Switch
                  label="Prepare a post after I edit a clip"
                  hint="It still waits for your OK."
                  checked={schedule.queue_edits_by_default}
                  disabled={saving}
                  onChange={(v) => void saveSchedule({ queue_edits_by_default: v })}
                />
                {quota && (
                  <p className="border-t border-slate-800 pt-4 text-sm text-slate-300">
                    Instagram today: <strong className="text-slate-50">{quota.posts_today} of {quota.daily_cap}</strong> Reels posted.
                  </p>
                )}
              </div>
            )}
          </Panel>

          <Panel id="next" title={waiting.length ? `${waiting.length} approved` : 'Approved'}>
            {!queue.data ? (
              queue.error ? <p className="text-sm text-slate-400">Not loaded.</p> : <Skeleton className="h-24" label="Loading approved posts" />
            ) : waiting.length ? (
              <ul>
                {waiting.map((i, n) => (
                  <QueueRow key={i.id} item={i} first={n === 0} last={n === waiting.length - 1} canPost={i.platforms.some((p) => (p === 'youtube' ? ytConnected : igConnected))} onChanged={reload} />
                ))}
              </ul>
            ) : (
              <EmptyNote title="Nothing approved yet">Posts you approve line up here.</EmptyNote>
            )}
          </Panel>
        </div>
      </div>
    </AgentShell>
  );
}
