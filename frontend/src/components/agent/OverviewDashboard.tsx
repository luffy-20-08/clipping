'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { RefreshCw, Scissors, Send } from 'lucide-react';
import {
  getInsights,
  getPostQueue,
  getReelsAnalyticsReport,
  getReelsDrafts,
  getReelsRules,
  getTrainingReadiness,
  syncReelsAnalytics,
} from '@/lib/api';
import InsightsChart from '@/components/InsightsChart';
import { useAgent } from './AgentContext';
import AgentShell from './AgentShell';
import { EmptyNote, ErrorNote, Panel, Skeleton, Spinner } from './ui';
import { FeatureTable } from './features';
import { ReadinessCounts, ReadinessTargets, ReelStrip, SampleFolders } from './readiness';
import { QueueApprovalCard, ReelDraftCard, RuleCard, RuleText, needsReview, queueNeedsApproval } from './reviews';
import { useLoad } from './useLoad';
import { errorText } from '@/lib/errors';

const SHOWN = 2;
const compact = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 });
const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export default function OverviewDashboard() {
  const { notify, engine } = useAgent();
  const [allRules, setAllRules] = useState(false);
  const readiness = useLoad(getTrainingReadiness);
  const report = useLoad(getReelsAnalyticsReport);
  const rules = useLoad(getReelsRules);
  const drafts = useLoad(() => getReelsDrafts());
  const queue = useLoad(getPostQueue);
  const insights = useLoad(() => getInsights());
  const [syncing, setSyncing] = useState(false);

  const reloadAll = () =>
    Promise.all([readiness, report, rules, drafts, queue, insights].map((x) => x.reload())).then(() => undefined);
  const reloadPosts = () => Promise.all([drafts.reload(), queue.reload()]).then(() => undefined);

  const update = async () => {
    setSyncing(true);
    try {
      const res = await syncReelsAnalytics({ refresh: true, analyze_local: true });
      if (res.instagram_state === 'ok') {
        notify('success', 'Up to date', `${count(res.synced_count, 'Reel')} checked on Instagram.`);
      } else {
        notify('info', 'Looked at the Reels on this computer', res.instagram_message || 'Connect Instagram in Settings to get their numbers.');
      }
      await reloadAll();
    } catch (e) {
      notify('error', 'Could not update', errorText(e));
    } finally {
      setSyncing(false);
    }
  };

  const reelDrafts = (drafts.data?.drafts || []).filter(needsReview);
  const queueDrafts = (queue.data?.items || []).filter(queueNeedsApproval);
  const posts = reelDrafts.length + queueDrafts.length;
  const suggested = rules.data?.suggested_list || [];
  const approved = rules.data?.approved_list || [];
  const gate = rules.data?.rule_gate;
  const waitingUnknown = Boolean((drafts.error && !drafts.data) || (queue.error && !queue.data) || (rules.error && !rules.data));
  const waitingLoading = drafts.loading || queue.loading || rules.loading;

  const headline = waitingLoading
    ? 'Checking what needs you'
    : waitingUnknown
    ? 'Some of this could not be loaded'
    : posts && suggested.length
    ? `${count(posts, 'post')} and ${count(suggested.length, 'rule')} need your OK`
    : posts
    ? `${count(posts, 'post')} ${posts === 1 ? 'needs' : 'need'} your OK`
    : suggested.length
    ? `${count(suggested.length, 'rule')} ${suggested.length === 1 ? 'needs' : 'need'} your OK`
    : 'Nothing is waiting for you';

  const ig = insights.data?.instagram;
  const yt = insights.data?.youtube;
  const igBroken = ig && (ig.state === 'reconnect' || ig.token_health?.expired);
  const igFailed = ig && ig.state === 'error' && !igBroken;
  const items = [...(ig?.items || []), ...(yt?.items || [])];
  const views = items.reduce((t, i) => t + (i.views || 0), 0);
  const fi = report.data?.feature_insights;
  const everythingDown = engine === 'offline' && [readiness, report, rules, drafts, queue].every((x) => x.error && !x.data);

  if (everythingDown) {
    return (
      <AgentShell title="Agent overview" hideTitle>
        <div className="plate rounded-xl p-6 sm:p-10">
          <p className="sign-type text-4xl leading-[1.05] sm:text-5xl">The backend is off</p>
          <p className="mt-3 max-w-xl text-base">
            Everything here runs on your computer, so this page needs the backend. Open PowerShell in the project folder
            and run <code className="font-mono font-semibold">.\start.ps1</code>.
          </p>
          <button type="button" onClick={() => void reloadAll()} className="btn btn-main mt-6">
            <RefreshCw aria-hidden className="h-4 w-4" /> Try again
          </button>
        </div>
      </AgentShell>
    );
  }

  return (
    <AgentShell title="Agent overview" hideTitle>
      <div className="space-y-6">
        {/* The sign: what needs you, how much it can learn, and the two main jobs */}
        <section className="plate rounded-xl p-6 sm:p-8 lg:p-10">
          <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] lg:items-end lg:gap-12">
            <div>
              <p aria-live="polite" className="sign-type text-4xl leading-[1.05] sm:text-5xl">
                {headline}
              </p>
              <div className="mt-6 flex flex-wrap gap-3">
                <Link href="/studio" className="btn btn-main">
                  <Scissors aria-hidden className="h-4 w-4" /> Clip a video
                </Link>
                <Link href="/publish" className="btn btn-line">
                  <Send aria-hidden className="h-4 w-4" /> Publish
                </Link>
                <button type="button" onClick={() => void update()} disabled={syncing} className="btn btn-line">
                  {syncing ? <Spinner /> : <RefreshCw aria-hidden className="h-4 w-4" />}
                  {syncing ? 'Studying your Reels' : 'Study my Reels'}
                </button>
              </div>
            </div>
            <div className="min-w-0">
              {readiness.data ? (
                <>
                  <p className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
                    <span className="text-[0.9375rem] font-semibold">
                      {readiness.data.progress_percent >= 100
                        ? 'The agent has enough Reels to learn from'
                        : `${readiness.data.counts.reels_with_48h_metrics} of 20 Reels ready to learn from`}
                    </span>
                    <span className="sign-type text-3xl tabular-nums">{readiness.data.progress_percent}%<span className="sr-only"> of everything the agent needs</span></span>
                  </p>
                  <ReelStrip readiness={readiness.data} />
                </>
              ) : readiness.error ? (
                <p role="alert" className="text-sm font-semibold">
                  Training progress could not be loaded. {readiness.error}{' '}
                  <button type="button" onClick={() => void readiness.reload()} className="cursor-pointer underline">
                    Try again
                  </button>
                </p>
              ) : (
                <div role="status" aria-label="Loading training progress" className="h-24 animate-pulse rounded-lg bg-[var(--sign-ink)]/10" />
              )}
            </div>
          </div>
        </section>

        {igBroken && (
          <ErrorNote
            title="Instagram sign-in has expired"
            message={ig?.message || ig?.token_health?.warning || 'Renew it in Settings to get new numbers and to post.'}
            action={{ href: '/settings', label: 'Renew in Settings' }}
          />
        )}
        {igFailed && (
          <ErrorNote title="Instagram did not answer" message={ig?.message} onRetry={() => void insights.reload()} />
        )}
        {!igBroken && ig?.token_health?.warning && (
          <ErrorNote
            title="Instagram sign-in runs out soon"
            message={ig.token_health.warning}
            action={{ href: '/settings', label: 'Renew in Settings' }}
          />
        )}

        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
          <Panel
            id="posts"
            title="Posts waiting for your OK"
            hint="Nothing is posted until you approve it."
            actions={
              posts > SHOWN ? (
                <Link href="/publish" className="btn btn-sm btn-line">
                  See all {posts}
                </Link>
              ) : undefined
            }
          >
            {(drafts.error || queue.error) && (
              <div className="mb-4">
                <ErrorNote title="Could not load the waiting posts" message={drafts.error || queue.error} onRetry={() => void reloadPosts()} />
              </div>
            )}
            {(drafts.loading || queue.loading) && !posts ? (
              <Skeleton className="h-48" label="Loading posts" />
            ) : posts ? (
              <div>
                {reelDrafts.slice(0, SHOWN).map((d) => (
                  <ReelDraftCard
                    key={d.id}
                    draft={d}
                    quota={drafts.data?.quota || null}
                    igConnected={Boolean(ig?.connected)}
                    scheduleOn={Boolean(queue.data?.schedule.enabled)}
                    onChanged={reloadPosts}
                  />
                ))}
                {queueDrafts.slice(0, Math.max(0, SHOWN - reelDrafts.length)).map((i) => (
                  <QueueApprovalCard key={i.id} item={i} onChanged={reloadPosts} />
                ))}
              </div>
            ) : (
              !drafts.error &&
              !queue.error && (
                <EmptyNote
                  title="No posts are waiting"
                  action={
                    <Link href="/publish" className="btn btn-sm btn-line">
                      Prepare a post
                    </Link>
                  }
                >
                  Pick a clip on the Publish page and the agent writes three captions for it.
                </EmptyNote>
              )
            )}
          </Panel>

          <Panel id="rules" title="Rules the agent wants to follow" hint="It only uses rules you approve.">
            {rules.error && !rules.data ? (
              <ErrorNote title="Could not load the rules" message={rules.error} onRetry={() => void rules.reload()} />
            ) : !rules.data ? (
              <Skeleton className="h-40" label="Loading rules" />
            ) : (
              <>
                {suggested.length ? (
                  <ul>
                    {(allRules ? suggested : suggested.slice(0, 3)).map((r) => (
                      <RuleCard
                        key={r.id}
                        rule={r}
                        onChanged={(next) =>
                          rules.setData({
                            ...(rules.data ?? next),
                            suggested_list: next.suggested_list,
                            approved_list: next.approved_list,
                          })
                        }
                      />
                    ))}
                    {suggested.length > 3 && (
                      <li className="border-t border-slate-800 pt-4">
                        <button type="button" aria-expanded={allRules} onClick={() => setAllRules((v) => !v)} className="btn btn-sm btn-bare">
                          {allRules ? 'Show fewer' : `Show ${suggested.length - 3} more`}
                        </button>
                      </li>
                    )}
                  </ul>
                ) : (
                  <EmptyNote title={gate?.unlocked ? 'No new suggestions' : 'Not enough Reels yet'}>
                    {gate?.unlocked
                      ? 'Press “Study my Reels” after you post more, and new suggestions show up here.'
                      : `Suggestions start at ${gate?.min_eligible_reels} Reels that have been up for 48 hours. You have ${gate?.eligible_count}.`}
                  </EmptyNote>
                )}
                {approved.length > 0 && (
                  <details className="mt-5 border-t border-slate-800 pt-4 text-sm">
                    <summary className="cursor-pointer font-semibold text-slate-200">
                      {count(approved.length, 'approved rule')}
                    </summary>
                    <ul className="mt-3 list-disc space-y-2 pl-5 text-slate-300">
                      {approved.map((r) => (
                        <li key={r.id}><RuleText text={r.text} /></li>
                      ))}
                    </ul>
                  </details>
                )}
              </>
            )}
          </Panel>
        </div>

        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
          <Panel
            id="insights"
            title="How your posts are doing"
            hint={items.length ? `${compact.format(views)} views on your last ${count(items.length, 'post')}.` : undefined}
          >
            {insights.error && !insights.data ? (
              <ErrorNote title="Could not load your numbers" message={insights.error} onRetry={() => void insights.reload()} />
            ) : !insights.data ? (
              <Skeleton className="h-64" label="Loading numbers" />
            ) : items.length ? (
              <InsightsChart items={items} />
            ) : ig?.connected || yt?.connected ? (
              !igBroken && !igFailed && <EmptyNote title="No posts yet">Numbers show up here after your first post.</EmptyNote>
            ) : (
              <EmptyNote
                title="No account connected"
                action={
                  <Link href="/settings" className="btn btn-sm btn-main">
                    Connect an account
                  </Link>
                }
              >
                Connect Instagram or YouTube to see views, likes and watch time.
              </EmptyNote>
            )}
          </Panel>

          <Panel
            id="patterns"
            title="What your best Reels do"
            actions={
              <Link href="/analysis" className="btn btn-sm btn-line">
                Every Reel
              </Link>
            }
          >
            {report.error && !report.data ? (
              <ErrorNote title="Could not load the comparison" message={report.error} onRetry={() => void report.reload()} />
            ) : !report.data ? (
              <Skeleton className="h-64" label="Loading comparison" />
            ) : fi && (fi.top?.analyzed_count || fi.bottom?.analyzed_count) ? (
              <FeatureTable insights={fi} />
            ) : (
              <EmptyNote title="Nothing to compare yet">
                Press “Study my Reels”. The agent then measures the opening line, cuts, captions, sound and silence of each
                posted Reel on this computer.
              </EmptyNote>
            )}
          </Panel>
        </div>

        <Panel
          id="training"
          title="What the agent needs from you"
          hint="Your samples stay on this computer and are never added to the code repository."
        >
          {readiness.data ? (
            <div className="grid grid-cols-1 gap-8 lg:grid-cols-3">
              <ReadinessCounts readiness={readiness.data} />
              <ReadinessTargets readiness={readiness.data} />
              <div>
                <h3 className="mb-3 text-sm font-semibold text-slate-100">Put your files here</h3>
                <SampleFolders readiness={readiness.data} />
              </div>
            </div>
          ) : readiness.error ? (
            <ErrorNote title="Could not load the checklist" message={readiness.error} onRetry={() => void readiness.reload()} />
          ) : (
            <Skeleton className="h-48" label="Loading checklist" />
          )}
        </Panel>
      </div>
    </AgentShell>
  );
}
