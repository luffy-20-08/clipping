'use client';

import React, { useState } from 'react';
import { Check, X } from 'lucide-react';
import {
  addToPostQueue,
  approvePostQueueItem,
  approveReelDraft,
  approveReelsRule,
  rejectReelDraft,
  rejectReelsRule,
  removePostQueueItem,
} from '@/lib/api';
import type { DraftsQuota, QueueItem, ReelDraft, ReelsRulesResponse, RuleItem } from '@/types';
import { useAgent } from './AgentContext';
import { BACKEND_URL } from './constants';
import { Spinner } from './ui';
import { errorText } from '@/lib/errors';

/** Drafts that still need a yes or no. Approved ones are on their way and no longer wait for the user. */
export const needsReview = (d: ReelDraft) => d.status === 'draft' || d.status === 'failed';
export const queueNeedsApproval = (i: QueueItem) => i.status === 'draft' && !i.platforms.includes('instagram');

const PLATFORM = { youtube: 'YouTube Shorts', instagram: 'Instagram Reels' } as const;

export function platformNames(item: QueueItem) {
  return item.platforms.map((p) => PLATFORM[p]).join(' and ');
}

export function Poster({ clipId, className = 'w-16' }: { clipId?: string | null; className?: string }) {
  const [failed, setFailed] = useState(false);
  return (
    <div className={`aspect-[9/16] shrink-0 overflow-hidden rounded-md bg-slate-800 ${className}`}>
      {clipId && !failed && (
        // eslint-disable-next-line @next/next/no-img-element -- served by the local backend
        <img
          src={`${BACKEND_URL}/api/clips/${encodeURIComponent(clipId)}/poster`}
          alt=""
          loading="lazy"
          onError={() => setFailed(true)}
          className="h-full w-full object-cover"
        />
      )}
    </div>
  );
}

function useBusy() {
  const { notify } = useAgent();
  const [busy, setBusy] = useState<string | null>(null);
  const run = async (key: string, failTitle: string, fn: () => Promise<void>) => {
    setBusy(key);
    try {
      await fn();
    } catch (e) {
      notify('error', failTitle, errorText(e));
    } finally {
      setBusy(null);
    }
  };
  return { busy, run };
}

export function ReelDraftCard({
  draft: d,
  quota,
  igConnected,
  scheduleOn,
  onChanged,
}: {
  draft: ReelDraft;
  quota: DraftsQuota | null;
  igConnected: boolean;
  scheduleOn: boolean;
  onChanged: () => void | Promise<void>;
}) {
  const { notify } = useAgent();
  const { busy, run } = useBusy();
  const [option, setOption] = useState(d.selected_option ?? 0);
  const [caption, setCaption] = useState(
    d.approved_caption ?? d.options?.[d.selected_option ?? 0]?.full_caption ?? ''
  );
  const name = d.title || 'Untitled Reel';
  const capped = quota ? quota.remaining_today <= 0 : false;
  const blocked = !caption.trim();

  const schedule = () =>
    run('schedule', 'Could not schedule this Reel', async () => {
      await approveReelDraft(d.id, { option_index: option, custom_caption: caption, publish_now: false });
      await addToPostQueue({ clip_id: d.clip_id as string, platforms: ['instagram'], approved_draft_id: d.id });
      notify(
        'success',
        'Approved',
        scheduleOn ? 'It goes out at the next posting time.' : 'The schedule is off. Turn it on under Publish to send it.'
      );
      await onChanged();
    });

  const postNow = () => {
    if (!window.confirm(`Post "${name}" to Instagram now? People will see it straight away.`)) return;
    void run('now', 'Not posted', async () => {
      try {
        await approveReelDraft(d.id, { option_index: option, custom_caption: caption, publish_now: true });
        notify('success', 'Posted to Instagram', name);
      } finally {
        await onChanged();
      }
    });
  };

  const reject = () =>
    run('reject', 'Could not reject this draft', async () => {
      await rejectReelDraft(d.id);
      notify('info', 'Draft rejected', 'The clip stays in your library.');
      await onChanged();
    });

  return (
    <article aria-label={name} className="flex gap-4 border-t border-slate-800 py-5 first:border-t-0 first:pt-0 last:pb-0">
      <Poster clipId={d.clip_id} className="w-20 self-start sm:w-28" />
      <div className="min-w-0 flex-1 space-y-3">
        <div>
          <h3 className="text-base font-semibold text-slate-50">{name}</h3>
          {d.suggested_hhmm && (
            <p className="text-xs text-slate-400" title={d.suggested_reason || undefined}>
              Instagram Reel. Good time to post: {d.suggested_hhmm}
            </p>
          )}
        </div>

        {d.options?.length > 1 && (
          <div role="group" aria-label={`Caption choices for ${name}`} className="flex flex-wrap gap-2">
            {d.options.map((o) => (
              <button
                key={o.index}
                type="button"
                aria-pressed={option === o.index}
                onClick={() => {
                  setOption(o.index);
                  setCaption(o.full_caption);
                }}
                className={`min-h-8 cursor-pointer rounded-md border px-3 text-xs font-semibold ${
                  option === o.index
                    ? 'border-[var(--sign)] bg-[var(--sign)] text-[var(--sign-ink)]'
                    : 'border-slate-700 text-slate-300 hover:border-slate-500 hover:text-slate-50'
                }`}
              >
                {o.label}
              </button>
            ))}
          </div>
        )}

        <label className="block">
          <span className="mb-1 block text-xs font-semibold text-slate-300">Caption</span>
          <textarea
            rows={4}
            maxLength={2200}
            value={caption}
            onChange={(e) => setCaption(e.target.value)}
            className="field"
          />
        </label>

        {d.error && (
          <p role="alert" className="break-words rounded-lg bg-rose-500/10 px-3 py-2 text-sm text-rose-300">
            Last try failed: {d.error}
          </p>
        )}

        <div className="flex flex-wrap items-center gap-2">
          {d.clip_id && (
            <button type="button" disabled={Boolean(busy) || blocked} onClick={() => void schedule()} className="btn btn-main">
              {busy === 'schedule' ? <Spinner /> : <Check aria-hidden className="h-4 w-4" />}
              Approve for the schedule
            </button>
          )}
          <button
            type="button"
            disabled={Boolean(busy) || blocked || capped || !igConnected}
            onClick={postNow}
            className="btn btn-line"
          >
            {busy === 'now' && <Spinner />}
            {busy === 'now' ? 'Posting' : 'Approve and post now'}
          </button>
          <button type="button" disabled={Boolean(busy)} onClick={() => void reject()} className="btn btn-bare">
            {busy === 'reject' ? <Spinner /> : <X aria-hidden className="h-4 w-4" />}
            Reject
          </button>
        </div>
        {(!igConnected || capped) && (
          <p className="text-xs text-slate-400">
            {!igConnected
              ? 'Connect Instagram in Settings before you post.'
              : `Today's limit of ${quota?.daily_cap} Reels is reached. You can post again tomorrow.`}
          </p>
        )}
      </div>
    </article>
  );
}

export function QueueApprovalCard({ item, onChanged }: { item: QueueItem; onChanged: () => void | Promise<void> }) {
  const { notify } = useAgent();
  const { busy, run } = useBusy();
  const text = [item.caption, (item.hashtags || []).join(' ')].filter(Boolean).join('\n');

  return (
    <article aria-label={item.title} className="flex gap-4 border-t border-slate-800 py-5 first:border-t-0 first:pt-0 last:pb-0">
      <Poster clipId={item.clip_id} className="w-20 self-start sm:w-28" />
      <div className="min-w-0 flex-1 space-y-3">
        <div>
          <h3 className="text-base font-semibold text-slate-50">{item.title || item.clip_title}</h3>
          <p className="text-xs text-slate-400">{platformNames(item)}</p>
        </div>
        {text && <p className="line-clamp-4 whitespace-pre-line [overflow-wrap:anywhere] break-words text-sm text-slate-300">{text}</p>}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() =>
              void run('ok', 'Could not approve this post', async () => {
                await approvePostQueueItem(item.id);
                notify('success', 'Approved', 'It joined the posting schedule.');
                await onChanged();
              })
            }
            className="btn btn-main"
          >
            {busy === 'ok' ? <Spinner /> : <Check aria-hidden className="h-4 w-4" />}
            Approve for the schedule
          </button>
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() =>
              void run('no', 'Could not remove this post', async () => {
                await removePostQueueItem(item.id);
                notify('info', 'Post removed', 'The clip stays in your library.');
                await onChanged();
              })
            }
            className="btn btn-bare"
          >
            {busy === 'no' ? <Spinner /> : <X aria-hidden className="h-4 w-4" />}
            Reject
          </button>
        </div>
      </div>
    </article>
  );
}

/** Rules are Markdown bullets in RULES.md: "**Name**: what to do". */
export function RuleText({ text }: { text: string }) {
  const m = text.match(/^\*\*(.+?)\*\*:\s*([\s\S]*)$/);
  const plain = (s: string) => s.replace(/\*\*|`/g, '');
  if (!m) return <>{plain(text)}</>;
  return (
    <>
      <strong className="block font-semibold text-slate-50">{plain(m[1])}</strong>
      {plain(m[2])}
    </>
  );
}

export function RuleCard({ rule, onChanged }: { rule: RuleItem; onChanged: (next: ReelsRulesResponse) => void }) {
  const { notify } = useAgent();
  const { busy, run } = useBusy();
  return (
    <li className="border-t border-slate-800 py-4 first:border-t-0 first:pt-0 last:pb-0">
      <p className="text-[0.9375rem] text-slate-200"><RuleText text={rule.text} /></p>
      <div className="mt-3 flex gap-2">
        <button
          type="button"
          disabled={Boolean(busy)}
          onClick={() =>
            void run('ok', 'Could not approve this rule', async () => {
              onChanged(await approveReelsRule({ id: rule.id, rule: rule.text }));
              notify('success', 'Rule approved', 'The agent uses it from the next clip on.');
            })
          }
          className="btn btn-sm btn-line"
        >
          {busy === 'ok' ? <Spinner /> : <Check aria-hidden className="h-4 w-4" />}
          Approve
        </button>
        <button
          type="button"
          disabled={Boolean(busy)}
          onClick={() =>
            void run('no', 'Could not reject this rule', async () => {
              onChanged(await rejectReelsRule({ id: rule.id, rule: rule.text }));
              notify('info', 'Rule rejected');
            })
          }
          className="btn btn-sm btn-bare"
        >
          {busy === 'no' ? <Spinner /> : <X aria-hidden className="h-4 w-4" />}
          Reject
        </button>
      </div>
    </li>
  );
}
