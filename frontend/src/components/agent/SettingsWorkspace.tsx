'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { Plus, RefreshCw } from 'lucide-react';
import {
  connectInstagram,
  disconnectSocialAccount,
  exchangeInstagramToken,
  getSocialAccounts,
  refreshInstagramToken,
  startYouTubeOAuth,
  testBrowserCookies,
  type CookieTestResult,
} from '@/lib/api';
import type { ConnectedAccount, SocialAccountsResponse } from '@/types';
import { useAgent } from './AgentContext';
import AgentShell from './AgentShell';
import { Choice, ErrorNote, Panel, Skeleton, Spinner } from './ui';

function tokenText(a: ConnectedAccount) {
  const t = a.token_health;
  if (!t) return null;
  if (t.expired) return { bad: true, text: t.warning || 'The sign-in has expired.' };
  if (t.warning) return { bad: true, text: t.warning };
  if (t.expires_in_days != null) return { bad: false, text: `Sign-in works for ${t.expires_in_days} more days` };
  return { bad: false, text: 'Connected' };
}

export default function SettingsWorkspace() {
  const {
    sysStatus,
    tokenStatus,
    tokenError,
    engine,
    isRefreshingStatus,
    isRefillingTokens,
    handleRefillTokens,
    refreshStatus,
    notify,
    aiProvider,
    apiKey,
    saveAiConfig,
    clipSettings,
    setClipSettings,
  } = useAgent();

  const [accounts, setAccounts] = useState<SocialAccountsResponse | null>(null);
  const [loadingAccounts, setLoadingAccounts] = useState(true);
  const [accountsError, setAccountsError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  // IG inputs
  const [igToken, setIgToken] = useState('');
  const [igBusinessId, setIgBusinessId] = useState('');
  const [igShortToken, setIgShortToken] = useState('');
  const [showIgForm, setShowIgForm] = useState(false);

  // YT inputs
  const [ytClientId, setYtClientId] = useState('');
  const [ytClientSecret, setYtClientSecret] = useState('');
  const [changeYtClient, setChangeYtClient] = useState(false);

  // AI provider local draft
  const [providerEdit, setProviderDraft] = useState<string | null>(null);
  const [keyEdit, setKeyDraft] = useState<string | null>(null);
  const providerDraft = providerEdit ?? aiProvider;
  const keyDraft = keyEdit ?? apiKey;

  // Cookies test
  const [cookieTest, setCookieTest] = useState<CookieTestResult | 'busy' | null>(null);

  const loadAccounts = useCallback(async () => {
    setAccountsError(null);
    try {
      setAccounts(await getSocialAccounts());
    } catch (e) {
      setAccountsError(e instanceof Error ? e.message : 'Unknown error.');
    } finally {
      setLoadingAccounts(false);
    }
  }, []);

  useEffect(() => {
    const first = window.setTimeout(() => void loadAccounts(), 0);
    const onMsg = (e: MessageEvent) => {
      if (e.data === 'autoshorts-social') void loadAccounts();
    };
    window.addEventListener('message', onMsg);
    return () => {
      window.clearTimeout(first);
      window.removeEventListener('message', onMsg);
    };
  }, [loadAccounts]);

  const run = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    try {
      await fn();
      await loadAccounts();
    } catch (e) {
      notify('error', 'That did not work', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const handleConnectIg = () =>
    run('ig-connect', async () => {
      const res = await connectInstagram({
        access_token: igToken.trim(),
        business_id: igBusinessId.trim() || undefined,
      });
      setIgToken('');
      setIgBusinessId('');
      setShowIgForm(false);
      notify('success', 'Instagram connected', `Connected @${res.name}`);
    });

  const handleExchangeIg = () =>
    run('ig-exchange', async () => {
      const res = await exchangeInstagramToken(igShortToken.trim());
      setIgShortToken('');
      notify(
        'success',
        '60-day token saved',
        res.token_health?.expires_in_days != null
          ? `It works for ${res.token_health.expires_in_days} more days.`
          : 'It is stored in .env on this computer.'
      );
    });

  const handleRefreshIg = (accountId?: string) =>
    run(`ig-refresh-${accountId || 'env'}`, async () => {
      const res = await refreshInstagramToken(accountId);
      notify(
        'success',
        'Instagram sign-in renewed',
        res.token_health?.expires_in_days != null
          ? `It works for ${res.token_health.expires_in_days} more days.`
          : undefined
      );
    });

  const handleConnectYt = (accountId?: string) =>
    run(accountId ? `yt-${accountId}` : 'yt-connect', async () => {
      const url = await startYouTubeOAuth({
        client_id: ytClientId.trim() || undefined,
        client_secret: ytClientSecret.trim() || undefined,
        account_id: accountId,
      });
      if (!window.open(url, '_blank', 'width=520,height=680')) {
        throw new Error('Your browser blocked the sign-in window. Allow pop-ups for this page and try again.');
      }
      setYtClientSecret('');
      setChangeYtClient(false);
      notify('info', 'Finish signing in with Google', 'A new window opened. Come back here when it says you are done.');
    });

  const handleRemoveAccount = (id: string, label: string) => {
    if (!window.confirm(`Disconnect ${label}? Scheduled posts for it will not go out.`)) return;
    void run(`dc-${id}`, async () => {
      await disconnectSocialAccount(id);
      notify('info', 'Disconnected', label);
    });
  };

  const igAccounts = accounts?.instagram?.accounts || [];
  const ytAccounts = accounts?.youtube?.accounts || [];
  const needsClient = !accounts?.youtube?.has_client || changeYtClient;

  const accountsBody = (content: React.ReactNode) =>
    loadingAccounts ? (
      <Skeleton className="h-28" label="Loading accounts" />
    ) : !accounts ? (
      <p className="text-sm text-slate-400">Not loaded.</p>
    ) : (
      content
    );

  return (
    <AgentShell title="Settings">
      <div className="space-y-6">
        {accountsError && (
          <ErrorNote title="Could not load your accounts" message={accountsError} onRetry={() => void loadAccounts()} />
        )}

        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-2">
          <Panel id="instagram" title="Instagram" hint="Uses Instagram's official API. The token is stored only on this computer.">
            {accountsBody(
              <div className="space-y-5">
                {igAccounts.length > 0 && (
                  <ul>
                    {igAccounts.map((a) => {
                      const t = tokenText(a);
                      return (
                        <li key={a.id} className="flex flex-wrap items-center gap-2 border-t border-slate-800 py-3 first:border-t-0 first:pt-0">
                          <div className="min-w-0 flex-1 basis-48">
                            <p className="truncate text-[0.9375rem] font-semibold text-slate-50">@{a.name}</p>
                            {t && <p className={`text-xs ${t.bad ? 'text-amber-400' : 'text-slate-400'}`}>{t.text}</p>}
                          </div>
                          {a.token_health?.auto_refreshable && !a.token_health.expired && (
                            <button type="button" disabled={busy === `ig-refresh-${a.id}`} onClick={() => void handleRefreshIg(a.id)} className="btn btn-sm btn-line">
                              {busy === `ig-refresh-${a.id}` && <Spinner />} Renew
                            </button>
                          )}
                          <button type="button" onClick={() => handleRemoveAccount(a.id, `@${a.name}`)} className="btn btn-sm btn-bare">
                            Disconnect
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}

                {!accounts?.instagram?.connected || accounts.instagram.token_health?.expired || showIgForm ? (
                  <form
                    className="space-y-3"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void handleConnectIg();
                    }}
                  >
                    <label className="block">
                      <span className="mb-1 block text-xs font-semibold text-slate-300">Access token</span>
                      <input type="password" autoComplete="off" value={igToken} onChange={(e) => setIgToken(e.target.value)} className="field" />
                    </label>
                    <label className="block">
                      <span className="mb-1 block text-xs font-semibold text-slate-300">Account ID (only if asked for)</span>
                      <input type="text" inputMode="numeric" value={igBusinessId} onChange={(e) => setIgBusinessId(e.target.value)} className="field" />
                    </label>
                    <div className="flex gap-2">
                      <button type="submit" disabled={busy === 'ig-connect' || !igToken.trim()} className="btn btn-main">
                        {busy === 'ig-connect' && <Spinner />} Connect Instagram
                      </button>
                      {showIgForm && (
                        <button type="button" onClick={() => setShowIgForm(false)} className="btn btn-bare">Cancel</button>
                      )}
                    </div>
                  </form>
                ) : (
                  <button type="button" onClick={() => setShowIgForm(true)} className="btn btn-line">
                    <Plus aria-hidden className="h-4 w-4" /> Add or replace a token
                  </button>
                )}

                <details className="border-t border-slate-800 pt-4 text-sm">
                  <summary className="cursor-pointer font-semibold text-slate-200">My token only lasts an hour</summary>
                  <form
                    className="mt-3 space-y-3"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void handleExchangeIg();
                    }}
                  >
                    <p className="text-slate-400">
                      Swap it for one that lasts 60 days. This needs <code className="font-mono">META_APP_SECRET</code> in your .env file.
                    </p>
                    <label className="block">
                      <span className="mb-1 block text-xs font-semibold text-slate-300">One-hour token</span>
                      <input type="password" autoComplete="off" value={igShortToken} onChange={(e) => setIgShortToken(e.target.value)} className="field" />
                    </label>
                    <button type="submit" disabled={busy === 'ig-exchange' || !igShortToken.trim()} className="btn btn-line">
                      {busy === 'ig-exchange' && <Spinner />} Swap token
                    </button>
                  </form>
                </details>
              </div>
            )}
          </Panel>

          <Panel id="youtube" title="YouTube" hint="Sign in with Google, using your own Google Cloud app.">
            {accountsBody(
              <div className="space-y-5">
                {ytAccounts.length > 0 && (
                  <ul>
                    {ytAccounts.map((a) => (
                      <li key={a.id} className="flex flex-wrap items-center gap-2 border-t border-slate-800 py-3 first:border-t-0 first:pt-0">
                        <p className="min-w-0 flex-1 basis-48 truncate text-[0.9375rem] font-semibold text-slate-50">{a.name || 'YouTube channel'}</p>
                        <button type="button" disabled={busy === `yt-${a.id}`} onClick={() => void handleConnectYt(a.id)} className="btn btn-sm btn-line">
                          Sign in again
                        </button>
                        <button type="button" onClick={() => handleRemoveAccount(a.id, a.name || 'YouTube channel')} className="btn btn-sm btn-bare">
                          Disconnect
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                <form
                  className="space-y-3"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void handleConnectYt();
                  }}
                >
                  {needsClient && (
                    <>
                      <label className="block">
                        <span className="mb-1 block text-xs font-semibold text-slate-300">Google client ID</span>
                        <input type="text" autoComplete="off" value={ytClientId} onChange={(e) => setYtClientId(e.target.value)} className="field" />
                      </label>
                      <label className="block">
                        <span className="mb-1 block text-xs font-semibold text-slate-300">Google client secret</span>
                        <input type="password" autoComplete="off" value={ytClientSecret} onChange={(e) => setYtClientSecret(e.target.value)} className="field" />
                      </label>
                      <p className="text-xs text-slate-400">
                        Create a “Desktop app” OAuth client in Google Cloud and turn on the YouTube Data API.
                      </p>
                    </>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="submit"
                      disabled={busy === 'yt-connect' || (needsClient && (!ytClientId.trim() || !ytClientSecret.trim()))}
                      className={`btn ${ytAccounts.length ? 'btn-line' : 'btn-main'}`}
                    >
                      {busy === 'yt-connect' && <Spinner />}
                      {ytAccounts.length ? 'Add another channel' : 'Connect YouTube'}
                    </button>
                    {accounts?.youtube?.has_client && (
                      <button type="button" onClick={() => setChangeYtClient((v) => !v)} className="btn btn-bare">
                        {changeYtClient ? 'Keep the current client' : 'Change the Google client'}
                      </button>
                    )}
                  </div>
                </form>
              </div>
            )}
          </Panel>

          <Panel id="ai" title="AI helper" hint="Optional. It helps pick highlights and write captions. Measuring your posted Reels never uses it.">
            <form
              className="space-y-3"
              onSubmit={(e) => {
                e.preventDefault();
                saveAiConfig(providerDraft, providerDraft === 'local' ? '' : keyDraft.trim());
              }}
            >
              <label className="block">
                <span className="mb-1 block text-xs font-semibold text-slate-300">Helper</span>
                <select value={providerDraft} onChange={(e) => setProviderDraft(e.target.value)} className="field">
                  <option value="local">None, keep everything on this computer</option>
                  <option value="gemini">Google Gemini</option>
                  <option value="openai">OpenAI</option>
                  <option value="anthropic">Anthropic</option>
                  <option value="groq">Groq</option>
                </select>
              </label>
              {providerDraft !== 'local' && (
                <label className="block">
                  <span className="mb-1 block text-xs font-semibold text-slate-300">API key</span>
                  <input type="password" autoComplete="off" value={keyDraft} onChange={(e) => setKeyDraft(e.target.value)} className="field" />
                  <span className="mt-1 block text-xs text-slate-400">
                    Saved in this browser. Clip transcripts are sent to this company when you make clips.
                  </span>
                </label>
              )}
              <button type="submit" disabled={providerDraft !== 'local' && !keyDraft.trim()} className="btn btn-line">Save</button>
            </form>
          </Panel>

          <Panel id="youtube-sign-in" title="Downloads" hint="For videos that YouTube only shows to signed-in people.">
            <div className="space-y-4">
              <div>
                <p className="mb-1 text-xs font-semibold text-slate-300">Best quality to download</p>
                <Choice
                  label="Best quality to download"
                  value={clipSettings.maxQuality || '1080p'}
                  onChange={(q) => setClipSettings((s) => ({ ...s, maxQuality: q }))}
                  options={[
                    { id: '720p', label: '720p' },
                    { id: '1080p', label: '1080p' },
                    { id: 'Best', label: 'Best available' },
                  ]}
                />
              </div>
              <div className="flex flex-wrap items-end gap-2">
                <label className="block min-w-48 flex-1">
                  <span className="mb-1 block text-xs font-semibold text-slate-300">Use the YouTube sign-in from</span>
                  <select
                    value={clipSettings.cookiesFromBrowser || 'none'}
                    onChange={(e) => {
                      setClipSettings((s) => ({ ...s, cookiesFromBrowser: e.target.value }));
                      setCookieTest(null);
                    }}
                    className="field"
                  >
                    <option value="none">No browser</option>
                    <option value="firefox">Firefox (works best)</option>
                    <option value="edge">Microsoft Edge</option>
                    <option value="chrome">Google Chrome</option>
                    <option value="brave">Brave</option>
                  </select>
                </label>
                <button
                  type="button"
                  disabled={!clipSettings.cookiesFromBrowser || clipSettings.cookiesFromBrowser === 'none' || cookieTest === 'busy'}
                  onClick={async () => {
                    setCookieTest('busy');
                    try {
                      setCookieTest(await testBrowserCookies(clipSettings.cookiesFromBrowser || 'none'));
                    } catch (e) {
                      setCookieTest({ ok: false, signed_in: false, message: e instanceof Error ? e.message : String(e) });
                    }
                  }}
                  className="btn btn-line"
                >
                  {cookieTest === 'busy' && <Spinner />} Test
                </button>
              </div>
              {cookieTest && cookieTest !== 'busy' && (
                <p role="status" className={`text-sm ${cookieTest.signed_in ? 'text-emerald-400' : 'text-amber-400'}`}>
                  {cookieTest.message}
                </p>
              )}
              <label className="block">
                <span className="mb-1 block text-xs font-semibold text-slate-300">Or a cookies.txt file</span>
                <input
                  type="text"
                  value={clipSettings.cookiesFile || ''}
                  onChange={(e) => setClipSettings((s) => ({ ...s, cookiesFile: e.target.value }))}
                  placeholder="C:\path\to\cookies.txt"
                  className="field"
                />
              </label>
            </div>
          </Panel>
        </div>

        <Panel
          id="engine"
          title="This computer"
          actions={
            <button type="button" disabled={isRefreshingStatus} onClick={() => void refreshStatus()} className="btn btn-sm btn-line">
              {isRefreshingStatus ? <Spinner /> : <RefreshCw aria-hidden className="h-4 w-4" />} Check again
            </button>
          }
        >
          {engine === 'checking' ? (
            <Skeleton className="h-20" label="Checking this computer" />
          ) : engine === 'offline' ? (
            <ErrorNote title="The backend is off" message="Open PowerShell in the project folder and run .\start.ps1." onRetry={() => void refreshStatus()} />
          ) : (
            <dl className="grid grid-cols-2 gap-x-8 gap-y-4 text-sm lg:grid-cols-4">
              <div>
                <dt className="text-slate-400">Video tools (FFmpeg)</dt>
                <dd className={`font-semibold ${sysStatus?.ffmpegAvailable ? 'text-slate-50' : 'text-rose-400'}`}>
                  {sysStatus ? (sysStatus.ffmpegAvailable ? 'Ready' : 'Missing. Install FFmpeg.') : 'Not known'}
                </dd>
              </div>
              <div>
                <dt className="text-slate-400">Renders on</dt>
                <dd className="font-semibold text-slate-50">{sysStatus ? (/cuda|nvenc/i.test(sysStatus.hardwareAccel) ? 'NVIDIA graphics card' : sysStatus.hardwareAccel) : 'Not known'}</dd>
              </div>
              <div>
                <dt className="text-slate-400">Ollama (local AI)</dt>
                <dd className="font-semibold text-slate-50">{sysStatus ? (sysStatus.ollamaAvailable ? 'Running' : 'Not running (optional)') : 'Not known'}</dd>
              </div>
              <div>
                <dt className="text-slate-400">Clip tokens</dt>
                <dd className="flex flex-wrap items-center gap-2 font-semibold tabular-nums text-slate-50">
                  {tokenStatus ? tokenStatus.tokens_remaining.toLocaleString() : tokenError ? 'Could not load' : 'Not known'}
                  <button type="button" onClick={() => void handleRefillTokens()} disabled={isRefillingTokens} className="btn btn-sm btn-line">
                    {isRefillingTokens && <Spinner />} Add 50,000
                  </button>
                </dd>
              </div>
            </dl>
          )}
        </Panel>
      </div>
    </AgentShell>
  );
}
