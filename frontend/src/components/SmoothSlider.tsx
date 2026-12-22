'use client';

import React from 'react';
import { motion, useReducedMotion } from 'framer-motion';

interface SmoothSliderProps {
  min: number;
  max: number;
  value: number;
  onChange: (value: number) => void;
  /** Values printed under the track as clickable preset stops. */
  marks?: number[];
  /** Optional formatter for mark labels (e.g. "30s" or "40%"). */
  formatMark?: (value: number) => string;
  label?: string;
  step?: number;
  disabled?: boolean;
  /** Compact height for narrow inspector panels. */
  compact?: boolean;
}

const SPRING = { type: 'spring' as const, stiffness: 420, damping: 34, mass: 0.55 };

/**
 * Studio-grade slider with a tactile capsule thumb, animated fill bar, keyboard focus ring,
 * and clickable mark stops. The native range input sits invisibly on top so keyboard, touch,
 * and screen readers work natively.
 */
export default function SmoothSlider({
  min,
  max,
  value,
  onChange,
  marks,
  formatMark,
  label,
  step = 1,
  disabled = false,
  compact = false,
}: SmoothSliderProps) {
  const reduceMotion = useReducedMotion();
  const span = Math.max(0.0001, max - min);
  const clamped = Math.min(max, Math.max(min, value));
  const pct = ((clamped - min) / span) * 100;
  const transition = reduceMotion ? { duration: 0 } : SPRING;

  return (
    <div className={`${compact ? 'space-y-1.5' : 'space-y-3'} ${disabled ? 'opacity-50 pointer-events-none' : ''}`}>
      <div className={`group relative flex items-center ${compact ? 'h-6' : 'h-8'}`}>
        {/* Track */}
        <div
          className={`absolute inset-x-0 rounded-xl bg-slate-950/90 border border-slate-800 overflow-hidden transition-colors group-hover:border-slate-700 group-focus-within:ring-2 group-focus-within:ring-[var(--sign)]/35 ${
            compact ? 'h-2' : 'h-3'
          }`}
        >
          <motion.div
            className="h-full rounded-xl bg-blue-600"
            initial={false}
            animate={{ width: `${pct}%` }}
            transition={transition}
          />
        </div>

        {/* Subtle mark pips along the track */}
        {marks &&
          marks.map((m) => {
            const at = ((m - min) / span) * 100;
            const passed = clamped >= m;
            return (
              <span
                key={`pip-${m}`}
                aria-hidden="true"
                className={`pointer-events-none absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-1 h-1 rounded-xl transition-colors ${
                  passed ? 'bg-white/60' : 'bg-slate-600'
                }`}
                style={{ left: `${at}%` }}
              />
            );
          })}

        {/* Capsule thumb with grip bar */}
        <motion.div
          className={`pointer-events-none absolute top-1/2 -translate-y-1/2 -translate-x-1/2 rounded-xl bg-slate-50 border-2 border-[var(--sign)] shadow-md flex items-center justify-center transition-shadow duration-150 group-hover:shadow-lg group-hover:ring-4 group-hover:ring-[var(--sign)]/20 group-active:scale-105 group-focus-within:ring-4 group-focus-within:ring-[var(--sign)]/30 ${
            compact ? 'w-5 h-4' : 'w-7 h-5'
          }`}
          initial={false}
          animate={{ left: `${pct}%` }}
          transition={transition}
        >
          <span className={`rounded-xl bg-slate-950 ${compact ? 'w-0.5 h-2' : 'w-0.5 h-2.5'}`} />
        </motion.div>

        <input
          type="range"
          min={min}
          max={max}
          step={step}
          value={clamped}
          disabled={disabled}
          aria-label={label}
          onChange={(e) => onChange(Number(e.target.value))}
          className="absolute inset-0 w-full h-full opacity-0 cursor-pointer disabled:cursor-not-allowed"
        />
      </div>

      {marks && marks.length > 0 && (
        <div className="relative h-6 text-xs font-mono">
          {marks.map((m) => {
            const at = ((m - min) / span) * 100;
            const shift = at <= 0 ? '' : at >= 100 ? '-translate-x-full' : '-translate-x-1/2';
            const isActive = Math.abs(clamped - m) < step / 2;
            return (
              <button
                key={m}
                type="button"
                disabled={disabled}
                onClick={() => onChange(m)}
                className={`absolute ${shift} px-1.5 py-0.5 rounded-xl transition-colors cursor-pointer ${
                  isActive
                    ? 'text-slate-50 font-bold border border-[var(--sign)]'
                    : 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/70'
                }`}
                style={{ left: `${at}%` }}
              >
                {formatMark ? formatMark(m) : m}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
