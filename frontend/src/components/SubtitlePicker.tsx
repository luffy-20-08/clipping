'use client';

import React from 'react';
import { Type, Check, Flame, Sparkles, Zap } from 'lucide-react';

import { SubtitleStyle } from '@/types';

export type { SubtitleStyle };

interface SubtitlePickerProps {
  selectedStyle: SubtitleStyle;
  onChange: (style: SubtitleStyle) => void;
  disabled?: boolean;
}

interface StyleOption {
  id: SubtitleStyle;
  name: string;
  badge: string;
  description: string;
  preview: React.ReactNode;
}

export default function SubtitlePicker({
  selectedStyle,
  onChange,
  disabled = false,
}: SubtitlePickerProps) {
  const STYLES: StyleOption[] = [
    {
      id: 'hormozi',
      name: 'Hormozi Classic',
      badge: 'High Retention',
      description: 'Bold heavy uppercase typography with word-by-word electric yellow dynamic highlighting and deep black outline.',
      preview: (
        <div className="flex flex-col items-center justify-center p-4 bg-zinc-950/90 rounded-lg border border-zinc-800 shadow-inner h-24">
          <div className="text-center font-black tracking-wider text-sm sm:text-base text-white uppercase drop-shadow-[0_2px_4px_rgba(0,0,0,0.9)]">
            THIS IS <span className="text-yellow-400 bg-yellow-400/20 px-1 py-0.5 rounded border border-yellow-400/40">INSANE</span> VALUE
          </div>
          <span className="text-[10px] text-zinc-500 mt-2 font-mono">Word-by-word active pop</span>
        </div>
      ),
    },
    {
      id: 'beast_mode',
      name: 'Beast Mode',
      badge: 'Heavy Stroke',
      description: 'Ultra-bold Impact font with heavy Outline=3 stroke, uppercase styling, and energetic word pop scale.',
      preview: (
        <div className="flex flex-col items-center justify-center p-4 bg-zinc-950/90 rounded-lg border border-zinc-800 shadow-inner h-24">
          <div className="text-center font-black tracking-widest text-sm sm:text-base text-white uppercase drop-shadow-[0_3px_0_rgba(0,0,0,1)]">
            UNLEASH <span className="text-yellow-300 scale-110 inline-block font-extrabold">BEAST</span> MODE
          </div>
          <span className="text-[10px] text-zinc-500 mt-2 font-mono">Heavy stroke + pop</span>
        </div>
      ),
    },
    {
      id: 'educational_pill',
      name: 'Educational Pill',
      badge: 'Opaque Box',
      description: 'Clean modern sans-serif typography enclosed in an elegant semi-transparent black pill with pastel active words.',
      preview: (
        <div className="flex flex-col items-center justify-center p-4 bg-zinc-950/90 rounded-lg border border-zinc-800 shadow-inner h-24">
          <div className="px-3 py-1.5 rounded-full bg-zinc-900/95 border border-zinc-700/60 text-xs sm:text-sm font-medium text-white shadow-md">
            Learn with <span className="text-emerald-400 font-bold">clarity &amp; focus</span>
          </div>
          <span className="text-[10px] text-zinc-500 mt-2 font-mono">Semi-transparent pill</span>
        </div>
      ),
    },
    {
      id: 'dimmed_karaoke',
      name: 'Dimmed Karaoke',
      badge: 'Translucent Grey',
      description: 'Translucent grey unspoken text with fully opaque white and vivid color highlights for ultra-smooth focus.',
      preview: (
        <div className="flex flex-col items-center justify-center p-4 bg-zinc-950/90 rounded-lg border border-zinc-800 shadow-inner h-24">
          <div className="text-center font-bold text-xs sm:text-sm uppercase tracking-wide">
            <span className="text-zinc-500">NEXT UP IS </span>
            <span className="text-white font-extrabold underline decoration-emerald-400">THE REACTION</span>
          </div>
          <span className="text-[10px] text-zinc-500 mt-2 font-mono">Greyed-out unspoken text</span>
        </div>
      ),
    },
  ];

  return (
    <div className="w-full bg-zinc-900/70 border border-zinc-800/80 rounded-xl p-6 backdrop-blur-sm shadow-xl space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold text-zinc-100 flex items-center gap-2">
            <Type className="w-5 h-5 text-violet-400" />
            4. AI Subtitle & Caption Styler
          </h2>
          <p className="text-xs text-zinc-400 mt-0.5">
            Burn-in animated, pixel-perfect subtitles generated locally via Whisper transcription.
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {STYLES.map((style) => {
          const isSelected = selectedStyle === style.id;
          return (
            <div
              key={style.id}
              onClick={() => !disabled && onChange(style.id)}
              className={`group relative rounded-xl border p-4 cursor-pointer transition-all flex flex-col justify-between ${
                isSelected
                  ? 'bg-violet-950/30 border-violet-500 ring-2 ring-violet-500/30 shadow-lg'
                  : 'bg-zinc-950/40 border-zinc-800/80 hover:border-zinc-700 hover:bg-zinc-950/60'
              } ${disabled ? 'opacity-50 cursor-not-allowed' : ''}`}
            >
              {/* Header Badge & Checkmark */}
              <div className="flex items-center justify-between mb-3">
                <span
                  className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full border ${
                    isSelected
                      ? 'bg-violet-500/20 text-violet-300 border-violet-500/40'
                      : 'bg-zinc-800/60 text-zinc-400 border-zinc-700/60'
                  }`}
                >
                  {style.badge}
                </span>

                <div
                  className={`w-5 h-5 rounded-full flex items-center justify-center transition ${
                    isSelected
                      ? 'bg-violet-600 text-white'
                      : 'border border-zinc-700 text-transparent'
                  }`}
                >
                  <Check className="w-3 h-3 stroke-[3]" />
                </div>
              </div>

              {/* Typography Preview */}
              <div className="my-2">{style.preview}</div>

              {/* Description */}
              <div className="space-y-1.5 mt-2">
                <h3 className="text-sm font-semibold text-zinc-100 group-hover:text-violet-300 transition">
                  {style.name}
                </h3>
                <p className="text-xs text-zinc-400 leading-relaxed line-clamp-2">
                  {style.description}
                </p>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
