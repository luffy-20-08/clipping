'use client';

import React, { createContext, useCallback, useContext, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { getSystemStatus, getTokenStatus, refillTokens } from '@/lib/api';
import type { ClipSettings, SystemStatus, TokenStatus } from '@/types';
import { DEFAULT_SETTINGS, type ToastNotice } from './constants';
import { NO_REASON, errorText } from '@/lib/errors';

interface AgentContextValue {
  sysStatus: SystemStatus | null;
  tokenStatus: TokenStatus | null;
  /** Whether the local backend answers. */
  engine: 'checking' | 'online' | 'offline';
  tokenError: string | null;
  isRefreshingStatus: boolean;
  isRefillingTokens: boolean;
  refreshStatus: () => Promise<void>;
  handleRefillTokens: () => Promise<void>;
  isDarkMode: boolean;
  toggleTheme: () => void;
  toasts: ToastNotice[];
  notify: (type: 'success' | 'error' | 'info', title: string, message?: string) => void;
  aiProvider: string;
  apiKey: string;
  saveAiConfig: (provider: string, key: string) => void;
  clipSettings: ClipSettings;
  setClipSettings: React.Dispatch<React.SetStateAction<ClipSettings>>;
}

const AgentContext = createContext<AgentContextValue | null>(null);

const subscribeTheme = (onChange: () => void) => {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
  return () => observer.disconnect();
};
const readIsDark = () => !document.documentElement.classList.contains('light');

export function AgentProvider({ children }: { children: React.ReactNode }) {
  const isDarkMode = useSyncExternalStore(subscribeTheme, readIsDark, () => true);
  const [sysStatus, setSysStatus] = useState<SystemStatus | null>(null);
  const [tokenStatus, setTokenStatus] = useState<TokenStatus | null>(null);
  const [engine, setEngine] = useState<'checking' | 'online' | 'offline'>('checking');
  const [tokenError, setTokenError] = useState<string | null>(null);
  const [isRefreshingStatus, setIsRefreshingStatus] = useState(false);
  const [isRefillingTokens, setIsRefillingTokens] = useState(false);
  const [toasts, setToasts] = useState<ToastNotice[]>([]);
  const [aiProvider, setAiProvider] = useState('local');
  const [apiKey, setApiKey] = useState('');
  const [clipSettings, setClipSettings] = useState<ClipSettings>(DEFAULT_SETTINGS);
  const toastSeqRef = useRef(0);
  // the defaults must not be saved over the user's settings before those are read
  const [settingsLoaded, setSettingsLoaded] = useState(false);

  const notify = useCallback((type: 'success' | 'error' | 'info', title: string, message?: string) => {
    toastSeqRef.current += 1;
    const id = `toast-${toastSeqRef.current}`;
    setToasts((prev) => [...prev, { id, type, title, message: message?.trim() || (type === 'error' ? NO_REASON : undefined) }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, type === 'error' ? 8000 : 4500);
  }, []);

  // Anything that breaks outside a try/catch still gets a message instead of failing silently.
  useEffect(() => {
    let last = '';
    let lastAt = 0;
    const show = (reason: unknown) => {
      const name = (reason as { name?: string } | null)?.name;
      if (name === 'AbortError' || name === 'NotAllowedError') return; // a player that was stopped or not allowed to autoplay
      const text = errorText(reason);
      if (text === last && Date.now() - lastAt < 15000) return;
      last = text;
      lastAt = Date.now();
      notify('error', 'Something on this page went wrong', text);
    };
    const onError = (e: ErrorEvent) => {
      // no error object: browser notices such as "ResizeObserver loop"; other origins: extensions
      if (e.error && (!e.filename || e.filename.startsWith(window.location.origin) || e.filename.startsWith('webpack'))) show(e.error);
    };
    const onRejection = (e: PromiseRejectionEvent) => show(e.reason);
    window.addEventListener('error', onError);
    window.addEventListener('unhandledrejection', onRejection);
    return () => {
      window.removeEventListener('error', onError);
      window.removeEventListener('unhandledrejection', onRejection);
    };
  }, [notify]);

  const toggleTheme = useCallback(() => {
    const root = document.documentElement;
    const next = root.classList.contains('light') ? 'dark' : 'light';
    root.classList.add('theme-switching');
    root.classList.remove('dark', 'light');
    root.classList.add(next);
    try {
      localStorage.setItem('hookline-theme', next);
    } catch {
      // ignore private storage error
    }
    window.setTimeout(() => root.classList.remove('theme-switching'), 300);
  }, []);

  const refreshStatus = useCallback(async () => {
    setIsRefreshingStatus(true);
    const [s, t] = await Promise.allSettled([getSystemStatus(), getTokenStatus()]);
    if (s.status === 'fulfilled') setSysStatus(s.value);
    if (t.status === 'fulfilled') setTokenStatus(t.value);
    setTokenError(t.status === 'rejected' ? errorText(t.reason) : null);
    setEngine(s.status === 'fulfilled' || t.status === 'fulfilled' ? 'online' : 'offline');
    setIsRefreshingStatus(false);
  }, []);

  const handleRefillTokens = useCallback(async () => {
    setIsRefillingTokens(true);
    try {
      const updated = await refillTokens();
      setTokenStatus(updated);
      notify('success', 'Tokens added', '50,000 more tokens for making clips.');
    } catch (err) {
      notify('error', 'Tokens not added', errorText(err));
    } finally {
      setIsRefillingTokens(false);
    }
  }, [notify]);

  const saveAiConfig = useCallback(
    (provider: string, key: string) => {
      setAiProvider(provider);
      setApiKey(key);
      try {
        localStorage.setItem('hookline_ai_provider', provider);
        if (key) localStorage.setItem('hookline_api_key', key);
        else localStorage.removeItem('hookline_api_key');
      } catch {
        // ignore storage errors
      }
      notify('success', 'AI helper saved', provider === 'local' ? 'Everything stays on this computer.' : undefined);
    },
    [notify]
  );

  useEffect(() => {
    const t = window.setTimeout(() => {
      try {
        const savedProvider = localStorage.getItem('hookline_ai_provider');
        const savedKey = localStorage.getItem('hookline_api_key');
        if (savedProvider) setAiProvider(savedProvider);
        if (savedKey) setApiKey(savedKey);
        const savedSettings = localStorage.getItem('hookline_clip_settings');
        if (savedSettings) {
          setClipSettings((prev) => ({ ...prev, ...JSON.parse(savedSettings) }));
        }
      } catch {
        // ignore invalid saved settings
      }
      setSettingsLoaded(true);
      void refreshStatus();
    }, 0);
    const timer = window.setInterval(() => void refreshStatus(), 20000);
    return () => {
      window.clearTimeout(t);
      window.clearInterval(timer);
    };
  }, [refreshStatus]);

  useEffect(() => {
    if (!settingsLoaded) return;
    try {
      localStorage.setItem(
        'hookline_clip_settings',
        JSON.stringify({
          maxQuality: clipSettings.maxQuality,
          cookiesFromBrowser: clipSettings.cookiesFromBrowser,
          cookiesFile: clipSettings.cookiesFile,
        })
      );
    } catch {
      // ignore
    }
  }, [settingsLoaded, clipSettings.maxQuality, clipSettings.cookiesFromBrowser, clipSettings.cookiesFile]);

  return (
    <AgentContext.Provider
      value={{
        sysStatus,
        tokenStatus,
        engine,
        tokenError,
        isRefreshingStatus,
        isRefillingTokens,
        refreshStatus,
        handleRefillTokens,
        isDarkMode,
        toggleTheme,
        toasts,
        notify,
        aiProvider,
        apiKey,
        saveAiConfig,
        clipSettings,
        setClipSettings,
      }}
    >
      {children}
    </AgentContext.Provider>
  );
}

export function useAgent() {
  const ctx = useContext(AgentContext);
  if (!ctx) throw new Error('useAgent must be used inside AgentProvider');
  return ctx;
}
