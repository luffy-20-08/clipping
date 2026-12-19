'use client';

import React from 'react';
import { AlertCircle, CheckCircle2, Coins, Cpu, Film, PlusCircle, Settings2, ShieldCheck, Sparkles } from 'lucide-react';
import type { ClipSettings, SystemStatus, TokenStatus } from '@/types';
import { testBrowserCookies, type CookieTestResult } from '@/lib/api';

interface SettingsViewProps {
  aiProvider: string;
  apiKey: string;
  onOpenAiModal: () => void;
  sysStatus: SystemStatus | null;
  tokenStatus: TokenStatus | null;
  isRefillingTokens: boolean;
  onRefillTokens: () => void;
  settings: ClipSettings;
  setSettings: React.Dispatch<React.SetStateAction<ClipSettings>>;
  cookieTest: CookieTestResult | 'busy' | null;
  setCookieTest: (r: CookieTestResult | 'busy' | null) => void;
  cookieHighlight: boolean;
  signInCardRef: (el: HTMLDivElement | null) => void;
}

export default function SettingsView({
  aiProvider,
  apiKey,
  onOpenAiModal,
  sysStatus,
  tokenStatus,
  isRefillingTokens,
  onRefillTokens,
  settings,
  setSettings,
  cookieTest,
  setCookieTest,
  cookieHighlight,
  signInCardRef,
}: SettingsViewProps) {
  const remainingTokens = tokenStatus?.tokens_remaining ?? 50000;

  return (
    <div className="space-y-6">
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
        <h2 className="text-lg font-bold text-white">Studio Settings</h2>
        <p className="text-xs text-slate-400 mt-0.5">
          AI provider routing, local hardware telemetry, download quality, and YouTube authentication.
        </p>
      </div>

      {/* AI Highlight Detection */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <h3 className="text-xs font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-indigo-400" />
            <span>AI Highlight Engine</span>
          </h3>
          <button
            type="button"
            onClick={onOpenAiModal}
            className="px-3.5 py-2 bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg text-xs font-semibold flex items-center gap-1.5 cursor-pointer self-start sm:self-auto"
          >
            <Settings2 className="w-3.5 h-3.5" />
            <span>Configure Provider &amp; Key</span>
          </button>
        </div>

        <div className="p-4 bg-slate-950/70 rounded-lg border border-slate-800 flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <span className="text-slate-400 text-[11px]">Active Provider</span>
            <p className="text-white font-bold text-sm mt-0.5">
              {aiProvider === 'gemini'
                ? 'Google Gemini (1.5 / 2.0 Flash)'
                : aiProvider === 'openai'
                ? 'OpenAI (GPT-4o mini)'
                : aiProvider === 'anthropic'
                ? 'Anthropic (Claude 3.5 Haiku)'
                : aiProvider === 'groq'
                ? 'Groq Cloud (Llama 3.3 70B)'
                : 'Zero-Cost Local Heuristics (Whisper + RMS Spikes)'}
            </p>
            <p className="text-xs text-slate-400 mt-1 max-w-xl">
              {aiProvider === 'local'
                ? 'Runs 100% locally via audio energy peaks and speech cadence. No API key required.'
                : `External API key active (${apiKey ? '••••••••' + apiKey.slice(-4) : 'Not entered'}). Falls back to local heuristics if unreachable.`}
            </p>
          </div>
          <span
            className={`px-3 py-1 rounded-md text-xs font-semibold border self-start md:self-auto shrink-0 ${
              aiProvider === 'local'
                ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                : 'bg-indigo-500/10 text-indigo-300 border-indigo-500/30'
            }`}
          >
            {aiProvider === 'local' ? 'Offline Mode' : 'Cloud API Connected'}
          </span>
        </div>
      </div>

      {/* Hardware & Privacy */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-4">
        <h3 className="text-xs font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2">
          <Cpu className="w-4 h-4 text-cyan-400" />
          <span>Hardware &amp; Execution</span>
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
          <div className="p-4 bg-slate-950/70 rounded-lg border border-slate-800 space-y-1">
            <span className="text-slate-400 text-[11px]">Speech-to-Text</span>
            <p className="text-white font-semibold">faster-whisper (small / int8)</p>
          </div>
          <div className="p-4 bg-slate-950/70 rounded-lg border border-slate-800 space-y-1">
            <span className="text-slate-400 text-[11px]">Compute Device</span>
            <p className="text-white font-semibold">
              {sysStatus?.hardwareAccel && sysStatus.hardwareAccel !== 'CPU'
                ? `NVIDIA GPU (${sysStatus.hardwareAccel})`
                : 'CPU (int8 quantized)'}
            </p>
          </div>
          <div className="p-4 bg-slate-950/70 rounded-lg border border-slate-800 space-y-1">
            <span className="text-slate-400 text-[11px]">Video Encoder</span>
            <p className="text-white font-semibold">FFmpeg H.264 (nvenc / libx264)</p>
          </div>
          <div className="p-4 bg-slate-950/70 rounded-lg border border-slate-800 space-y-1">
            <span className="text-slate-400 text-[11px]">Privacy</span>
            <p className="text-emerald-400 font-semibold flex items-center gap-1.5">
              <ShieldCheck className="w-3.5 h-3.5" /> 100% Local
            </p>
          </div>
        </div>
      </div>

      {/* Download Quality & Browser Auth */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-4">
        <h3 className="text-xs font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2">
          <Film className="w-4 h-4 text-indigo-400" />
          <span>Download Quality &amp; YouTube Auth</span>
        </h3>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="p-4 bg-slate-950/70 rounded-lg border border-slate-800 space-y-3">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-white">Max Download Quality</span>
              <span className="font-mono font-bold text-cyan-400">{settings.maxQuality || '1080p'}</span>
            </div>
            <div className="grid grid-cols-3 gap-2">
              {(['720p', '1080p', 'Best'] as const).map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => setSettings({ ...settings, maxQuality: q })}
                  className={`py-2 rounded-lg text-xs font-semibold border cursor-pointer ${
                    (settings.maxQuality || '1080p') === q
                      ? 'bg-indigo-600 text-white border-indigo-500'
                      : 'bg-slate-900 border-slate-800 text-slate-400 hover:text-white'
                  }`}
                >
                  {q}
                </button>
              ))}
            </div>
            <p className="text-[11px] text-slate-400">
              Caps yt-dlp resolution so downloads stay fast and lightweight.
            </p>
          </div>

          <div className="p-4 bg-slate-950/70 rounded-lg border border-slate-800 space-y-3">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-white">Cookies File (cookies.txt)</span>
              <span className="font-mono text-indigo-400">{settings.cookiesFile ? 'Configured' : 'None'}</span>
            </div>
            <input
              type="text"
              value={settings.cookiesFile || ''}
              onChange={(e) => setSettings({ ...settings, cookiesFile: e.target.value })}
              placeholder="C:\path\to\cookies.txt"
              className="w-full text-xs bg-slate-900 border border-slate-800 focus:border-indigo-500 rounded-lg px-3 py-2 text-white placeholder:text-slate-500"
            />
            <p className="text-[11px] text-slate-400">
              Netscape-format cookies.txt for age-gated or bot-checked videos.
            </p>
          </div>

          <div
            id="youtube-sign-in"
            ref={signInCardRef}
            className={`md:col-span-2 p-4 bg-slate-950/70 rounded-lg border space-y-3 transition-colors ${
              cookieHighlight ? 'border-amber-400/80' : 'border-slate-800'
            }`}
          >
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-white">YouTube Browser Sign-In</span>
              <span className="font-mono text-cyan-400 capitalize">{settings.cookiesFromBrowser || 'none'}</span>
            </div>
            <p className="text-[11px] text-slate-400">
              When YouTube asks to confirm you&apos;re not a bot, choose a browser where you&apos;re signed in.
            </p>
            <div className="flex flex-col sm:flex-row gap-2.5">
              <select
                value={settings.cookiesFromBrowser || 'none'}
                onChange={(e) => {
                  setSettings({ ...settings, cookiesFromBrowser: e.target.value });
                  setCookieTest(null);
                }}
                className="flex-1 text-xs bg-slate-900 border border-slate-800 focus:border-indigo-500 rounded-lg px-3 py-2 text-slate-200 cursor-pointer"
              >
                <option value="none">Don&apos;t sign in</option>
                <option value="firefox">Mozilla Firefox (recommended)</option>
                <option value="edge">Microsoft Edge</option>
                <option value="chrome">Google Chrome</option>
                <option value="brave">Brave</option>
              </select>
              <button
                type="button"
                disabled={!settings.cookiesFromBrowser || settings.cookiesFromBrowser === 'none' || cookieTest === 'busy'}
                onClick={async () => {
                  setCookieTest('busy');
                  try {
                    setCookieTest(await testBrowserCookies(settings.cookiesFromBrowser || 'none'));
                  } catch (e) {
                    setCookieTest({ ok: false, signed_in: false, message: e instanceof Error ? e.message : String(e) });
                  }
                }}
                className="px-4 py-2 rounded-lg text-xs font-semibold bg-indigo-600 hover:bg-indigo-500 text-white disabled:opacity-40 cursor-pointer shrink-0"
              >
                {cookieTest === 'busy' ? 'Testing...' : 'Test Cookies'}
              </button>
            </div>
            {cookieTest && cookieTest !== 'busy' ? (
              <p className={`text-[11px] flex items-start gap-1.5 ${cookieTest.signed_in ? 'text-emerald-400' : 'text-amber-400'}`}>
                {cookieTest.signed_in ? <CheckCircle2 className="w-3.5 h-3.5 shrink-0 mt-px" /> : <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-px" />}
                <span>{cookieTest.message}</span>
              </p>
            ) : (
              <p className="text-[11px] text-amber-400/90">
                Chrome, Edge, and Brave often lock cookie databases on Windows. Firefox works most reliably.
              </p>
            )}
          </div>
        </div>
      </div>

      {/* Token Balance Card */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-lg bg-amber-500/10 border border-amber-500/25 flex items-center justify-center text-amber-400">
            <Coins className="w-5 h-5" />
          </div>
          <div>
            <p className="text-xs text-slate-400">Local Processing Quota</p>
            <p className="text-base font-bold font-mono text-white">{remainingTokens.toLocaleString()} tokens</p>
          </div>
        </div>
        <button
          type="button"
          onClick={onRefillTokens}
          disabled={isRefillingTokens}
          className="px-4 py-2 rounded-lg bg-slate-800 hover:bg-indigo-600 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer self-start sm:self-auto"
        >
          <PlusCircle className="w-3.5 h-3.5" />
          <span>{isRefillingTokens ? 'Refilling...' : 'Refill +50,000 Tokens'}</span>
        </button>
      </div>
    </div>
  );
}
