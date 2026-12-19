'use client';

import React, { useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { Check, LayoutTemplate, Play, Type } from 'lucide-react';
import type { ClipSettings, SubtitleStyle, TemplateCategory, TemplateType } from '@/types';
import {
  SUBTITLE_FONTS,
  SUBTITLE_REGISTRY,
  TEMPLATE_REGISTRY,
  fontLabel,
} from '@/lib/registries';
import { BACKEND_URL, TEMPLATE_CATEGORIES } from './constants';

interface TemplatesViewProps {
  settings: ClipSettings;
  templateCategory: TemplateCategory;
  setTemplateCategory: (c: TemplateCategory) => void;
  onApplyTemplate: (id: TemplateType, name: string) => void;
  onApplySubtitle: (id: SubtitleStyle, name: string) => void;
}

export default function TemplatesView({
  settings,
  templateCategory,
  setTemplateCategory,
  onApplyTemplate,
  onApplySubtitle,
}: TemplatesViewProps) {
  const [section, setSection] = useState<'layouts' | 'captions'>('layouts');
  const [previewSub, setPreviewSub] = useState<string | null>(null);

  const captionPreviewUrl = (style: string) => {
    const q = settings.customColors
      ? `?text_color=${encodeURIComponent(settings.textColor || '')}&highlight_color=${encodeURIComponent(settings.highlightColor || '')}`
      : '';
    return `${BACKEND_URL}/api/previews/captions/${style}${q}`;
  };

  return (
    <div className="space-y-6">
      {/* Header & Section Toggle */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-bold text-white">Looks &amp; Captions</h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Preview 9:16 vertical framing layouts and word-level animated caption styles.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex gap-1 p-1 bg-slate-950 rounded-lg border border-slate-800">
            <button
              type="button"
              onClick={() => setSection('layouts')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
                section === 'layouts' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-white'
              }`}
            >
              <LayoutTemplate className="w-3.5 h-3.5" />
              <span>Layouts ({TEMPLATE_REGISTRY.length})</span>
            </button>
            <button
              type="button"
              onClick={() => setSection('captions')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
                section === 'captions' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-white'
              }`}
            >
              <Type className="w-3.5 h-3.5" />
              <span>Captions ({SUBTITLE_REGISTRY.length})</span>
            </button>
          </div>

          {section === 'layouts' && (
            <div className="flex flex-wrap gap-1 p-1 bg-slate-950 rounded-lg border border-slate-800">
              {TEMPLATE_CATEGORIES.map((cat) => (
                <button
                  key={cat.id}
                  type="button"
                  onClick={() => setTemplateCategory(cat.id)}
                  className={`px-2.5 py-1.5 rounded-md text-[11px] font-semibold cursor-pointer ${
                    templateCategory === cat.id ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-white'
                  }`}
                >
                  {cat.label}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Layouts Grid */}
      {section === 'layouts' ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
          {TEMPLATE_REGISTRY.filter((t) => templateCategory === 'all' || t.category === templateCategory).map((t) => {
            const isSelected = settings.templates.includes(t.id);
            return (
              <div
                key={t.id}
                className={`lift bg-slate-900 border rounded-xl overflow-hidden flex flex-col justify-between ${
                  isSelected ? 'border-indigo-500 ring-1 ring-indigo-500/35' : 'border-slate-800 hover:border-slate-700'
                }`}
              >
                <div className="p-4 pb-0">
                  <div className="w-full h-44 rounded-lg overflow-hidden border border-slate-800 relative bg-slate-950">
                    {t.preview}
                  </div>
                </div>
                <div className="p-4 flex-1 flex flex-col gap-3">
                  <div className="flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-sm font-bold text-white">{t.name}</h3>
                      <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-800 text-slate-300 shrink-0">
                        {t.tag}
                      </span>
                    </div>
                    <p className="text-xs text-slate-400 mt-1.5 leading-relaxed">{t.desc}</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => onApplyTemplate(t.id, t.name)}
                    className={`w-full py-2 rounded-lg text-xs font-semibold cursor-pointer flex items-center justify-center gap-1.5 ${
                      isSelected
                        ? 'bg-indigo-600 text-white'
                        : 'bg-slate-800 hover:bg-indigo-600 text-white'
                    }`}
                  >
                    {isSelected ? (
                      <>
                        <Check className="w-3.5 h-3.5 text-cyan-300" />
                        <span>Active in Studio</span>
                      </>
                    ) : (
                      <span>Use in Clip Studio</span>
                    )}
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        /* Captions Grid */
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
          {SUBTITLE_REGISTRY.map((sub) => {
            const isSelected = settings.subtitleStyles.includes(sub.id);
            return (
              <div
                key={sub.id}
                onMouseEnter={() => setPreviewSub(sub.id)}
                onMouseLeave={() => setPreviewSub((cur) => (cur === sub.id ? null : cur))}
                className={`lift bg-slate-900 border rounded-xl p-4 flex flex-col justify-between gap-3 ${
                  isSelected ? 'border-emerald-500 ring-1 ring-emerald-500/35' : 'border-slate-800 hover:border-slate-700'
                }`}
              >
                <div className="space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-bold text-white truncate">{sub.name}</h3>
                    <span className="text-[10px] font-mono uppercase px-2 py-0.5 rounded bg-slate-800 text-slate-300 shrink-0">
                      {sub.badge}
                    </span>
                  </div>

                  <div className="relative h-28 rounded-lg bg-slate-950 border border-slate-800 flex items-center justify-center overflow-hidden">
                    <div className="p-3 [&_*]:[font-family:inherit]" style={{ fontFamily: SUBTITLE_FONTS[sub.id] }}>
                      {sub.previewText}
                    </div>
                    <AnimatePresence>
                      {previewSub === sub.id && (
                        <motion.video
                          key={captionPreviewUrl(sub.id)}
                          src={captionPreviewUrl(sub.id)}
                          autoPlay
                          muted
                          loop
                          playsInline
                          initial={{ opacity: 0 }}
                          animate={{ opacity: 1 }}
                          exit={{ opacity: 0 }}
                          transition={{ duration: 0.18 }}
                          className="absolute inset-0 w-full h-full object-cover"
                          style={{ objectPosition: '50% 69%' }}
                        />
                      )}
                    </AnimatePresence>
                    {previewSub !== sub.id && (
                      <span className="absolute bottom-1.5 right-2 flex items-center gap-1 text-[10px] text-slate-500">
                        <Play className="w-2.5 h-2.5" /> Hover to preview
                      </span>
                    )}
                  </div>

                  <p className="text-xs text-slate-400 leading-relaxed">{sub.desc}</p>
                  <p className="text-[10px] font-mono text-slate-500">Font: {fontLabel(sub.id)}</p>
                </div>

                <button
                  type="button"
                  onClick={() => onApplySubtitle(sub.id, sub.name)}
                  className={`w-full py-2 rounded-lg text-xs font-semibold cursor-pointer flex items-center justify-center gap-1.5 ${
                    isSelected
                      ? 'bg-emerald-600 text-white'
                      : 'bg-slate-800 hover:bg-emerald-600 text-white'
                  }`}
                >
                  {isSelected ? (
                    <>
                      <Check className="w-3.5 h-3.5" />
                      <span>Active in Studio</span>
                    </>
                  ) : (
                    <span>Use in Clip Studio</span>
                  )}
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
