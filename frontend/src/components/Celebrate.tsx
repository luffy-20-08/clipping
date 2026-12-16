'use client';

import React, { useMemo } from 'react';
import { AnimatePresence, motion } from 'framer-motion';

/** Deterministic pseudo-random in [0, 1) so rendering stays pure. */
function rand(seed: number): number {
  const x = Math.sin(seed * 12.9898) * 43758.5453;
  return x - Math.floor(x);
}

const COLORS = ['var(--azure-500)', 'var(--coral-500)', 'var(--amber-400)', 'var(--azure-300)', 'var(--coral-300)'];

/**
 * A small confetti burst from the top of the screen. Each time `trigger` goes up (a clip
 * finished, a job completed) a fresh burst plays once. Hidden from screen readers.
 */
export default function Celebrate({ trigger }: { trigger: number }) {
  const pieces = useMemo(
    () =>
      Array.from({ length: 28 }, (_, i) => {
        const r = (k: number) => rand(trigger * 97 + i * 7 + k);
        return {
          id: i,
          x: (r(1) - 0.5) * 520,
          y: 160 + r(2) * 260,
          rotate: (r(3) - 0.5) * 720,
          delay: r(4) * 0.12,
          size: 6 + r(5) * 6,
          round: r(6) > 0.6,
          color: COLORS[Math.floor(r(7) * COLORS.length)],
        };
      }),
    [trigger]
  );

  return (
    <div aria-hidden className="pointer-events-none fixed inset-x-0 top-16 z-[90] flex justify-center">
      <AnimatePresence>
        {trigger > 0 && (
          <motion.div key={trigger} className="relative" initial={{ opacity: 1 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            {pieces.map((p) => (
              <motion.span
                key={p.id}
                className="absolute block"
                style={{
                  width: p.size,
                  height: p.round ? p.size : p.size * 0.45,
                  background: p.color,
                  borderRadius: p.round ? 9999 : 2,
                }}
                initial={{ x: 0, y: 0, opacity: 1, rotate: 0, scale: 0.6 }}
                animate={{ x: p.x, y: p.y, opacity: 0, rotate: p.rotate, scale: 1 }}
                transition={{ duration: 1.4, delay: p.delay, ease: [0.16, 0.84, 0.44, 1] }}
              />
            ))}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
