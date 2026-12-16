'use client';

import React from 'react';
import { Layout, Check, Sparkles, Monitor, Layers } from 'lucide-react';

export type TemplateType = 'auto' | 'auto_crop' | 'blurred_bg' | 'split_screen';

interface TemplatePickerProps {
  selectedTemplate: TemplateType;
  onChange: (template: TemplateType) => void;
  disabled?: boolean;
}

interface TemplateOption {
  id: TemplateType;
  name: string;
  badge: string;
  description: string;
  idealFor: string;
}

const TEMPLATES: TemplateOption[] = [
  {
    id: 'auto',
    name: 'Smart Auto',
    badge: 'AI Choice',
    description: 'Intelligently uses subject tracking when faces are detected (>40%), falls back to blurred background.',
    idealFor: 'Interviews, Gameplay, Podcasts & B-roll',
  },
  {
    id: 'auto_crop',
    name: 'Full Screen Auto-Crop',
    badge: 'Dynamic Focus',
    description: 'Crops 16:9 to fill vertical 9:16 screen, auto-centering speakers and facial action.',
    idealFor: 'Solo Podcasters, Interviews & Talks',
  },
  {
    id: 'blurred_bg',
    name: 'Blurred Background',
    badge: 'Cinematic Widescreen',
    description: 'Centers the original 16:9 video crisp in the middle with an aesthetic Gaussian-blurred replica filling the vertical canvas.',
    idealFor: 'Tech Demos, Landscapes & Keynotes',
  },
  {
    id: 'split_screen',
    name: 'Stacked Split Screen',
    badge: 'Dual Angle',
    description: 'Stacks facecam/host on top and widescreen gameplay or desktop screen below in a dual 9:16 layout.',
    idealFor: 'Gaming, Reaction Videos & Tutorials',
  },
];

export default function TemplatePicker({
  selectedTemplate,
  onChange,
  disabled = false,
}: TemplatePickerProps) {
  return (
    <div className="w-full bg-zinc-900/70 border border-zinc-800/80 rounded-xl p-6 backdrop-blur-sm shadow-xl space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold text-zinc-100 flex items-center gap-2">
            <Layout className="w-5 h-5 text-violet-400" />
            3. Vertical Video Template (9:16)
          </h2>
          <p className="text-xs text-zinc-400 mt-0.5">
            Select how the 16:9 widescreen footage is adapted into mobile vertical format.
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {TEMPLATES.map((tmpl) => {
          const isSelected = selectedTemplate === tmpl.id;
          return (
            <div
              key={tmpl.id}
              onClick={() => !disabled && onChange(tmpl.id)}
              className={`group relative rounded-xl border p-4 cursor-pointer transition-all flex flex-col justify-between ${
                isSelected
                  ? 'bg-violet-950/30 border-violet-500 ring-2 ring-violet-500/30 shadow-lg'
                  : 'bg-zinc-950/40 border-zinc-800/80 hover:border-zinc-700 hover:bg-zinc-950/60'
              } ${disabled ? 'opacity-50 cursor-not-allowed' : ''}`}
            >
              {/* Selected Checkmark Badge */}
              <div className="flex items-center justify-between mb-3">
                <span
                  className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full border ${
                    isSelected
                      ? 'bg-violet-500/20 text-violet-300 border-violet-500/40'
                      : 'bg-zinc-800/60 text-zinc-400 border-zinc-700/60'
                  }`}
                >
                  {tmpl.badge}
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

              {/* Visual Interactive Mockup Diagram */}
              <div className="w-full flex justify-center py-4">
                <div className="w-24 h-40 bg-zinc-900 rounded-lg border-2 border-zinc-700/80 overflow-hidden relative flex flex-col items-center justify-center shadow-inner">
                  {tmpl.id === 'auto_crop' && (
                    <div className="w-full h-full bg-neutral-900 flex items-center justify-center relative">
                      <div className="w-10 h-10 rounded-full bg-violet-400/30 border border-violet-400/50 flex items-center justify-center animate-pulse">
                        <div className="w-4 h-4 rounded-full bg-violet-400" />
                      </div>
                      <div className="absolute bottom-2 inset-x-2 h-1 bg-white/40 rounded-full" />
                      <div className="absolute top-2 left-2 text-[8px] font-mono text-zinc-400">9:16</div>
                    </div>
                  )}

                  {tmpl.id === 'blurred_bg' && (
                    <div className="w-full h-full flex flex-col items-center justify-center relative">
                      {/* Blurred fake background */}
                      <div className="absolute inset-0 bg-neutral-900 filter blur-xs" />
                      {/* Crisp centered 16:9 banner */}
                      <div className="z-10 w-full h-14 bg-zinc-950/90 border-y border-violet-500/40 flex items-center justify-center px-1 shadow-md">
                        <Monitor className="w-4 h-4 text-violet-300" />
                        <span className="text-[7px] text-zinc-300 ml-1 font-mono">16:9</span>
                      </div>
                      <div className="absolute bottom-2 inset-x-2 h-1 bg-white/40 rounded-full z-10" />
                    </div>
                  )}

                  {tmpl.id === 'split_screen' && (
                    <div className="w-full h-full flex flex-col">
                      {/* Top Facecam screen */}
                      <div className="w-full h-1/2 bg-neutral-900 border-b border-violet-500/60 flex items-center justify-center relative">
                        <div className="w-6 h-6 rounded-full bg-violet-400/40 border border-violet-300/60 flex items-center justify-center">
                          <div className="w-2.5 h-2.5 rounded-full bg-violet-300" />
                        </div>
                        <span className="absolute top-1 left-1 text-[7px] text-zinc-400 font-mono">CAM</span>
                      </div>
                      {/* Bottom Gameplay / Screen */}
                      <div className="w-full h-1/2 bg-zinc-950 flex items-center justify-center relative">
                        <Layers className="w-4 h-4 text-emerald-400" />
                        <span className="absolute bottom-1 left-1 text-[7px] text-zinc-400 font-mono">GAME</span>
                        <div className="absolute bottom-1.5 inset-x-2 h-0.5 bg-white/40 rounded-full" />
                      </div>
                    </div>
                  )}
                </div>
              </div>

              {/* Title & Descriptions */}
              <div className="space-y-1.5 mt-2">
                <h3 className="text-sm font-semibold text-zinc-100 group-hover:text-violet-300 transition">
                  {tmpl.name}
                </h3>
                <p className="text-xs text-zinc-400 leading-relaxed line-clamp-2">
                  {tmpl.description}
                </p>
                <div className="pt-2 text-[11px] text-violet-400/90 font-medium flex items-center gap-1">
                  <Sparkles className="w-3 h-3 shrink-0" />
                  <span className="truncate">{tmpl.idealFor}</span>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
