'use client';

import React from 'react';
import { Sliders, Clock, Hash, Type, ScanFace, Scissors, Check } from 'lucide-react';
import { ClipSettings as ClipSettingsType } from '@/types';
import SmoothSlider from './SmoothSlider';

interface ClipSettingsProps {
  settings: ClipSettingsType;
  onChange: (settings: ClipSettingsType) => void;
  disabled?: boolean;
}

const DURATION_OPTIONS: { label: string; value: number | 'auto'; desc: string }[] = [
  { label: '30s', value: 30, desc: 'TikTok / YouTube Shorts quick bite' },
  { label: '60s', value: 60, desc: 'Standard viral story length' },
  { label: '90s', value: 90, desc: 'In-depth monologue or scene' },
  { label: 'Auto', value: 'auto', desc: 'AI dynamically picks natural scene endings' },
];

export default function ClipSettings({
  settings,
  onChange,
  disabled = false,
}: ClipSettingsProps) {
  const handleCountChange = (count: number) => {
    const clamped = Math.max(1, Math.min(10, count));
    onChange({ ...settings, clipCount: clamped });
  };

  const handleDurationChange = (duration: number | 'auto') => {
    onChange({ ...settings, duration });
  };

  const handleFontSizeChange = (fontSize: number) => {
    onChange({ ...settings, fontSize });
  };

  const handleToggleFaceTracking = () => {
    onChange({
      ...settings,
      enableFaceTracking: !(settings.enableFaceTracking ?? true),
    });
  };

  const handleToggleRemoveSilence = () => {
    onChange({
      ...settings,
      removeSilence: !(settings.removeSilence ?? true),
    });
  };

  const isFaceTrackingActive = settings.enableFaceTracking ?? true;
  const isRemoveSilenceActive = settings.removeSilence ?? true;

  return (
    <div className="w-full bg-zinc-900/70 border border-zinc-800/80 rounded-xl p-6 backdrop-blur-sm shadow-xl space-y-6">
      <div>
        <h2 className="text-lg font-semibold text-zinc-100 flex items-center gap-2">
          <Sliders className="w-5 h-5 text-violet-400" />
          2. Clip Generation Parameters
        </h2>
        <p className="text-xs text-zinc-400 mt-0.5">
          Choose clip volume, duration targets, active speaker tracking, and dead-air trimming.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        {/* Clip Count Stepper & Slider */}
        <div className="bg-zinc-950/40 border border-zinc-800/80 rounded-xl p-5 space-y-4">
          <div className="flex items-center justify-between">
            <label className="text-xs font-semibold text-zinc-200 flex items-center gap-1.5 uppercase tracking-wider">
              <Hash className="w-3.5 h-3.5 text-violet-400" />
              Number of Viral Clips
            </label>
            <span className="text-sm font-bold text-violet-400 bg-violet-950/60 border border-violet-500/30 px-2.5 py-0.5 rounded-lg">
              {settings.clipCount} {settings.clipCount === 1 ? 'Clip' : 'Clips'}
            </span>
          </div>

          <div className="space-y-4">
            <SmoothSlider
              min={1}
              max={10}
              value={settings.clipCount}
              onChange={handleCountChange}
              marks={[1, 3, 5, 7, 10]}
              label="Number of Viral Clips"
              disabled={disabled}
            />

            <div className="flex items-center justify-center gap-2 pt-1">
              {[1, 3, 5, 10].map((num) => (
                <button
                  key={num}
                  type="button"
                  onClick={() => handleCountChange(num)}
                  disabled={disabled}
                  className={`px-3 py-1 rounded-xl text-xs font-medium transition cursor-pointer ${
                    settings.clipCount === num
                      ? 'bg-violet-600 text-white'
                      : 'bg-zinc-800/80 text-zinc-400 hover:text-zinc-200'
                  }`}
                >
                  {num} {num === 1 ? 'clip' : 'clips'}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Target Duration Options */}
        <div className="bg-zinc-950/40 border border-zinc-800/80 rounded-xl p-5 space-y-4">
          <div className="flex items-center justify-between">
            <label className="text-xs font-semibold text-zinc-200 flex items-center gap-1.5 uppercase tracking-wider">
              <Clock className="w-3.5 h-3.5 text-violet-400" />
              Target Duration
            </label>
            <span className="text-xs text-zinc-400">
              {settings.duration === 'auto' ? 'Auto-detected Scene' : `Up to ${settings.duration}s`}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2">
            {DURATION_OPTIONS.map((opt) => {
              const isSelected = settings.duration === opt.value;
              return (
                <button
                  key={String(opt.value)}
                  type="button"
                  onClick={() => handleDurationChange(opt.value)}
                  disabled={disabled}
                  className={`p-3 rounded-xl border text-left transition flex flex-col justify-between cursor-pointer ${
                    isSelected
                      ? 'bg-violet-600/15 border-violet-500 text-violet-200 shadow-sm'
                      : 'bg-zinc-900/60 border-zinc-800/80 text-zinc-300 hover:border-zinc-700'
                  }`}
                >
                  <div className="flex items-center justify-between w-full">
                    <span className="text-sm font-bold">{opt.label}</span>
                    <span
                      className={`w-2 h-2 rounded-full ${
                        isSelected ? 'bg-violet-400' : 'bg-transparent'
                      }`}
                    />
                  </div>
                  <span className="text-[10px] text-zinc-400 mt-1 line-clamp-1">{opt.desc}</span>
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Advanced AI Toggles: Face Tracking & Silence Removal */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2">
        {/* Toggle 1: Enable Face Tracking */}
        <div
          onClick={() => !disabled && handleToggleFaceTracking()}
          className={`p-4 rounded-xl border transition cursor-pointer flex items-start justify-between gap-3 ${
            isFaceTrackingActive
              ? 'bg-violet-950/30 border-violet-500/50 text-white'
              : 'bg-zinc-950/40 border-zinc-800 text-zinc-400 hover:border-zinc-700'
          } ${disabled ? 'opacity-50 cursor-not-allowed' : ''}`}
        >
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <ScanFace
                className={`w-4 h-4 ${isFaceTrackingActive ? 'text-violet-400' : 'text-zinc-500'}`}
              />
              <span className="text-xs font-bold">Active Speaker Face Tracking</span>
            </div>
            <p className="text-[11px] text-zinc-400 leading-relaxed">
              OpenCV & MediaPipe scans frames to dynamically pan 9:16 crops, keeping the primary face centered.
            </p>
          </div>

          <div
            className={`w-5 h-5 rounded-md border flex items-center justify-center shrink-0 transition ${
              isFaceTrackingActive
                ? 'bg-violet-600 border-violet-500 text-white'
                : 'border-zinc-700 bg-zinc-900'
            }`}
          >
            {isFaceTrackingActive && <Check className="w-3.5 h-3.5 stroke-[3]" />}
          </div>
        </div>

        {/* Toggle 2: Remove Dead Air & Filler Words */}
        <div
          onClick={() => !disabled && handleToggleRemoveSilence()}
          className={`p-4 rounded-xl border transition cursor-pointer flex items-start justify-between gap-3 ${
            isRemoveSilenceActive
              ? 'bg-emerald-950/30 border-emerald-500/50 text-white'
              : 'bg-zinc-950/40 border-zinc-800 text-zinc-400 hover:border-zinc-700'
          } ${disabled ? 'opacity-50 cursor-not-allowed' : ''}`}
        >
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Scissors
                className={`w-4 h-4 ${isRemoveSilenceActive ? 'text-emerald-400' : 'text-zinc-500'}`}
              />
              <span className="text-xs font-bold">Remove Dead Air & Filler Words</span>
            </div>
            <p className="text-[11px] text-zinc-400 leading-relaxed">
              pydub cuts silence gaps &gt;0.8s and trims isolated &ldquo;um&rdquo;, &ldquo;uh&rdquo;, &ldquo;ah&rdquo; words to maximize viral pacing.
            </p>
          </div>

          <div
            className={`w-5 h-5 rounded-md border flex items-center justify-center shrink-0 transition ${
              isRemoveSilenceActive
                ? 'bg-emerald-600 border-emerald-500 text-white'
                : 'border-zinc-700 bg-zinc-900'
            }`}
          >
            {isRemoveSilenceActive && <Check className="w-3.5 h-3.5 stroke-[3]" />}
          </div>
        </div>
      </div>

      {/* Subtitles & Styling Section */}
      <div className="pt-4 border-t border-zinc-800/80 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Type className="w-4 h-4 text-emerald-400" />
            <span className="text-xs font-bold text-zinc-100 uppercase tracking-wider">
              Subtitle Template &amp; Styling
            </span>
          </div>

          <div className="flex items-center gap-2">
            <label className="text-xs text-zinc-400 font-medium whitespace-nowrap">Template:</label>
            <select
              value={settings.subtitleStyle}
              onChange={(e) =>
                onChange({
                  ...settings,
                  subtitleStyle: e.target.value as ClipSettingsType['subtitleStyle'],
                })
              }
              disabled={disabled}
              className="text-xs bg-zinc-950 border border-zinc-700/80 rounded-lg px-3 py-1.5 text-zinc-200 font-medium focus:outline-none focus:ring-1 focus:ring-emerald-500 cursor-pointer disabled:opacity-50"
            >
              <option value="hormozi">Hormozi Classic</option>
              <option value="beast_mode">Beast Mode</option>
              <option value="educational_pill">Educational Pill</option>
              <option value="dimmed_karaoke">Dimmed Karaoke</option>
            </select>
          </div>
        </div>

        {/* Subtitle Colors */}
        <div className="p-4 rounded-xl bg-zinc-950/40 border border-zinc-800/80 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-6">
            <div className="flex items-center gap-2.5">
              <label className="text-xs font-medium text-zinc-300">Primary Text:</label>
              <div className="flex items-center gap-2">
                <div
                  className="w-7 h-7 rounded-full shadow-md border-2 border-zinc-600 hover:scale-105 transition-transform overflow-hidden relative cursor-pointer shrink-0"
                  style={{ backgroundColor: settings.textColor || '#FFFFFF' }}
                  title="Choose Primary Text Color"
                >
                  <input
                    type="color"
                    value={settings.textColor || '#FFFFFF'}
                    onChange={(e) =>
                      onChange({
                        ...settings,
                        textColor: e.target.value,
                      })
                    }
                    disabled={disabled}
                    className="opacity-0 absolute inset-0 w-full h-full cursor-pointer disabled:cursor-not-allowed"
                  />
                </div>
                <span className="text-xs font-mono text-zinc-400 uppercase font-semibold">
                  {settings.textColor || '#FFFFFF'}
                </span>
              </div>
            </div>

            <div className="flex items-center gap-2.5">
              <label className="text-xs font-medium text-zinc-300">Highlight:</label>
              <div className="flex items-center gap-2">
                <div
                  className="w-7 h-7 rounded-full shadow-md border-2 border-zinc-600 hover:scale-105 transition-transform overflow-hidden relative cursor-pointer shrink-0"
                  style={{ backgroundColor: settings.highlightColor || '#2E7D32' }}
                  title="Choose Active Highlight Color"
                >
                  <input
                    type="color"
                    value={settings.highlightColor || '#2E7D32'}
                    onChange={(e) =>
                      onChange({
                        ...settings,
                        highlightColor: e.target.value,
                      })
                    }
                    disabled={disabled}
                    className="opacity-0 absolute inset-0 w-full h-full cursor-pointer disabled:cursor-not-allowed"
                  />
                </div>
                <span className="text-xs font-mono text-zinc-400 uppercase font-semibold">
                  {settings.highlightColor || '#2E7D32'}
                </span>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            <span className="text-[10px] text-zinc-500 uppercase tracking-wider mr-1">Palette:</span>
            {[
              { label: 'Soft Green', hex: '#2E7D32' },
              { label: 'Caramel Gold', hex: '#C69C6D' },
              { label: 'Electric Yellow', hex: '#FFFF00' },
              { label: 'Cream Beige', hex: '#F5E9DA' },
              { label: 'Deep Espresso', hex: '#3E2723' },
            ].map((swatch) => (
              <button
                key={swatch.hex}
                type="button"
                onClick={() =>
                  onChange({
                    ...settings,
                    highlightColor: swatch.hex,
                  })
                }
                disabled={disabled}
                className="w-5 h-5 rounded-full border border-zinc-700/80 hover:scale-110 transition-transform shadow-sm"
                style={{ backgroundColor: swatch.hex }}
                title={`Set highlight to ${swatch.label} (${swatch.hex})`}
              />
            ))}
          </div>
        </div>
      </div>

      {/* Subtitle Font Size Slider */}
      <div className="pt-4 border-t border-zinc-800/60 flex flex-col sm:flex-row sm:items-center justify-between gap-4 text-xs">
        <div className="flex items-center gap-2 text-zinc-300">
          <Type className="w-4 h-4 text-violet-400" />
          <span className="font-medium">Subtitle Font Scale:</span>
          <span className="font-mono text-violet-400 bg-violet-950/40 px-2.5 py-0.5 rounded-xl border border-violet-500/20">
            {settings.fontSize}pt
          </span>
        </div>
        <div className="w-full sm:w-72">
          <SmoothSlider
            min={24}
            max={48}
            step={2}
            value={settings.fontSize}
            onChange={handleFontSizeChange}
            marks={[24, 36, 48]}
            formatMark={(m) => `${m}pt`}
            label="Subtitle Font Scale"
            disabled={disabled}
            compact
          />
        </div>
      </div>
    </div>
  );
}
