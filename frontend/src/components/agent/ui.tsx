'use client';

import React from 'react';
import Link from 'next/link';
import { AlertTriangle, Loader2, RefreshCw } from 'lucide-react';

/** A titled block. `tone="plain"` drops the frame for sections that sit directly on the page. */
export function Panel({
  title,
  hint,
  actions,
  children,
  id,
  className = '',
}: {
  title?: React.ReactNode;
  hint?: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
  id?: string;
  className?: string;
}) {
  const headingId = id ? `${id}-title` : undefined;
  return (
    <section id={id} aria-labelledby={title ? headingId : undefined} className={`panel border rounded-xl p-5 sm:p-6 ${className}`}>
      {(title || actions) && (
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 max-w-2xl">
            {title && (
              <h2 id={headingId} className="sign-type text-xl text-slate-50">
                {title}
              </h2>
            )}
            {hint && <p className="mt-1 text-sm text-slate-400">{hint}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export function ErrorNote({
  title,
  message,
  onRetry,
  action,
}: {
  title: string;
  message?: React.ReactNode;
  onRetry?: () => void;
  action?: { href: string; label: string };
}) {
  return (
    <div role="alert" className="flex flex-col gap-3 rounded-lg border border-rose-500/50 bg-rose-500/10 p-4 sm:flex-row sm:items-center">
      <AlertTriangle aria-hidden className="h-5 w-5 shrink-0 text-rose-400" />
      <div className="min-w-0 flex-1 text-sm">
        <p className="font-semibold text-slate-50">{title}</p>
        {message && <p className="mt-0.5 break-words text-slate-300">{message}</p>}
      </div>
      <div className="flex shrink-0 gap-2">
        {action && (
          <Link href={action.href} className="btn btn-sm btn-line">
            {action.label}
          </Link>
        )}
        {onRetry && (
          <button type="button" onClick={onRetry} className="btn btn-sm btn-line">
            <RefreshCw aria-hidden className="h-4 w-4" /> Try again
          </button>
        )}
      </div>
    </div>
  );
}

export function EmptyNote({ title, children, action }: { title: string; children?: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-slate-700 px-5 py-6">
      <p className="text-sm font-semibold text-slate-100">{title}</p>
      {children && <div className="mt-1 max-w-prose text-sm text-slate-400">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Skeleton({ className = 'h-24', label = 'Loading' }: { className?: string; label?: string }) {
  return (
    <div role="status" aria-label={label} className={`animate-pulse rounded-lg bg-slate-800/70 ${className}`}>
      <span className="sr-only">{label}</span>
    </div>
  );
}

export function Spinner() {
  return <Loader2 aria-hidden className="h-4 w-4 animate-spin" />;
}

/** On/off setting with a label and one line of help. */
export function Switch({
  label,
  hint,
  checked,
  onChange,
  disabled,
}: {
  label: string;
  hint?: string;
  checked: boolean;
  onChange: (next: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className="flex w-full cursor-pointer items-start justify-between gap-4 rounded-lg py-2.5 text-left disabled:opacity-50"
    >
      <span className="min-w-0">
        <span className="block text-sm font-semibold text-slate-100">{label}</span>
        {hint && <span className="block text-xs text-slate-400">{hint}</span>}
      </span>
      <span
        aria-hidden
        className={`mt-0.5 flex h-6 w-11 shrink-0 items-center rounded-full border p-0.5 ${
          checked ? 'border-transparent bg-[var(--sign)]' : 'border-slate-600 bg-slate-800'
        }`}
      >
        <span
          className={`h-4.5 w-4.5 rounded-full transition-transform ${
            checked ? 'translate-x-5 bg-[var(--sign-ink)]' : 'bg-slate-400'
          }`}
        />
      </span>
    </button>
  );
}

/** One choice out of a few, shown side by side. */
export function Choice<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { id: T; label: string }[];
  onChange: (id: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex max-w-full flex-wrap gap-1 rounded-lg border border-slate-700 bg-[var(--bg-recessed)] p-1">
      {options.map((o) => (
        <button
          key={o.id}
          type="button"
          aria-pressed={value === o.id}
          onClick={() => onChange(o.id)}
          className={`min-h-8 cursor-pointer rounded-md px-3 text-xs font-semibold ${
            value === o.id ? 'bg-[var(--sign)] text-[var(--sign-ink)]' : 'text-slate-300 hover:text-slate-50'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Tabs with arrow-key movement, as screen readers and keyboards expect. */
export function Tabs<T extends string>({
  label,
  value,
  tabs,
  onChange,
}: {
  label: string;
  value: T;
  tabs: { id: T; label: string; count?: number }[];
  onChange: (id: T) => void;
}) {
  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
    const at = tabs.findIndex((t) => t.id === value);
    const next = e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : step ? (at + step + tabs.length) % tabs.length : -1;
    if (next < 0) return;
    e.preventDefault();
    onChange(tabs[next].id);
    e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus();
  };
  return (
    <div role="tablist" aria-label={label} onKeyDown={onKeyDown} className="flex gap-1 overflow-x-auto overflow-y-hidden [scrollbar-width:none] border-b border-slate-700">
      {tabs.map((t) => {
        const on = t.id === value;
        return (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={on}
            tabIndex={on ? 0 : -1}
            onClick={() => onChange(t.id)}
            className={`-mb-px flex min-h-11 shrink-0 cursor-pointer items-center gap-2 border-b-[3px] px-3.5 text-sm font-semibold -outline-offset-2! ${
              on ? 'border-[var(--sign)] text-slate-50' : 'border-transparent text-slate-400 hover:text-slate-100'
            }`}
          >
            {t.label}
            {t.count ? (
              <span className="rounded-md bg-slate-800 px-1.5 text-xs tabular-nums text-slate-200">{t.count}</span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}

/** Traps Tab inside a dialog, closes on Esc, and gives focus back to what opened it. */
export function useDialog(open: boolean, onClose: () => void) {
  const ref = React.useRef<HTMLDivElement>(null);
  const closeRef = React.useRef(onClose);
  React.useEffect(() => {
    closeRef.current = onClose;
  }, [onClose]);
  React.useEffect(() => {
    if (!open) return;
    const before = document.activeElement as HTMLElement | null;
    const focusable = () =>
      Array.from(ref.current?.querySelectorAll<HTMLElement>('button:not(:disabled), a[href], input, select, textarea, video') ?? []);
    focusable()[0]?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeRef.current();
      if (e.key !== 'Tab') return;
      const all = focusable();
      if (!all.length) return;
      const first = all[0];
      const last = all[all.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
      before?.focus();
    };
  }, [open]);
  return ref;
}
