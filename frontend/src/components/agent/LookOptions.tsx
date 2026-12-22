'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Check, Pause, Play } from 'lucide-react';
import { logoPreviewUrl, uploadLogoFile } from '@/lib/api';
import { SUBTITLE_FONTS, SUBTITLE_REGISTRY, SUBTITLE_STYLE_COLORS, TEMPLATE_REGISTRY, fontLabel } from '@/lib/registries';
import type { ClipSettings, SubtitleStyle, TemplateCategory, TemplateType } from '@/types';
import SmoothSlider from '@/components/SmoothSlider';
import { useAgent } from './AgentContext';
import { AUTO_LENGTH, BACKEND_URL, LENGTH_MAX, LENGTH_MIN, MAX_CLIPS, MUSIC_STYLES, TEMPLATE_CATEGORIES } from './constants';
import { Choice, Spinner, Switch, Tabs } from './ui';
import { errorText } from '@/lib/errors';

type Section = 'length' | 'layout' | 'captions' | 'sound' | 'extras';

const togglePick = <T extends string>(current: T[], id: T): T[] => {
  if (id === 'auto') return ['auto' as T];
  const picks = current.filter((x) => x !== 'auto');
  const next = picks.includes(id) ? picks.filter((x) => x !== id) : [...picks, id];
  return next.length ? next : ['auto' as T];
};

const colorsFor = (style: SubtitleStyle) => SUBTITLE_STYLE_COLORS[style] ?? SUBTITLE_STYLE_COLORS.hormozi;

function CaptionCard({ s, on, onPick }: { s: (typeof SUBTITLE_REGISTRY)[number]; on: boolean; onPick: () => void }) {
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  return (
    <div className={`relative rounded-lg border ${on ? 'border-[var(--sign)] ring-2 ring-[var(--sign)]' : 'border-slate-700 hover:border-slate-500'}`}>
      <button type="button" aria-pressed={on} onClick={onPick} className="block w-full cursor-pointer rounded-lg p-2 text-left">
        <span className="relative flex h-24 items-center justify-center overflow-hidden rounded-md bg-black">
          <span className="p-2" style={{ fontFamily: SUBTITLE_FONTS[s.id] }}>{s.previewText}</span>
          {playing && (
            <video
              src={`${BACKEND_URL}/api/previews/captions/${s.id}`}
              autoPlay
              muted
              loop
              playsInline
              onError={() => {
                setPlaying(false);
                setFailed(true);
              }}
              className="absolute inset-0 h-full w-full object-cover object-[50%_72%]"
            />
          )}
        </span>
        <span className="mt-2 flex items-center justify-between gap-2 text-sm font-semibold text-slate-100">
          <span className="truncate">{s.name}</span>
          {on && <Check aria-hidden className="h-4 w-4 shrink-0" />}
        </span>
        <span className="block truncate text-xs text-slate-400">{fontLabel(s.id)}</span>
      </button>
      <button
        type="button"
        onClick={() => {
          setFailed(false);
          setPlaying((v) => !v);
        }}
        aria-label={`${playing ? 'Stop' : 'Play'} the ${s.name} preview`}
        className="absolute right-3.5 top-3.5 flex h-8 w-8 cursor-pointer items-center justify-center rounded-md bg-black/70 text-[#fff]"
      >
        {playing ? <Pause aria-hidden className="h-4 w-4" /> : <Play aria-hidden className="h-4 w-4" />}
      </button>
      {failed && <p role="status" className="px-2 pb-2 text-xs text-amber-400">Preview not available.</p>}
    </div>
  );
}

function TextField({ label, hint, value, onChange }: { label: string; hint?: string; value: string; onChange: (v: string) => void }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-semibold text-slate-300">{label}</span>
      <input type="text" value={value} onChange={(e) => onChange(e.target.value)} className="field" />
      {hint && <span className="mt-1 block text-xs text-slate-400">{hint}</span>}
    </label>
  );
}

/** Everything about how the clips look and sound. */
export default function LookOptions({ locked, onUnlock }: { locked: boolean; onUnlock: () => void }) {
  const { notify, clipSettings: st, setClipSettings } = useAgent();
  const set = (changes: Partial<ClipSettings>) => setClipSettings((s) => ({ ...s, ...changes }));
  const [section, setSection] = useState<Section>('length');
  const [category, setCategory] = useState<TemplateCategory>('all');
  const [playing, setPlaying] = useState<string | null>(null);
  const [logoBusy, setLogoBusy] = useState(false);
  const [logoBroken, setLogoBroken] = useState(false);
  const audio = useRef<HTMLAudioElement | null>(null);
  const logoInput = useRef<HTMLInputElement>(null);

  useEffect(() => () => audio.current?.pause(), []);

  const playMusic = (mood: string) => {
    audio.current?.pause();
    if (mood === 'auto' || playing === mood) {
      setPlaying(null);
      return;
    }
    const a = new Audio(`${BACKEND_URL}/api/previews/music/${mood}`);
    a.volume = 0.8;
    a.onended = () => setPlaying(null);
    audio.current = a;
    setPlaying(mood);
    a.play().catch(() => {
      if (audio.current !== a) return;
      setPlaying(null);
      notify('error', 'Could not play this music', 'Check that the backend is on.');
    });
  };

  const pickTemplate = (id: TemplateType) => {
    const templates = togglePick(st.templates, id);
    set({ templates, template: templates[0] });
  };
  const pickCaption = (id: SubtitleStyle | 'auto') => {
    const subtitleStyles = togglePick(st.subtitleStyles, id);
    const first = (subtitleStyles.find((x) => x !== 'auto') as SubtitleStyle | undefined) ?? 'hormozi';
    const c = colorsFor(first);
    set({ subtitleStyles, subtitleStyle: first, ...(st.customColors ? {} : { textColor: c.text, highlightColor: c.highlight }) });
  };

  const pickLogo = async (file?: File) => {
    if (!file) return;
    setLogoBusy(true);
    try {
      const { filePath } = await uploadLogoFile(file);
      setLogoBroken(false);
      set({ watermarkUrl: filePath });
    } catch (e) {
      notify('error', 'Logo not added', errorText(e));
    } finally {
      setLogoBusy(false);
    }
  };

  const lengthMode = st.useRange ? 'range' : st.duration === 'auto' ? 'auto' : 'fixed';
  const logo = st.watermarkUrl ? logoPreviewUrl(st.watermarkUrl) : null;
  const forced = (
    <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-sky-500/10 px-4 py-3 text-sm text-slate-200">
      <p>Reel format is on, so it decides this for you.</p>
      <button type="button" onClick={onUnlock} className="btn btn-sm btn-line">Turn off Reel format</button>
    </div>
  );

  return (
    <div>
      <Tabs
        label="Clip options"
        value={section}
        onChange={setSection}
        tabs={[
          { id: 'length', label: 'Number and length' },
          { id: 'layout', label: 'Layout' },
          { id: 'captions', label: 'Captions' },
          { id: 'sound', label: 'Sound' },
          { id: 'extras', label: 'Texts and extras' },
        ]}
      />
      <div role="tabpanel" className="pt-6">
        {section === 'length' && (
          <div className="space-y-7">
            <div>
              <p className="mb-2 flex justify-between text-sm font-semibold text-slate-100">
                <span>How many clips</span>
                <span className="tabular-nums">{st.clipCount}</span>
              </p>
              <SmoothSlider min={1} max={MAX_CLIPS} value={st.clipCount} marks={[1, 5, 10, 15, 20, 30]} label="How many clips" onChange={(clipCount) => set({ clipCount })} />
            </div>
            <div>
              {locked ? forced : (
              <fieldset>
                <legend className="mb-2 text-sm font-semibold text-slate-100">How long each clip is</legend>
                <Choice
                  label="How long each clip is"
                  value={lengthMode}
                  onChange={(m) =>
                    set(m === 'range' ? { useRange: true } : { useRange: false, duration: m === 'auto' ? 'auto' : typeof st.duration === 'number' ? st.duration : 45 })
                  }
                  options={[
                    { id: 'auto', label: `Short, ${AUTO_LENGTH[0]} to ${AUTO_LENGTH[1]} s` },
                    { id: 'fixed', label: 'One length' },
                    { id: 'range', label: 'Between two lengths' },
                  ]}
                />
                {lengthMode === 'fixed' && (
                  <div className="mt-4">
                    <p className="mb-1 text-sm tabular-nums text-slate-300">{st.duration} seconds</p>
                    <SmoothSlider min={LENGTH_MIN} max={LENGTH_MAX} value={typeof st.duration === 'number' ? st.duration : 45} marks={[15, 30, 45, 60, 90, 120]} formatMark={(m) => `${m}s`} label="Clip length in seconds" onChange={(duration) => set({ duration })} />
                  </div>
                )}
                {lengthMode === 'range' && (
                  <div className="mt-4 grid gap-6 sm:grid-cols-2">
                    <div>
                      <p className="mb-1 text-sm tabular-nums text-slate-300">At least {st.minDuration ?? 15} seconds</p>
                      <SmoothSlider min={LENGTH_MIN} max={LENGTH_MAX} value={st.minDuration ?? 15} marks={[15, 60, 120]} formatMark={(m) => `${m}s`} label="Shortest clip in seconds" onChange={(v) => set({ minDuration: v, maxDuration: Math.max(v, st.maxDuration ?? 60) })} />
                    </div>
                    <div>
                      <p className="mb-1 text-sm tabular-nums text-slate-300">At most {st.maxDuration ?? 60} seconds</p>
                      <SmoothSlider min={LENGTH_MIN} max={LENGTH_MAX} value={st.maxDuration ?? 60} marks={[15, 60, 120]} formatMark={(m) => `${m}s`} label="Longest clip in seconds" onChange={(v) => set({ maxDuration: v, minDuration: Math.min(v, st.minDuration ?? 15) })} />
                    </div>
                  </div>
                )}
              </fieldset>
            )}
            </div>
            <div className="grid grid-cols-1 gap-x-8 sm:grid-cols-2">
              <Switch label="Cut out silence" hint="Removes long pauses, at most 30% of a clip." checked={st.removeSilence ?? true} onChange={(removeSilence) => set({ removeSilence })} />
              <Switch label="Open with the best moment" hint="Puts a 1-second peek of the loudest moment first." checked={st.hookTeaser ?? true} onChange={(hookTeaser) => set({ hookTeaser })} />
            </div>
          </div>
        )}

        {section === 'layout' && (
          <div>
            {locked ? forced : (
            <fieldset>
              <legend className="mb-3 text-sm text-slate-400">Pick one, or several and the best fit is used for each clip.</legend>
              <Choice label="Kind of layout" value={category} options={TEMPLATE_CATEGORIES} onChange={setCategory} />
              <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4">
                {TEMPLATE_REGISTRY.filter((t) => category === 'all' || t.category === category).map((t) => {
                  const on = st.templates.includes(t.id);
                  return (
                    <button
                      key={t.id}
                      type="button"
                      aria-pressed={on}
                      onClick={() => pickTemplate(t.id)}
                      className={`cursor-pointer rounded-lg border p-2 text-left ${on ? 'border-[var(--sign)] ring-2 ring-[var(--sign)]' : 'border-slate-700 hover:border-slate-500'}`}
                    >
                      <span aria-hidden className="pointer-events-none block h-28 overflow-hidden rounded-md">{t.preview}</span>
                      <span className="mt-2 flex items-center justify-between gap-2 text-sm font-semibold text-slate-100">
                        <span className="truncate">{t.name}</span>
                        {on && <Check aria-hidden className="h-4 w-4 shrink-0" />}
                      </span>
                      <span className="line-clamp-2 text-xs text-slate-400">{t.desc}</span>
                    </button>
                  );
                })}
              </div>
            </fieldset>
            )}
            <div className="mt-7 grid gap-x-8 gap-y-5 sm:grid-cols-2">
              <label className="block">
                <span className="mb-1 block text-xs font-semibold text-slate-300">Where the webcam is in the video</span>
                <select value={st.facecamPosition || 'auto'} onChange={(e) => set({ facecamPosition: e.target.value as ClipSettings['facecamPosition'] })} className="field">
                  <option value="auto">Find it for me</option>
                  <option value="top_left">Top left</option>
                  <option value="top_right">Top right</option>
                  <option value="bottom_left">Bottom left</option>
                  <option value="bottom_right">Bottom right</option>
                </select>
              </label>
              {st.templates.includes('pip') && (
                <label className="block">
                  <span className="mb-1 block text-xs font-semibold text-slate-300">Where the small webcam goes in the clip</span>
                  <select value={st.pipCorner || 'bottom_right'} onChange={(e) => set({ pipCorner: e.target.value as ClipSettings['pipCorner'] })} className="field">
                    <option value="bottom_right">Bottom right</option>
                    <option value="bottom_left">Bottom left</option>
                    <option value="top_right">Top right</option>
                    <option value="top_left">Top left</option>
                  </select>
                </label>
              )}
              <div>
                <p className="mb-1 text-xs font-semibold text-slate-300">Webcam height: {Math.round((st.facecamRatio || 0.4) * 100)}% of the clip</p>
                <SmoothSlider min={25} max={50} value={Math.round((st.facecamRatio || 0.4) * 100)} marks={[25, 40, 50]} formatMark={(m) => `${m}%`} label="Webcam height in percent" onChange={(v) => set({ facecamRatio: v / 100 })} />
              </div>
              <Switch label="Follow faces" hint="Keeps the speaker in the frame." checked={st.enableFaceTracking ?? true} onChange={(enableFaceTracking) => set({ enableFaceTracking })} />
              <Switch label="Sharpen small webcams" hint="Takes longer, about 2 seconds per second of clip." checked={st.aiUpscale ?? true} onChange={(aiUpscale) => set({ aiUpscale })} />
            </div>
          </div>
        )}

        {section === 'captions' && (
          <div>
            {locked ? forced : (
            <fieldset>
              <legend className="mb-3 text-sm text-slate-400">Pick one, or several and the best fit is used for each clip.</legend>
              <div className="mb-4">
                <button type="button" aria-pressed={st.subtitleStyles.includes('auto')} onClick={() => pickCaption('auto')} className={`btn btn-sm ${st.subtitleStyles.includes('auto') ? 'btn-main' : 'btn-line'}`}>
                  Choose for me
                </button>
              </div>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4">
                {SUBTITLE_REGISTRY.map((s) => (
                  <CaptionCard key={s.id} s={s} on={st.subtitleStyles.includes(s.id)} onPick={() => pickCaption(s.id)} />
                ))}
              </div>
            </fieldset>
            )}
            <div className="mt-7 grid gap-6 sm:grid-cols-2">
              <div>
                <p className="mb-1 text-xs font-semibold text-slate-300">Caption language</p>
                <Choice
                  label="Caption language"
                  value={st.captionLanguage ?? 'auto'}
                  onChange={(captionLanguage) => set({ captionLanguage })}
                  options={[
                    { id: 'auto', label: 'Detect' },
                    { id: 'english', label: 'English' },
                    { id: 'hinglish', label: 'Hinglish' },
                  ]}
                />
              </div>
              <div>
                <p className="mb-1 text-xs font-semibold text-slate-300">Colours</p>
                <div className="flex flex-wrap items-center gap-4 text-sm text-slate-200">
                  {(
                    [
                      ['textColor', 'Text', '#FFFFFF'],
                      ['highlightColor', 'Current word', '#FFE600'],
                    ] as const
                  ).map(([key, label, fallback]) => (
                    <label key={key} className="flex cursor-pointer items-center gap-2">
                      <input type="color" value={st[key] || fallback} onChange={(e) => set({ [key]: e.target.value, customColors: true })} className="h-9 w-11 cursor-pointer rounded border border-slate-700 bg-transparent p-1" />
                      {label}
                    </label>
                  ))}
                  {st.customColors && (
                    <button type="button" onClick={() => set({ customColors: false, textColor: colorsFor(st.subtitleStyle).text, highlightColor: colorsFor(st.subtitleStyle).highlight })} className="btn btn-sm btn-bare">
                      Use the style&apos;s colours
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}

        {section === 'sound' && (
          <div className="space-y-5">
            <Switch label="Background music" hint="Copyright-free tracks made by this app." checked={Boolean(st.bgMusic)} onChange={(bgMusic) => set({ bgMusic })} />
            {st.bgMusic && (
              <div role="group" aria-label="Music style" className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {MUSIC_STYLES.map((m) => {
                  const on = (st.musicMood ?? 'auto') === m.id;
                  return (
                    <button
                      key={m.id}
                      type="button"
                      aria-pressed={on}
                      onClick={() => {
                        set({ musicMood: m.id });
                        playMusic(m.id);
                      }}
                      className={`flex cursor-pointer items-center justify-between gap-2 rounded-lg border px-3 py-2 text-left ${on ? 'border-[var(--sign)] ring-2 ring-[var(--sign)]' : 'border-slate-700 hover:border-slate-500'}`}
                    >
                      <span className="min-w-0">
                        <span className="block truncate text-sm font-semibold text-slate-100">{m.label}</span>
                        <span className="block truncate text-xs text-slate-400">{m.hint}</span>
                      </span>
                      {m.id !== 'auto' && (playing === m.id ? <Pause aria-hidden className="h-4 w-4 shrink-0" /> : <Play aria-hidden className="h-4 w-4 shrink-0 text-slate-400" />)}
                    </button>
                  );
                })}
              </div>
            )}
            <Switch label="Sound effects" hint="On cuts, hype words and the loudest moment." checked={Boolean(st.sfxCuts)} onChange={(sfxCuts) => set({ sfxCuts })} />
            {st.sfxCuts && (
              <Choice
                label="How many sound effects"
                value={st.sfxLevel ?? 'normal'}
                onChange={(sfxLevel) => set({ sfxLevel })}
                options={[
                  { id: 'light', label: 'A few' },
                  { id: 'normal', label: 'Normal' },
                  { id: 'lots', label: 'Lots' },
                ]}
              />
            )}
            <Switch label="Bleep swearing" hint="Also hides the word in the captions." checked={Boolean(st.profanityCensor)} onChange={(profanityCensor) => set({ profanityCensor })} />
          </div>
        )}

        {section === 'extras' && (
          <div className="space-y-6">
            {locked && (
              <p className="rounded-lg bg-sky-500/10 px-4 py-3 text-sm text-slate-200">
                Reel format writes its own opening text and skips the title and closing text below.
              </p>
            )}
            <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
              <TextField label="Title in the first 3 seconds" hint="Leave empty for no title." value={st.hookTitle || ''} onChange={(hookTitle) => set({ hookTitle })} />
              <TextField label="Text in the last 4 seconds" hint="Leave empty for no closing text." value={st.ctaText || ''} onChange={(ctaText) => set({ ctaText })} />
              <TextField label="Your own font" hint="A font name or the path of a .ttf file." value={st.customFontName || ''} onChange={(customFontName) => set({ customFontName })} />
              <div>
                <p className="mb-1 text-xs font-semibold text-slate-300">Logo on the clip</p>
                <div className="flex flex-wrap items-center gap-3">
                  <input ref={logoInput} type="file" accept="image/*" aria-label="Logo picture" className="hidden" onChange={(e) => { void pickLogo(e.target.files?.[0]); e.target.value = ''; }} />
                  {logo && !logoBroken && (
                    // eslint-disable-next-line @next/next/no-img-element -- served by the local backend
                    <img src={logo} alt="Your logo" onError={() => setLogoBroken(true)} className="h-10 w-10 rounded object-contain" />
                  )}
                  <button type="button" disabled={logoBusy} onClick={() => logoInput.current?.click()} className="btn btn-line">
                    {logoBusy && <Spinner />} {st.watermarkUrl ? 'Change logo' : 'Add a logo'}
                  </button>
                  {st.watermarkUrl && (
                    <button type="button" onClick={() => set({ watermarkUrl: '' })} className="btn btn-bare">Remove</button>
                  )}
                </div>
              </div>
            </div>
            <div className="grid grid-cols-1 gap-x-8 sm:grid-cols-2">
              <div>
                <Switch label="Progress bar" hint="A thin bar that fills while the clip plays." checked={Boolean(st.enableProgressBar)} onChange={(enableProgressBar) => set({ enableProgressBar })} />
                {st.enableProgressBar && (
                  <label className="mt-1 flex cursor-pointer items-center gap-2 text-sm text-slate-200">
                    <input type="color" value={st.progressBarColor || '#FFC20E'} onChange={(e) => set({ progressBarColor: e.target.value })} className="h-9 w-11 cursor-pointer rounded border border-slate-700 bg-transparent p-1" />
                    Bar colour
                  </label>
                )}
              </div>
              <Switch label="Follow my approved rules" hint="The agent edits each clip by the rules you approved." checked={st.reelAgent ?? true} onChange={(reelAgent) => set({ reelAgent })} />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
