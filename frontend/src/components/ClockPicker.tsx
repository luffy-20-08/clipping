'use client';

import React, { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';

interface ClockPickerProps {
  /** "HH:MM" (24 h) to start from */
  value: string;
  /** button text, e.g. "Add time" or "Change time" */
  confirmLabel: string;
  /** times already in use; picking one of them is blocked */
  taken?: string[];
  onConfirm: (hhmm: string) => void;
  onCancel: () => void;
}

const FACE = 224; // px
const R_NUM = 86; // radius of the number ring

function pos(i: number) {
  // i = 0..11, 0 at 12 o'clock, clockwise
  const a = (i / 12) * 2 * Math.PI - Math.PI / 2;
  return { left: FACE / 2 + R_NUM * Math.cos(a), top: FACE / 2 + R_NUM * Math.sin(a) };
}

const pad = (n: number) => String(n).padStart(2, '0');

/**
 * Clock face time picker: pick the hour, then the minutes (5-minute steps), then AM / PM.
 * Gives back a 24-hour "HH:MM".
 */
export default function ClockPicker({ value, confirmLabel, taken = [], onConfirm, onCancel }: ClockPickerProps) {
  const [h0, m0] = value.split(':').map((x) => parseInt(x, 10) || 0);
  const [hour12, setHour12] = useState(h0 % 12 === 0 ? 12 : h0 % 12);
  const [minute, setMinute] = useState(Math.round(m0 / 5) * 5 % 60);
  const [pm, setPm] = useState(h0 >= 12);
  const [mode, setMode] = useState<'hour' | 'minute'>('hour');
  const boxRef = useRef<HTMLDivElement | null>(null);

  const hour24 = (hour12 % 12) + (pm ? 12 : 0);
  const result = `${pad(hour24)}:${pad(minute)}`;
  const isTaken = taken.includes(result);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onCancel();
    const onDown = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) onCancel();
    };
    window.addEventListener('keydown', onKey);
    window.addEventListener('mousedown', onDown);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('mousedown', onDown);
    };
  }, [onCancel]);

  const handIndex = mode === 'hour' ? hour12 % 12 : minute / 5;
  const handAngle = handIndex * 30; // degrees from 12 o'clock

  const seg = (on: boolean) =>
    `px-2 rounded-xl transition-colors cursor-pointer ${on ? 'bg-[var(--sign)]/15 text-slate-300' : 'text-white hover:bg-slate-800'}`;

  return (
    <motion.div
      ref={boxRef}
      initial={{ opacity: 0, y: -4 }}
      animate={{ opacity: 1, y: 0 }}
      className="absolute z-30 left-0 top-full mt-2 w-72 p-4 space-y-4 bg-slate-900 border border-slate-700 rounded-xl shadow-2xl"
    >
      {/* Digital read-out: click hour / minutes to switch what the clock face sets */}
      <div className="flex items-center justify-between">
        <div className="flex items-center text-3xl font-mono font-bold">
          <button type="button" onClick={() => setMode('hour')} className={seg(mode === 'hour')}>
            {pad(hour12)}
          </button>
          <span className="text-slate-500">:</span>
          <button type="button" onClick={() => setMode('minute')} className={seg(mode === 'minute')}>
            {pad(minute)}
          </button>
        </div>
        <div className="flex flex-col gap-1 text-xs font-bold">
          {(['AM', 'PM'] as const).map((p) => {
            const on = (p === 'PM') === pm;
            return (
              <button
                key={p}
                type="button"
                onClick={() => setPm(p === 'PM')}
                className={`px-2.5 py-1 rounded-xl cursor-pointer ${on ? 'bg-violet-600 text-white' : 'bg-slate-800 text-slate-400 hover:text-white'}`}
              >
                {p}
              </button>
            );
          })}
        </div>
      </div>

      {/* Clock face */}
      <div className="relative mx-auto rounded-full bg-slate-950/70 border border-slate-800" style={{ width: FACE, height: FACE }}>
        <motion.div
          className="absolute left-1/2 top-1/2 w-0.5 bg-[var(--sign)] origin-bottom rounded-xl"
          style={{ height: R_NUM, marginLeft: -1, marginTop: -R_NUM }}
          animate={{ rotate: handAngle }}
          transition={{ type: 'spring', stiffness: 380, damping: 30 }}
        />
        <div className="absolute left-1/2 top-1/2 w-2 h-2 -ml-1 -mt-1 rounded-full bg-[var(--sign)]" />
        {Array.from({ length: 12 }, (_, i) => {
          const label = mode === 'hour' ? (i === 0 ? 12 : i) : i * 5;
          const on = i === handIndex;
          const p = pos(i);
          return (
            <button
              key={i}
              type="button"
              onClick={() => {
                if (mode === 'hour') {
                  setHour12(label);
                  setMode('minute');
                } else {
                  setMinute(label);
                }
              }}
              className={`absolute w-9 h-9 -ml-[18px] -mt-[18px] rounded-full text-sm font-semibold transition-colors cursor-pointer ${
                on ? 'bg-violet-600 text-white' : 'text-slate-300 hover:bg-slate-800'
              }`}
              style={{ left: p.left, top: p.top }}
              aria-label={mode === 'hour' ? `${label} o'clock` : `${pad(label)} minutes`}
            >
              {mode === 'hour' ? label : pad(label)}
            </button>
          );
        })}
      </div>

      <p className="text-xs text-slate-400 text-center">
        {mode === 'hour' ? 'Pick the hour' : 'Pick the minutes'} · posts every day at{' '}
        <span className="font-mono text-slate-200">{result}</span>
        {isTaken && <span className="block text-amber-300">That time is already in the list.</span>}
      </p>

      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCancel} className="px-3 py-2 rounded-xl text-xs text-slate-300 hover:bg-slate-800 cursor-pointer">
          Cancel
        </button>
        <button
          type="button"
          disabled={isTaken}
          onClick={() => onConfirm(result)}
          className="px-4 py-2 rounded-xl bg-violet-600 text-white text-xs font-bold disabled:opacity-40 cursor-pointer"
        >
          {confirmLabel}
        </button>
      </div>
    </motion.div>
  );
}
