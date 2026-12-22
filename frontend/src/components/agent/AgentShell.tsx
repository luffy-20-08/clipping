'use client';

import React from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { AnimatePresence, motion } from 'framer-motion';
import { AlertCircle, BarChart3, CheckCircle2, Info, LayoutList, Moon, Scissors, Send, Settings, Sun } from 'lucide-react';
import { useAgent } from './AgentContext';
import Logo from './Logo';

const NAV = [
  { href: '/', label: 'Agent', icon: LayoutList },
  { href: '/studio', label: 'Clip', icon: Scissors },
  { href: '/publish', label: 'Publish', icon: Send },
  { href: '/analysis', label: 'Reels', icon: BarChart3 },
  { href: '/settings', label: 'Settings', icon: Settings },
];

function isActive(href: string, pathname: string) {
  return href === '/' ? pathname === '/' : pathname.startsWith(href);
}

export default function AgentShell({
  title,
  intro,
  actions,
  hideTitle = false,
  children,
}: {
  title: string;
  intro?: React.ReactNode;
  actions?: React.ReactNode;
  /** The page draws its own visible heading; the title stays for screen readers. */
  hideTitle?: boolean;
  children: React.ReactNode;
}) {
  const pathname = usePathname() || '/';
  const { sysStatus, engine, isDarkMode, toggleTheme, toasts } = useAgent();

  const engineText =
    engine === 'checking'
      ? 'Checking the backend'
      : engine === 'offline'
      ? 'Backend is off'
      : sysStatus && !sysStatus.ffmpegAvailable
      ? 'FFmpeg is missing'
      : 'Backend is on';
  const engineOk = engine === 'online' && Boolean(sysStatus?.ffmpegAvailable);

  return (
    <div className="min-h-screen bg-[var(--bg-canvas)] pb-20 text-slate-100 md:pb-0">
      <a
        href="#content"
        className="sr-only z-[100] rounded-lg bg-[var(--sign)] px-4 py-2 font-semibold text-[var(--sign-ink)] focus:not-sr-only focus:fixed focus:left-4 focus:top-3"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-40 border-b border-slate-800 bg-[var(--bg-surface)]">
        <div className="mx-auto flex h-16 w-full max-w-[1320px] items-center gap-6 px-4 sm:px-6">
          <Link href="/" className="sign-type flex shrink-0 items-center text-xl leading-none text-slate-50" aria-label="Hookline, agent overview">
            <Logo className="mr-2.5 h-8 w-8" />
            Hookline
          </Link>

          <nav aria-label="Main" className="hidden h-full items-stretch gap-1 md:flex">
            {NAV.map((n) => {
              const on = isActive(n.href, pathname);
              return (
                <Link
                  key={n.href}
                  href={n.href}
                  aria-current={on ? 'page' : undefined}
                  className={`flex items-center border-b-[3px] border-t-[3px] border-t-transparent px-3.5 text-[0.9375rem] font-semibold -outline-offset-2! ${
                    on ? 'border-b-[var(--sign)] text-slate-50' : 'border-b-transparent text-slate-400 hover:text-slate-50'
                  }`}
                >
                  {n.label}
                </Link>
              );
            })}
          </nav>

          <div className="ml-auto flex items-center gap-3">
            <Link
              href="/settings#engine"
              className="flex items-center gap-2 rounded-lg px-1 py-1 text-xs text-slate-300 hover:text-slate-50"
              title={engine === 'online' && sysStatus ? `Runs on ${sysStatus.hardwareAccel}` : undefined}
            >
              <span
                aria-hidden
                className={`h-2.5 w-2.5 rounded-full ${engineOk ? 'bg-emerald-500' : engine === 'checking' ? 'bg-slate-500' : 'bg-rose-500'}`}
              />
              <span role="status">{engineText}</span>
            </Link>
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={isDarkMode ? 'Switch to the light theme' : 'Switch to the dark theme'}
              className="btn btn-bare btn-sm w-9 px-0"
            >
              {isDarkMode ? <Sun aria-hidden className="h-4 w-4" /> : <Moon aria-hidden className="h-4 w-4" />}
            </button>
          </div>
        </div>
      </header>

      <main id="content" tabIndex={-1} className="mx-auto w-full max-w-[1320px] px-4 py-6 outline-none! sm:px-6 sm:py-8">
        {hideTitle ? (
          <h1 className="sr-only">{title}</h1>
        ) : (
          <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
            <div className="min-w-0 max-w-2xl">
              <h1 className="sign-type text-3xl text-slate-50 sm:text-4xl">{title}</h1>
              {intro && <p className="mt-2 text-[0.9375rem] text-slate-400">{intro}</p>}
            </div>
            {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
          </div>
        )}
        {children}
      </main>

      {/* Phones: the same five places, within thumb reach */}
      <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-40 grid grid-cols-5 border-t border-slate-800 bg-[var(--bg-surface)] pb-[env(safe-area-inset-bottom)] md:hidden">
        {NAV.map((n) => {
          const on = isActive(n.href, pathname);
          const Icon = n.icon;
          return (
            <Link
              key={n.href}
              href={n.href}
              aria-current={on ? 'page' : undefined}
              className={`flex min-h-16 flex-col items-center justify-center gap-1 border-t-[3px] text-xs font-semibold -outline-offset-2! ${
                on ? 'border-[var(--sign)] text-slate-50' : 'border-transparent text-slate-400'
              }`}
            >
              <Icon aria-hidden className="h-5 w-5" />
              {n.label}
            </Link>
          );
        })}
      </nav>

      <div aria-live="polite" className="pointer-events-none fixed inset-x-4 top-20 z-[90] flex flex-col items-center gap-2 md:left-auto md:right-6 md:items-end">
        <AnimatePresence>
          {toasts.map((t) => (
            <motion.div
              key={t.id}
              initial={{ opacity: 0, y: -12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.16 }}
              className="panel pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-lg border px-4 py-3 shadow-xl"
            >
              {t.type === 'success' && <CheckCircle2 aria-hidden className="mt-0.5 h-5 w-5 shrink-0 text-emerald-400" />}
              {t.type === 'error' && <AlertCircle aria-hidden className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />}
              {t.type === 'info' && <Info aria-hidden className="mt-0.5 h-5 w-5 shrink-0 text-sky-400" />}
              <div className="min-w-0 text-sm">
                <p className="font-semibold text-slate-50">{t.title}</p>
                {t.message && <p className="mt-0.5 break-words text-slate-300">{t.message}</p>}
              </div>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </div>
  );
}
