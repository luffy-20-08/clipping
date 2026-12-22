'use client';

import React, { useEffect, useRef, useState } from 'react';
import { useDialog } from '@/components/agent/ui';
import { AnimatePresence, motion } from 'framer-motion';
import {
  Check,
  Layers,
  Loader2,
  Music,
  Palette,
  Play,
  Scissors,
  Clapperboard,
  Sparkles,
  Square,
  Type,
  Volume2,
  Wand2,
  X,
} from 'lucide-react';
import type { ClipOutput } from '@/types';
import { SUBTITLE_FONTS, SUBTITLE_REGISTRY, TEMPLATE_REGISTRY, fontLabel } from '@/lib/registries';
import TrimBar from './TrimBar';
import { MEDIA_HELP, NO_REASON, errorText, requestJson } from '@/lib/errors';

export interface MusicStyleOption {
  id: string;
  label: string;
  hint: string;
}

interface Suggestion {
  id: string;
  reason?: string;
  label?: string;
}

interface EditOptions {
  editable: boolean;
  reason?: string;
  current?: Record<string, string | boolean>;
  suggestions?: { templates: Suggestion[]; subtitle_styles: Suggestion[]; music: Suggestion[] };
  /** Reel format clip: it has a hook caption in the middle, and 3 other hook ideas. */
  reel?: boolean;
  alt_hooks?: string[];
  /** Trim handles: where the clip sits in its kept footage (which has extra seconds around it). */
  trim?: { window: [number, number]; source_dur: number; pad_before: number; source_url: string };
}

interface ClipEditorProps {
  clip: ClipOutput;
  apiBase: string;
  musicStyles: MusicStyleOption[];
  onClose: () => void;
  onDone: (clipId: string) => void;
  notify: (type: 'success' | 'error' | 'info', title: string, message?: string) => void;
  /** Opens the same clip in the Studio (layers: texts, pictures, sounds, crop...). */
  onOpenStudio?: () => void;
}

type Tab = 'trim' | 'look' | 'captions' | 'text' | 'sound';

const TABS: { id: Tab; label: string; icon: React.ElementType }[] = [
  { id: 'trim', label: 'Trim', icon: Scissors },
  { id: 'look', label: 'Layout', icon: Layers },
  { id: 'captions', label: 'Captions', icon: Type },
  { id: 'text', label: 'Text & colours', icon: Palette },
  { id: 'sound', label: 'Music & effects', icon: Music },
];

function Toggle({ on, onClick, label, hint }: { on: boolean; onClick: () => void; label: string; hint: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full flex items-center justify-between gap-3 p-3 rounded-xl border text-left transition-colors cursor-pointer ${
        on ? 'border-[var(--sign)] bg-[var(--sign)]/15' : 'border-slate-800 bg-slate-950/40 hover:border-slate-700'
      }`}
    >
      <span>
        <span className="block text-xs font-bold text-white">{label}</span>
        <span className="block text-xs text-slate-400">{hint}</span>
      </span>
      <span
        className={`relative w-9 h-5 rounded-full transition-colors shrink-0 ${on ? 'bg-violet-600' : 'bg-slate-700'}`}
      >
        <motion.span
          className="absolute top-0.5 w-4 h-4 rounded-full bg-slate-50 shadow"
          animate={{ left: on ? 18 : 2 }}
          transition={{ type: 'spring', stiffness: 500, damping: 32 }}
        />
      </span>
    </button>
  );
}

/**
 * Edit a finished clip: pick another layout, caption style, colours, hook / CTA text, music and
 * effects, with suggestions that fit this clip. The clip is re-made from its kept footage and
 * replaces the old version.
 */
export default function ClipEditor({ clip, apiBase, musicStyles, onClose, onDone, notify, onOpenStudio }: ClipEditorProps) {
  const [opts, setOpts] = useState<EditOptions | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>('trim');
  const [trim, setTrim] = useState<[number, number] | null>(null);
  const [draft, setDraft] = useState<Record<string, string | boolean>>({});
  const [busy, setBusy] = useState(false);
  const [stage, setStage] = useState('');
  const [hoverSub, setHoverSub] = useState<string | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const pollRef = useRef<number | null>(null);
  // Post queue: after the edit, the clip waits for its time slot on YouTube Shorts / Instagram Reels.
  const [queuePost, setQueuePost] = useState(false);
  const [canPost, setCanPost] = useState(false);

  const dialog = useDialog(true, () => undefined);

  useEffect(() => {
    let alive = true;
    Promise.all([
      requestJson(`${apiBase}/api/post-queue`),
      requestJson(`${apiBase}/api/social/accounts`),
    ])
      .then(([q, a]) => {
        if (!alive) return;
        const connected = Boolean(a?.youtube?.connected || a?.instagram?.connected);
        setCanPost(connected);
        setQueuePost(connected && Boolean(q?.schedule?.queue_edits_by_default));
      })
      .catch((e) => alive && notify('error', 'Posting options did not load', errorText(e)));
    return () => {
      alive = false;
    };
  }, [apiBase, notify]);

  useEffect(() => {
    let alive = true;
    requestJson(`${apiBase}/api/library/${encodeURIComponent(clip.id)}/edit`)
      .then((data) => {
        if (alive) {
          setOpts(data);
          setDraft({ ...(data.current || {}) });
          if (data.trim?.window && data.trim.source_dur > 0) setTrim([data.trim.window[0], data.trim.window[1]]);
          else setTab('look');
        }
      })
      .catch((e) => alive && setLoadError(errorText(e)));
    return () => {
      alive = false;
      if (pollRef.current) window.clearInterval(pollRef.current);
      audioRef.current?.pause();
    };
  }, [apiBase, clip.id]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !busy) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, onClose]);

  const set = (k: string, v: string | boolean) => setDraft((d) => ({ ...d, [k]: v }));
  const win = opts?.trim?.window;
  const trimChanged = Boolean(trim && win && (Math.abs(trim[0] - win[0]) > 0.05 || Math.abs(trim[1] - win[1]) > 0.05));
  const changed = [
    ...Object.keys(draft).filter((k) => draft[k] !== opts?.current?.[k]),
    ...(trimChanged ? ['trim'] : []),
  ];
  const sugg = opts?.suggestions;
  const suggested = (list: Suggestion[] | undefined, id: string) => (list || []).some((s) => s.id === id);

  const playMusic = (id: string) => {
    const a = audioRef.current ?? (audioRef.current = new Audio());
    if (playing === id || id === 'auto') {
      a.pause();
      setPlaying(null);
      return;
    }
    a.pause();
    a.setAttribute('src', `${apiBase}/api/previews/music/${id}`);
    a.addEventListener('ended', () => setPlaying(null), { once: true });
    setPlaying(id);
    a.play().catch((e) => {
      if (e?.name === 'AbortError') return; // stopped or switched before it began
      setPlaying(null);
      notify('error', 'Could not play this music', 'Check that the backend is on, then press play again.');
    });
  };

  const save = async () => {
    if ((!changed.length && !queuePost) || busy) return;
    audioRef.current?.pause();
    setPlaying(null);
    if (!changed.length) {
      // nothing to re-make: just queue the clip as it is
      setBusy(true);
      try {
        const data = await requestJson(`${apiBase}/api/post-queue`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ clip_id: clip.id }),
        });
        if (data.draft_mode) {
          notify(
            'success',
            'Saved as Instagram draft awaiting approval',
            data.queue_item
              ? 'YouTube was queued and Instagram was saved as a draft on the Publish page.'
              : 'Review and approve it on the Publish page before publishing.'
          );
        } else {
          notify('success', 'Added to the post queue', 'It goes out at the next posting time (see the Publish page).');
        }
        onClose();
      } catch (e) {
        notify('error', 'Could not add it to the post queue', errorText(e));
      } finally {
        setBusy(false);
      }
      return;
    }
    setBusy(true);
    setStage('Re-making the clip with your changes...');
    const body: Record<string, string | boolean | number[]> = {};
    for (const k of changed) if (k !== 'trim') body[k] = draft[k];
    if (trimChanged && trim) body.trim = trim;
    setStage(trimChanged ? 'Re-making the clip with your new start and end...' : 'Re-making the clip with your changes...');
    if (queuePost) body.queue_post = true;
    try {
      await requestJson(`${apiBase}/api/library/${encodeURIComponent(clip.id)}/edit`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      let missed = 0;
      pollRef.current = window.setInterval(async () => {
        try {
          const st = await requestJson(`${apiBase}/api/library/${encodeURIComponent(clip.id)}/edit/status`);
          missed = 0;
          if (st.status === 'idle') {
            st.status = 'failed';
            st.error = 'The backend restarted during the edit. Your old clip is unchanged. Save again to redo it.';
          }
          if (st.stage) setStage(st.stage);
          if (st.status === 'done' || st.status === 'failed') {
            if (pollRef.current) window.clearInterval(pollRef.current);
            setBusy(false);
            if (st.status === 'done') {
              notify(
                'success',
                st.drafted ? 'Saved as Instagram draft awaiting approval' : 'Clip updated',
                st.drafted && st.queued
                  ? 'Edited clip saved: Instagram draft awaits approval and YouTube is queued.'
                  : st.drafted
                  ? 'Edited clip saved as Instagram draft awaiting approval on the Publish page.'
                  : st.queued
                  ? 'Your edited clip replaced the old version and is waiting in the post queue.'
                  : 'Your edited clip replaced the old version.',
              );
              onDone(clip.id);
            } else {
              notify('error', 'Could not re-make the clip', st.error || NO_REASON);
            }
          }
        } catch (e) {
          // a hiccup is not a failure; about 15 s without an answer is
          missed += 1;
          if (missed < 10 || !pollRef.current) return;
          window.clearInterval(pollRef.current);
          pollRef.current = null;
          setBusy(false);
          notify('error', 'Could not re-make the clip', errorText(e));
        }
      }, 1500);
    } catch (e) {
      setBusy(false);
      notify('error', 'Could not start the edit', errorText(e));
    }
  };

  const chip = (on: boolean) =>
    `relative px-3 py-2 rounded-xl border text-left transition-colors cursor-pointer ${
      on ? 'border-[var(--sign)] bg-[var(--sign)]/15 text-white' : 'border-slate-800 bg-slate-950/40 text-slate-300 hover:border-slate-600'
    }`;

  return (
    <motion.div
      className="fixed inset-0 z-[80] bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      onClick={() => !busy && onClose()}
    >
      <motion.div
        ref={dialog}
        role="dialog"
        aria-modal="true"
        aria-label={`Edit ${clip.title}`}
        className="w-full max-w-6xl max-h-[92vh] overflow-hidden bg-slate-900 border border-slate-800 rounded-xl shadow-2xl flex flex-col"
        initial={{ y: 24, scale: 0.98 }}
        animate={{ y: 0, scale: 1 }}
        exit={{ y: 24, scale: 0.98 }}
        transition={{ type: 'spring', stiffness: 320, damping: 30 }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-slate-800">
          <div className="min-w-0">
            <h2 className="text-base sign-type text-white flex items-center gap-2">
              <Wand2 className="w-4 h-4 text-slate-300" /> Edit clip
            </h2>
            <p className="text-xs text-slate-400 truncate">{clip.postTitle || clip.title}</p>
          </div>
          {onOpenStudio && opts?.editable && (
            <button
              type="button"
              onClick={onOpenStudio}
              disabled={busy}
              title="Open the clip with its layers apart: captions, texts, pictures, music, sounds, crop"
              className="ml-auto inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold shadow-lg cursor-pointer disabled:opacity-40 transition"
            >
              <Clapperboard className="w-4 h-4" /> Open in Studio
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="p-2 rounded-xl hover:bg-slate-800 text-slate-400 hover:text-white transition cursor-pointer disabled:opacity-40"
            aria-label="Close editor"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto">
          <div className="grid grid-cols-1 lg:grid-cols-[280px_1fr] gap-6 p-6">
            {/* Current clip */}
            <div className="space-y-3">
              <div className="relative aspect-[9/16] max-h-[60vh] mx-auto bg-black rounded-xl overflow-hidden">
                <video src={clip.videoUrl} onError={() => notify('error', 'This video could not be played', MEDIA_HELP)} controls playsInline className="w-full h-full object-contain" />
                {busy && (
                  <div className="absolute inset-0 bg-slate-950/70 flex flex-col items-center justify-center gap-3 text-center p-4">
                    <Loader2 className="w-8 h-8 text-slate-300 animate-spin" />
                    <p className="text-xs text-slate-200">{stage}</p>
                  </div>
                )}
              </div>
              {opts?.editable && (
                <div className="text-xs text-slate-400 space-y-1">
                  <p className="font-mono">
                    Now: {String(opts.current?.template).replace(/_/g, ' ')}, {String(opts.current?.subtitle_style).replace(/_/g, ' ')}
                  </p>
                  <p>Changes re-make the clip from its original footage, so quality stays the same.</p>
                </div>
              )}
            </div>

            {/* Options */}
            <div className="space-y-6 min-w-0">
              {!opts && !loadError && (
                <div className="space-y-3">
                  <div className="h-10 bg-slate-800/80 animate-pulse rounded-xl" />
                  <div className="h-40 bg-slate-800/80 animate-pulse rounded-xl" />
                </div>
              )}
              {loadError && (
                <p className="text-xs text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-xl p-4">
                  Could not load the edit options: {loadError}. Is the backend running?
                </p>
              )}
              {opts && !opts.editable && (
                <p className="text-sm text-slate-300 bg-slate-950/50 border border-slate-800 rounded-xl p-6">{opts.reason}</p>
              )}

              {opts?.editable && (
                <>
                  {/* Suggestions */}
                  {sugg && (sugg.templates.length > 0 || sugg.subtitle_styles.length > 0 || sugg.music.length > 0) && (
                    <div className="bg-[var(--sign)]/15 border border-[var(--sign)] rounded-xl p-4 space-y-3">
                      <p className="text-xs font-bold text-white flex items-center gap-1.5">
                        <Sparkles className="w-4 h-4 text-slate-300" /> Suggested for this clip
                        {sugg.templates[0]?.reason && (
                          <span className="font-normal text-slate-400">· {sugg.templates[0].reason}</span>
                        )}
                      </p>
                      <div className="flex flex-wrap gap-2">
                        {sugg.templates.map((s) => {
                          const t = TEMPLATE_REGISTRY.find((x) => x.id === s.id);
                          return (
                            <button key={`t-${s.id}`} type="button" onClick={() => set('template', s.id)} className={chip(draft.template === s.id)}>
                              <span className="text-xs text-slate-400 block">Layout</span>
                              <span className="text-xs font-bold">{t?.name || s.id}</span>
                            </button>
                          );
                        })}
                        {sugg.subtitle_styles.map((s) => {
                          const st = SUBTITLE_REGISTRY.find((x) => x.id === s.id);
                          return (
                            <button key={`s-${s.id}`} type="button" onClick={() => set('subtitle_style', s.id)} className={chip(draft.subtitle_style === s.id)}>
                              <span className="text-xs text-slate-400 block">Captions</span>
                              <span className="text-xs font-bold" style={{ fontFamily: SUBTITLE_FONTS[s.id] }}>
                                {st?.name || s.id}
                              </span>
                            </button>
                          );
                        })}
                        {sugg.music.map((s) => (
                          <button
                            key={`m-${s.id}`}
                            type="button"
                            onClick={() => {
                              set('bg_music', true);
                              set('music_mood', s.id);
                            }}
                            title={s.reason}
                            className={chip(Boolean(draft.bg_music) && draft.music_mood === s.id)}
                          >
                            <span className="text-xs text-slate-400 block">Music</span>
                            <span className="text-xs font-bold">{s.label || s.id}</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Tabs */}
                  <div className="flex flex-wrap gap-2">
                    {TABS.map((t) => (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() => setTab(t.id)}
                        className={`relative flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold transition-colors cursor-pointer ${
                          tab === t.id ? 'text-white' : 'text-slate-400 hover:text-white'
                        }`}
                      >
                        {tab === t.id && (
                          <motion.span
                            layoutId="editor-tab"
                            className="absolute inset-0 rounded-xl bg-[var(--sign)]/15 border border-[var(--sign)]"
                            transition={{ type: 'spring', stiffness: 500, damping: 36 }}
                          />
                        )}
                        <t.icon className="relative w-3.5 h-3.5" />
                        <span className="relative">{t.label}</span>
                      </button>
                    ))}
                  </div>

                  <AnimatePresence mode="wait">
                    <motion.div
                      key={tab}
                      initial={{ opacity: 0, y: 6 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, y: -6 }}
                      transition={{ duration: 0.15 }}
                    >
                      {tab === 'trim' && (
                        <div className="space-y-3">
                          {opts?.trim && trim && opts.trim.source_dur > 0 ? (
                            <>
                              <p className="text-xs text-slate-400">
                                Too much at the start or end, or the moment cut short? Drag the handles, then press Save trim.{' '}
                                {opts.trim.pad_before > 0.5 || opts.trim.source_dur - opts.trim.window[1] > 0.5
                                  ? 'The footage has extra seconds around the clip, so you can also make it longer.'
                                  : 'This clip was made before clips kept extra footage, so it can only be made shorter.'}
                              </p>
                              <TrimBar
                                src={`${apiBase}${opts.trim.source_url}`}
                                duration={opts.trim.source_dur}
                                value={trim}
                                onChange={setTrim}
                                original={opts.trim.window}
                              />
                            </>
                          ) : (
                            <p className="text-xs text-slate-400 bg-slate-950/50 border border-slate-800 rounded-xl p-4">
                              This clip&apos;s kept footage has no length info, so it cannot be trimmed here.
                            </p>
                          )}
                        </div>
                      )}

                      {tab === 'look' && (
                        <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-4 gap-4">
                          {TEMPLATE_REGISTRY.filter((t) => t.id !== 'auto').map((t) => (
                            <button key={t.id} type="button" onClick={() => set('template', t.id)} className={`${chip(draft.template === t.id)} space-y-2`}>
                              <div className="h-24 rounded-xl overflow-hidden pointer-events-none">{t.preview}</div>
                              <span className="flex items-center justify-between gap-1">
                                <span className="text-xs font-bold truncate">{t.name}</span>
                                {suggested(sugg?.templates, t.id) && <Sparkles className="w-3 h-3 text-slate-300 shrink-0" />}
                                {draft.template === t.id && <Check className="w-3.5 h-3.5 text-slate-300 shrink-0" />}
                              </span>
                            </button>
                          ))}
                        </div>
                      )}

                      {tab === 'captions' && (
                        <div className="space-y-3">
                          <p className="text-xs text-slate-400">Hover a style to watch it move.</p>
                          <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-4 gap-4">
                            {SUBTITLE_REGISTRY.map((s) => (
                              <button
                                key={s.id}
                                type="button"
                                onClick={() => set('subtitle_style', s.id)}
                                onMouseEnter={() => setHoverSub(s.id)}
                                onMouseLeave={() => setHoverSub((c) => (c === s.id ? null : c))}
                                className={`${chip(draft.subtitle_style === s.id)} space-y-2`}
                              >
                                <div className="relative h-20 rounded-xl bg-slate-950 flex items-center justify-center overflow-hidden">
                                  <div className="p-2 [&_*]:[font-family:inherit]" style={{ fontFamily: SUBTITLE_FONTS[s.id] }}>
                                    {s.previewText}
                                  </div>
                                  {hoverSub === s.id && (
                                    <video
                                      src={`${apiBase}/api/previews/captions/${s.id}`}
                                      autoPlay
                                      muted
                                      loop
                                      playsInline
                                      className="absolute inset-0 w-full h-full object-cover"
                                      style={{ objectPosition: '50% 69%' }}
                                    />
                                  )}
                                </div>
                                <span className="flex items-center justify-between gap-1">
                                  <span className="text-xs font-bold truncate">{s.name}</span>
                                  {suggested(sugg?.subtitle_styles, s.id) && <Sparkles className="w-3 h-3 text-slate-300 shrink-0" />}
                                  {draft.subtitle_style === s.id && <Check className="w-3.5 h-3.5 text-slate-300 shrink-0" />}
                                </span>
                                <span className="block text-xs font-mono text-slate-500 truncate">Font: {fontLabel(s.id)}</span>
                              </button>
                            ))}
                          </div>
                        </div>
                      )}

                      {tab === 'text' && (
                        <div className="space-y-4 max-w-xl">
                          {opts?.reel && (
                            <div className="space-y-2">
                              <label className="block space-y-1.5">
                                <span className="text-xs font-bold text-slate-200">Hook caption (middle of the video, whole clip)</span>
                                <textarea
                                  value={String(draft.hook_caption ?? '')}
                                  onChange={(e) => set('hook_caption', e.target.value)}
                                  maxLength={80}
                                  rows={2}
                                  placeholder="Write your own, e.g. Bro forgot he's playing a game 😭  (empty = no hook caption)"
                                  className="w-full resize-none bg-slate-950/70 border border-slate-800 rounded-xl px-3 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-[var(--sign)]"
                                />
                              </label>
                              {(opts.alt_hooks || []).length > 0 && (
                                <div className="flex flex-wrap gap-2">
                                  {(opts.alt_hooks || []).map((h) => (
                                    <button
                                      key={h}
                                      type="button"
                                      onClick={() => set('hook_caption', h)}
                                      title="Use this hook"
                                      className={`px-3 py-1.5 rounded-xl text-xs border transition cursor-pointer ${
                                        draft.hook_caption === h
                                          ? 'bg-blue-600 text-white border-[var(--sign)]'
                                          : 'bg-slate-900 border-slate-800 text-slate-300 hover:text-white hover:border-[var(--sign)]'
                                      }`}
                                    >
                                      {h}
                                    </button>
                                  ))}
                                </div>
                              )}
                              <p className="text-xs text-slate-500">
                                Max 2 lines on the video. Emoji work (😭💀🔥). Press Save to re-make the clip with it.
                              </p>
                            </div>
                          )}
                          <label className="block space-y-1.5">
                            <span className="text-xs font-bold text-slate-200">Hook title (first 3.5 s)</span>
                            <input
                              value={String(draft.hook_title ?? '')}
                              onChange={(e) => set('hook_title', e.target.value)}
                              maxLength={60}
                              placeholder="Empty = written automatically from the clip"
                              className="w-full bg-slate-950/60 border border-slate-800 rounded-xl px-3 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-[var(--sign)]"
                            />
                          </label>
                          <label className="block space-y-1.5">
                            <span className="text-xs font-bold text-slate-200">Call to action (last 4 s)</span>
                            <input
                              value={String(draft.cta_text ?? '')}
                              onChange={(e) => set('cta_text', e.target.value)}
                              maxLength={40}
                              placeholder="e.g. FOLLOW FOR MORE"
                              className="w-full bg-slate-950/60 border border-slate-800 rounded-xl px-3 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-[var(--sign)]"
                            />
                          </label>
                          <div className="space-y-2">
                            <span className="text-xs font-bold text-slate-200">Caption colours</span>
                            <div className="flex flex-wrap items-center gap-4">
                              {(
                                [
                                  ['text_color', 'Text', '#FFFFFF'],
                                  ['highlight_color', 'Highlighted word', '#FFE600'],
                                ] as const
                              ).map(([k, label, def]) => (
                                <label key={k} className="flex items-center gap-2 text-xs text-slate-300">
                                  <input
                                    type="color"
                                    value={String(draft[k] || def)}
                                    onChange={(e) => set(k, e.target.value)}
                                    className="w-8 h-8 rounded-xl cursor-pointer bg-transparent"
                                  />
                                  {label}
                                </label>
                              ))}
                              <button
                                type="button"
                                onClick={() => {
                                  set('text_color', '');
                                  set('highlight_color', '');
                                }}
                                className="text-xs text-slate-300 hover:text-slate-300 font-semibold cursor-pointer"
                              >
                                Use the style&apos;s own colours
                              </button>
                            </div>
                          </div>
                          <Toggle on={Boolean(draft.remove_silence)} onClick={() => set('remove_silence', !draft.remove_silence)} label="Remove dead air" hint="Cut pauses and um/uh" />
                          <Toggle on={Boolean(draft.enable_progress_bar)} onClick={() => set('enable_progress_bar', !draft.enable_progress_bar)} label="Progress bar" hint="A bar filling along the bottom" />
                          <Toggle on={Boolean(draft.profanity_censor)} onClick={() => set('profanity_censor', !draft.profanity_censor)} label="Censor swearing" hint="Bleep and mask bad words" />
                        </div>
                      )}

                      {tab === 'sound' && (
                        <div className="space-y-4">
                          <Toggle on={Boolean(draft.bg_music)} onClick={() => set('bg_music', !draft.bg_music)} label="Background music" hint="Quieter under speech" />
                          {Boolean(draft.bg_music) && (
                            <div className="space-y-2">
                              <span className="text-xs font-bold text-slate-200">Music style · click to hear it</span>
                              <div className="grid grid-cols-3 sm:grid-cols-5 lg:grid-cols-7 gap-2">
                                {musicStyles.map((m) => (
                                  <button
                                    key={m.id}
                                    type="button"
                                    onClick={() => {
                                      set('music_mood', m.id);
                                      playMusic(m.id);
                                    }}
                                    className={`${chip(draft.music_mood === m.id)} text-center`}
                                  >
                                    {m.id !== 'auto' && (
                                      <span className="absolute top-1 right-1.5">
                                        {playing === m.id ? <Square className="w-2.5 h-2.5" /> : <Play className="w-2.5 h-2.5 opacity-60" />}
                                      </span>
                                    )}
                                    <span className="block text-xs font-bold">{m.label}</span>
                                    <span className="block text-xs text-slate-500">{m.hint}</span>
                                    {suggested(sugg?.music, m.id) && <Sparkles className="absolute bottom-1 right-1.5 w-2.5 h-2.5 text-slate-300" />}
                                  </button>
                                ))}
                              </div>
                            </div>
                          )}
                          <Toggle on={Boolean(draft.sfx_cuts)} onClick={() => set('sfx_cuts', !draft.sfx_cuts)} label="Sound effects" hint="Whooshes, impacts, dings on key moments" />
                          {Boolean(draft.sfx_cuts) && (
                            <div className="grid grid-cols-3 gap-2 max-w-md">
                              {(
                                [
                                  ['light', 'A few'],
                                  ['normal', 'Balanced'],
                                  ['lots', 'Lots'],
                                ] as const
                              ).map(([id, label]) => (
                                <button key={id} type="button" onClick={() => set('sfx_level', id)} className={`${chip(draft.sfx_level === id)} text-center text-xs font-bold`}>
                                  <Volume2 className="inline w-3 h-3 mr-1" />
                                  {label}
                                </button>
                              ))}
                            </div>
                          )}
                        </div>
                      )}
                    </motion.div>
                  </AnimatePresence>
                </>
              )}
            </div>
          </div>
        </div>

        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 px-6 py-4 border-t border-slate-800">
          <p className="text-xs text-slate-400">
            {changed.length
              ? `${changed.length} change${changed.length === 1 ? '' : 's'}: ${changed.map((k) => k.replace(/_/g, ' ')).join(', ')}`
              : 'Pick what to change. Suggestions are marked with ✦.'}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <label
              className={`flex items-center gap-2 px-3 py-2 rounded-xl text-xs ${canPost ? 'text-slate-200 cursor-pointer' : 'text-slate-500'}`}
              title={canPost ? 'It waits for your OK on the Publish page' : 'Connect YouTube or Instagram in Settings first'}
            >
              <input
                type="checkbox"
                checked={queuePost}
                disabled={!canPost || busy}
                onChange={(e) => setQueuePost(e.target.checked)}
                className="accent-[var(--sign)]"
              />
              Prepare a post after this
            </label>
            <button
              type="button"
              onClick={onClose}
              disabled={busy}
              className="px-4 py-2.5 rounded-xl text-xs font-semibold text-slate-300 hover:text-white hover:bg-slate-800 transition cursor-pointer disabled:opacity-40"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={() => void save()}
              disabled={(!changed.length && !queuePost) || busy || (changed.length > 0 && !opts?.editable)}
              className="relative overflow-hidden flex items-center gap-2 px-5 py-2.5 rounded-xl bg-blue-600 text-white text-xs font-bold shadow-lg disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
            >
              {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Wand2 className="w-4 h-4" />}
              {busy
                ? changed.length
                  ? 'Re-making...'
                  : 'Adding...'
                : changed.length
                  ? queuePost
                    ? 'Save and prepare a post'
                    : changed.length === 1 && trimChanged
                      ? 'Save trim'
                      : 'Save changes'
                  : 'Prepare a post'}
            </button>
          </div>
        </div>
      </motion.div>
    </motion.div>
  );
}
