'use client';

import React, { useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  ChevronRight,
  Clapperboard,
  Coins,
  Film,
  Image as ImageIcon,
  LayoutTemplate,
  Megaphone,
  Menu,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  PlusCircle,
  RefreshCw,
  Send,
  Settings2,
  ShieldCheck,
  Sparkles,
  Sun,
  TrendingUp,
  X,
  Zap,
} from 'lucide-react';
import type { SystemStatus, TokenStatus } from '@/types';
import type { NavTab, ToastNotice } from './constants';

interface NavGroup {
  label: string;
  items: {
    id: NavTab;
    label: string;
    icon: React.ElementType;
    count?: number;
    liveCount?: number;
  }[];
}

interface StudioShellProps {
  activeNav: NavTab;
  onSelectNav: (tab: NavTab) => void;
  liveRunningCount: number;
  videoRunningCount: number;
  libraryCount: number;
  aiProvider: string;
  onOpenAiModal: () => void;
  sysStatus: SystemStatus | null;
  tokenStatus: TokenStatus | null;
  isInitialLoading: boolean;
  isRefreshingStatus: boolean;
  isRefillingTokens: boolean;
  onRefreshStatus: () => void;
  onRefillTokens: () => void;
  isDarkMode: boolean;
  onToggleTheme: () => void;
  toasts: ToastNotice[];
  children: React.ReactNode;
}

const VIEW_META: Record<NavTab, { group: string; title: string }> = {
  create: { group: 'Create', title: 'Clip Studio' },
  queue: { group: 'Create', title: 'Live & Queue' },
  library: { group: 'Studio', title: 'Clip Library' },
  templates: { group: 'Studio', title: 'Looks & Captions' },
  thumbnails: { group: 'Studio', title: 'Thumbnails' },
  posting: { group: 'Publish', title: 'Auto Post' },
  campaigns: { group: 'Publish', title: 'Campaigns' },
  insights: { group: 'Publish', title: 'Analytics' },
  settings: { group: 'System', title: 'Settings' },
};

const PROVIDER_LABELS: Record<string, string> = {
  gemini: 'Google Gemini',
  openai: 'OpenAI GPT-4o',
  anthropic: 'Claude 3.5 Haiku',
  groq: 'Groq Llama 3.3',
  local: 'Local Heuristics',
};

export default function StudioShell({
  activeNav,
  onSelectNav,
  liveRunningCount,
  videoRunningCount,
  libraryCount,
  aiProvider,
  onOpenAiModal,
  sysStatus,
  tokenStatus,
  isInitialLoading,
  isRefreshingStatus,
  isRefillingTokens,
  onRefreshStatus,
  onRefillTokens,
  isDarkMode,
  onToggleTheme,
  toasts,
  children,
}: StudioShellProps) {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  const isBackendReady = Boolean(
    sysStatus && sysStatus.device !== 'Backend Offline' && sysStatus.device !== 'Offline'
  );
  const gpu = Boolean(sysStatus?.hardwareAccel && sysStatus.hardwareAccel !== 'CPU');
  const systemOk = Boolean(isBackendReady && sysStatus?.ffmpegAvailable);
  const remainingTokens = tokenStatus?.tokens_remaining ?? 50000;
  const activeMeta = VIEW_META[activeNav];

  const groups: NavGroup[] = [
    {
      label: 'Create',
      items: [
        { id: 'create', label: 'Clip Studio', icon: Zap },
        {
          id: 'queue',
          label: 'Live & Queue',
          icon: Activity,
          liveCount: liveRunningCount,
          count: videoRunningCount,
        },
      ],
    },
    {
      label: 'Studio',
      items: [
        { id: 'library', label: 'Clip Library', icon: Film, count: libraryCount },
        { id: 'templates', label: 'Looks & Captions', icon: LayoutTemplate },
        { id: 'thumbnails', label: 'Thumbnails', icon: ImageIcon },
      ],
    },
    {
      label: 'Publish',
      items: [
        { id: 'posting', label: 'Auto Post', icon: Send },
        { id: 'campaigns', label: 'Campaigns', icon: Megaphone },
        { id: 'insights', label: 'Analytics', icon: TrendingUp },
      ],
    },
  ];

  const selectTab = (tab: NavTab) => {
    onSelectNav(tab);
    setMobileOpen(false);
  };

  return (
    <div className="min-h-screen flex bg-slate-950 text-slate-100 font-sans selection:bg-indigo-500/30 selection:text-white relative">
      {/* Toast Notification Stack */}
      <div className="fixed top-4 right-4 z-[80] flex flex-col gap-2 max-w-sm pointer-events-none">
        <AnimatePresence>
          {toasts.map((t) => (
            <motion.div
              key={t.id}
              initial={{ opacity: 0, x: 20, scale: 0.96 }}
              animate={{ opacity: 1, x: 0, scale: 1 }}
              exit={{ opacity: 0, x: 16, scale: 0.94 }}
              transition={{ duration: 0.18 }}
              className="pointer-events-auto bg-slate-900/95 border border-slate-800 rounded-xl px-4 py-3 shadow-2xl backdrop-blur-xl flex items-start gap-3"
            >
              <div className="mt-0.5 shrink-0">
                {t.type === 'success' && <CheckCircle2 className="w-4 h-4 text-emerald-400" />}
                {t.type === 'error' && <AlertCircle className="w-4 h-4 text-rose-400" />}
                {t.type === 'info' && <Sparkles className="w-4 h-4 text-cyan-400" />}
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-xs font-semibold text-white">{t.title}</p>
                {t.message && <p className="text-[11px] text-slate-400 mt-0.5 leading-snug">{t.message}</p>}
              </div>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>

      {/* Mobile Drawer Backdrop */}
      <AnimatePresence>
        {mobileOpen && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={() => setMobileOpen(false)}
            className="fixed inset-0 bg-black/70 backdrop-blur-xs z-40 md:hidden"
          />
        )}
      </AnimatePresence>

      {/* Slim Left Studio Rail */}
      <aside
        className={`fixed md:sticky top-0 h-screen z-50 flex flex-col justify-between shrink-0 bg-slate-900 border-r border-slate-800 transition-all duration-200 ${
          collapsed ? 'w-[72px]' : 'w-60'
        } ${mobileOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'}`}
      >
        {/* Brand Header + Collapse Control */}
        <div className="flex flex-col min-h-0 flex-1">
          <div
            className={`h-14 flex items-center border-b border-slate-800 shrink-0 ${
              collapsed ? 'justify-center px-2' : 'justify-between px-4'
            }`}
          >
            <button
              type="button"
              onClick={() => selectTab('create')}
              className="flex items-center gap-2.5 min-w-0 cursor-pointer text-left"
              title="AutoShorts AI Studio"
            >
              <div className="w-8 h-8 rounded-lg bg-indigo-600 text-white flex items-center justify-center shrink-0 shadow-sm">
                <Clapperboard className="w-4 h-4" />
              </div>
              {!collapsed && (
                <div className="min-w-0">
                  <span className="text-sm font-bold text-white tracking-tight block truncate">
                    AutoShorts
                  </span>
                  <span className="text-[10px] font-mono text-cyan-400 uppercase tracking-wider block leading-none mt-0.5">
                    Local Studio
                  </span>
                </div>
              )}
            </button>

            <button
              type="button"
              onClick={() => setCollapsed((c) => !c)}
              className="hidden md:flex p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer shrink-0"
              title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            >
              {collapsed ? <PanelLeftOpen className="w-4 h-4" /> : <PanelLeftClose className="w-4 h-4" />}
            </button>

            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 md:hidden cursor-pointer"
              aria-label="Close navigation"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {/* Grouped Studio Links */}
          <nav className="flex-1 overflow-y-auto px-2.5 py-4 space-y-5">
            {groups.map((group) => (
              <div key={group.label} className="space-y-1">
                {!collapsed ? (
                  <p className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-widest text-slate-500">
                    {group.label}
                  </p>
                ) : (
                  <div className="h-px bg-slate-800 mx-2 my-1.5" />
                )}

                {group.items.map((item) => {
                  const Icon = item.icon;
                  const isActive = activeNav === item.id;
                  const hasLive = Boolean(item.liveCount && item.liveCount > 0);
                  const totalCount = (item.liveCount ?? 0) + (item.count ?? 0);

                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => selectTab(item.id)}
                      title={collapsed ? item.label : undefined}
                      className={`relative w-full flex items-center rounded-lg text-xs font-medium transition-colors cursor-pointer ${
                        collapsed ? 'justify-center p-2.5' : 'justify-between px-2.5 py-2'
                      } ${
                        isActive
                          ? 'text-white'
                          : 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/50'
                      }`}
                    >
                      {isActive && (
                        <motion.span
                          layoutId="studio-rail-active"
                          className="absolute inset-0 rounded-lg bg-indigo-600/15 border border-indigo-500/40"
                          transition={{ type: 'spring', stiffness: 520, damping: 38 }}
                        />
                      )}

                      <span className="relative z-10 flex items-center gap-2.5 min-w-0">
                        <Icon
                          className={`w-4 h-4 shrink-0 ${
                            isActive ? 'text-indigo-400' : 'text-slate-400'
                          }`}
                        />
                        {!collapsed && <span className="truncate">{item.label}</span>}
                      </span>

                      {!collapsed && totalCount > 0 && (
                        <span
                          className={`relative z-10 flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded-md font-semibold ${
                            hasLive
                              ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/35'
                              : 'bg-slate-800 text-slate-300 border border-slate-700'
                          }`}
                        >
                          {hasLive && <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />}
                          {totalCount}
                        </span>
                      )}

                      {collapsed && totalCount > 0 && (
                        <span
                          className={`absolute top-1.5 right-1.5 w-2 h-2 rounded-full ${
                            hasLive ? 'bg-emerald-400 animate-pulse' : 'bg-indigo-400'
                          }`}
                        />
                      )}
                    </button>
                  );
                })}
              </div>
            ))}
          </nav>
        </div>

        {/* Rail Footer: AI Engine + Settings + Local Privacy */}
        <div className="p-2.5 border-t border-slate-800 space-y-1.5 shrink-0">
          {!collapsed && (
            <button
              type="button"
              onClick={onOpenAiModal}
              className="w-full p-2.5 rounded-lg bg-slate-950/70 hover:bg-slate-800/70 border border-slate-800 text-left transition cursor-pointer group"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1">
                  <Sparkles className="w-3 h-3 text-indigo-400" />
                  Moment Finder
                </span>
                <ChevronRight className="w-3 h-3 text-slate-500 group-hover:text-indigo-400 transition-colors" />
              </div>
              <div className="flex items-center justify-between gap-2 mt-1">
                <span className="text-xs font-semibold text-white truncate">
                  {PROVIDER_LABELS[aiProvider] || 'Local Heuristics'}
                </span>
                <span
                  className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                    aiProvider === 'local' ? 'bg-emerald-400' : 'bg-indigo-400 animate-pulse'
                  }`}
                />
              </div>
            </button>
          )}

          <button
            type="button"
            onClick={() => selectTab('settings')}
            title={collapsed ? 'Settings' : undefined}
            className={`relative w-full flex items-center rounded-lg text-xs font-medium transition-colors cursor-pointer ${
              collapsed ? 'justify-center p-2.5' : 'gap-2.5 px-2.5 py-2'
            } ${
              activeNav === 'settings'
                ? 'bg-indigo-600/15 border border-indigo-500/40 text-white'
                : 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/50'
            }`}
          >
            <Settings2 className={`w-4 h-4 shrink-0 ${activeNav === 'settings' ? 'text-indigo-400' : 'text-slate-400'}`} />
            {!collapsed && <span>Settings</span>}
          </button>

          {!collapsed && (
            <div className="px-2.5 py-1.5 flex items-center gap-2 text-[11px] text-slate-500">
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
              <span className="truncate">100% private · on this PC</span>
            </div>
          )}
        </div>
      </aside>

      {/* Main Studio Area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Command Header */}
        <header className="sticky top-0 z-30 h-14 bg-slate-950/85 backdrop-blur-xl border-b border-slate-800 px-4 md:px-7 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="p-2 rounded-lg bg-slate-900 text-slate-300 hover:text-white border border-slate-800 md:hidden cursor-pointer"
              aria-label="Open menu"
            >
              <Menu className="w-4 h-4" />
            </button>

            <div className="flex items-center gap-2 text-xs min-w-0">
              <span className="text-slate-500 hidden sm:inline">{activeMeta.group}</span>
              <span className="text-slate-700 hidden sm:inline">/</span>
              <h1 className="font-semibold text-white truncate text-sm">{activeMeta.title}</h1>
            </div>
          </div>

          <div className="flex items-center gap-2 text-xs shrink-0">
            {activeNav !== 'create' && (
              <button
                type="button"
                onClick={() => selectTab('create')}
                className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold cursor-pointer"
              >
                <Zap className="w-3.5 h-3.5" />
                <span>New Clip</span>
              </button>
            )}

            {isInitialLoading ? (
              <div className="flex items-center gap-2">
                <div className="w-24 h-7 rounded-lg bg-slate-900 border border-slate-800 animate-pulse" />
                <div className="w-28 h-7 rounded-lg bg-slate-900 border border-slate-800 animate-pulse" />
              </div>
            ) : (
              <>
                <div
                  title={`Backend: ${isBackendReady ? 'running' : 'not reachable'} · ${
                    gpu ? 'NVIDIA GPU acceleration active' : 'CPU mode'
                  } · FFmpeg: ${sysStatus?.ffmpegAvailable ? 'found' : 'missing'}`}
                  className="hidden sm:flex items-center gap-2 px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-slate-300 text-[11px] font-medium"
                >
                  <span className="relative flex w-2 h-2">
                    {systemOk && <span className="absolute inset-0 rounded-full bg-emerald-400 animate-ping opacity-60" />}
                    <span
                      className={`relative w-2 h-2 rounded-full ${
                        systemOk ? 'bg-emerald-400' : isBackendReady ? 'bg-amber-400' : 'bg-rose-500'
                      }`}
                    />
                  </span>
                  <span>
                    {!isBackendReady
                      ? 'Backend offline'
                      : !sysStatus?.ffmpegAvailable
                      ? 'FFmpeg missing'
                      : gpu
                      ? 'Ready · GPU'
                      : 'Ready · CPU'}
                  </span>
                </div>

                <div className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-slate-200 text-[11px]">
                  <Coins className="w-3.5 h-3.5 text-amber-400" />
                  <span className="font-mono font-semibold text-white">{remainingTokens.toLocaleString()}</span>
                  <button
                    type="button"
                    onClick={onRefillTokens}
                    disabled={isRefillingTokens}
                    title="Refill 50,000 local tokens"
                    className="ml-1 pl-1.5 border-l border-slate-800 text-indigo-400 hover:text-indigo-300 font-semibold cursor-pointer flex items-center gap-0.5"
                  >
                    <PlusCircle className="w-3 h-3" />
                    <span>{isRefillingTokens ? '...' : '50k'}</span>
                  </button>
                </div>

                <button
                  type="button"
                  onClick={onToggleTheme}
                  title={isDarkMode ? 'Switch to light mode' : 'Switch to dark mode'}
                  aria-label={isDarkMode ? 'Switch to light mode' : 'Switch to dark mode'}
                  className="p-2 rounded-lg bg-slate-900 hover:bg-slate-800 border border-slate-800 text-slate-300 hover:text-white cursor-pointer"
                >
                  {isDarkMode ? <Sun className="w-3.5 h-3.5 text-amber-400" /> : <Moon className="w-3.5 h-3.5 text-indigo-500" />}
                </button>

                <button
                  type="button"
                  onClick={onRefreshStatus}
                  disabled={isRefreshingStatus}
                  title="Refresh system status"
                  aria-label="Refresh system status"
                  className="p-2 rounded-lg bg-slate-900 hover:bg-slate-800 border border-slate-800 text-slate-300 hover:text-white cursor-pointer"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${isRefreshingStatus ? 'animate-spin' : ''}`} />
                </button>
              </>
            )}
          </div>
        </header>

        {/* Scrollable Studio Canvas */}
        <main className="flex-1 studio-canvas-bg overflow-y-auto px-4 py-6 md:px-8 md:py-7">
          <div className="max-w-7xl mx-auto">{children}</div>
        </main>
      </div>
    </div>
  );
}
