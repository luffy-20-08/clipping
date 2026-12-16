'use client';

import React, { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Clapperboard,
  Wand2,
  Download,
  Copy,
  Check,
  RotateCcw,
  Film,
  Play,
  X,
  ChevronLeft,
  ChevronRight,
  Sparkles,
  Trash2,
  Share2,
  Clock,
  Layers,
  Coins,
  AlertCircle,
  Megaphone,
} from 'lucide-react';
import { ClipOutput } from '@/types';

interface OutputGalleryProps {
  clips: ClipOutput[];
  onReset?: () => void;
  onDeleteClip?: (id: string) => void;
  /** Opens the editor for a clip (layout, captions, colours, music...). */
  onEditClip?: (clip: ClipOutput, mode?: 'edit' | 'studio') => void;
}

/** Reel format outputs: the hook in the video, 3 other hooks, a YouTube title and hashtags. */
function ReelPost({ clip }: { clip: ClipOutput }) {
  const [copied, setCopied] = useState<string | null>(null);
  if (!clip.hookCaption && !clip.altHooks?.length) return null;
  const copy = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(key);
      setTimeout(() => setCopied(null), 1500);
    } catch {
      // clipboard blocked: nothing to do
    }
  };
  const row = (key: string, label: string, text: string) => (
    <button
      key={key}
      type="button"
      onClick={() => copy(key, text)}
      title="Copy"
      className="w-full flex items-start justify-between gap-2 text-left px-2.5 py-1.5 rounded-xl bg-slate-950/60 border border-slate-800 hover:border-violet-500/50 cursor-pointer"
    >
      <span className="min-w-0">
        <span className="block text-[10px] font-mono text-slate-500">{label}</span>
        <span className="block text-[11px] text-slate-200 break-words">{text}</span>
      </span>
      {copied === key ? <Check className="w-3.5 h-3.5 text-emerald-400 shrink-0 mt-0.5" /> : <Copy className="w-3.5 h-3.5 text-slate-500 shrink-0 mt-0.5" />}
    </button>
  );
  return (
    <div className="space-y-1.5">
      {clip.hookCaption && row('hook', 'Hook in the video', clip.hookCaption)}
      {(clip.altHooks || []).map((h, i) => row(`alt${i}`, `Other hook ${i + 1}`, h))}
      {clip.postTitle && row('title', 'YouTube title', clip.postTitle)}
      {clip.hashtags?.length ? row('tags', 'Hashtags', clip.hashtags.join(' ')) : null}
    </div>
  );
}

export default function OutputGallery({ clips, onReset, onDeleteClip, onEditClip }: OutputGalleryProps) {
  const [copiedId, setCopiedId] = useState<string | null>(null);
  // The clip open in the big player (index into clips). Cards show a still frame only: one <video>
  // per card made hundreds of stream requests, and the clip being watched stalled behind them.
  const [openIndex, setOpenIndex] = useState<number | null>(null);
  const openClip = openIndex !== null ? clips[openIndex] : null;
  const posterUrl = (c: ClipOutput) => c.videoUrl.replace('/stream', '/poster');

  useEffect(() => {
    if (openIndex === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpenIndex(null);
      if (e.key === 'ArrowRight') setOpenIndex((i) => (i === null ? i : Math.min(clips.length - 1, i + 1)));
      if (e.key === 'ArrowLeft') setOpenIndex((i) => (i === null ? i : Math.max(0, i - 1)));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [openIndex, clips.length]);

  const handleCopyUrl = async (clipId: string, url: string) => {
    try {
      const fullUrl = url.startsWith('http') ? url : `${window.location.origin}${url}`;
      await navigator.clipboard.writeText(fullUrl);
      setCopiedId(clipId);
      setTimeout(() => setCopiedId(null), 2000);
    } catch (e) {
      console.error('Failed to copy', e);
    }
  };

  const formatDuration = (seconds: number) => {
    const mins = Math.floor(seconds / 60);
    const secs = Math.round(seconds % 60);
    if (mins > 0) return `${mins}m ${secs < 10 ? '0' : ''}${secs}s`;
    return `${secs}s`;
  };

  if (clips.length === 0) {
    return (
      <motion.div
        initial={{ opacity: 0, scale: 0.95 }}
        animate={{ opacity: 1, scale: 1 }}
        className="w-full bg-slate-900 border border-slate-800 rounded-xl p-12 md:p-16 text-center space-y-6 shadow-xl"
      >
        <div className="w-16 h-16 rounded-xl bg-blue-500/10 border border-violet-500/30 flex items-center justify-center mx-auto text-violet-400 shadow-lg">
          <Film className="w-8 h-8" />
        </div>
        <div className="space-y-2 max-w-md mx-auto">
          <h3 className="text-lg font-bold text-white">No Clips Generated Yet</h3>
          <p className="text-xs md:text-sm text-slate-400">
            Upload or select a video on the Dashboard to automatically detect viral hooks and render 9:16 vertical shorts.
          </p>
        </div>
        {onReset && (
          <button
            onClick={onReset}
            className="px-6 py-3 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold transition shadow-lg cursor-pointer inline-flex items-center gap-2"
          >
            <Sparkles className="w-4 h-4" />
            <span>Create Your First Clip</span>
          </button>
        )}
      </motion.div>
    );
  }

  return (
    <div className="w-full space-y-8">
      {/* Header Bar */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-slate-900 border border-slate-800 rounded-xl p-6 shadow-xl">
        <div className="space-y-1">
          <div className="flex items-center gap-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2.5">
              <Film className="w-5 h-5 text-cyan-400" />
              <span>Generated Shorts ({clips.length})</span>
            </h2>
            <span className="text-xs font-semibold px-3 py-1.5 rounded-xl bg-emerald-500/10 text-emerald-400 border border-emerald-500/25 flex items-center gap-1.5">
              <Sparkles className="w-3 h-3" />
              Ready for Export
            </span>
          </div>
          <p className="text-xs md:text-sm text-slate-400">
            Exported in 9:16 vertical format with Hormozi styled subtitles and face tracking.
          </p>
        </div>

        {onReset && (
          <motion.button
            whileHover={{ y: -2 }}
            whileTap={{ scale: 0.98 }}
            onClick={onReset}
            className="flex items-center gap-2 px-5 py-2.5 bg-slate-800 hover:bg-slate-700 text-slate-200 hover:text-white rounded-xl text-xs font-semibold transition border border-slate-700/80 cursor-pointer self-start sm:self-auto shadow-md"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Process New Video</span>
          </motion.button>
        )}
      </div>

      {/* 9:16 Video Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 md:gap-8">
        <AnimatePresence>
          {clips.map((clip, index) => {
            const isCopied = copiedId === clip.id;
            const tokensForClip = clip.tokensUsed ?? 350;

            return (
              <motion.div
                key={clip.id || index}
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.95 }}
                transition={{ duration: 0.3, delay: Math.min(index, 8) * 0.05 }}
                whileHover={{ y: -4 }}
                className="lift bg-slate-900 border border-slate-800 hover:border-blue-500/50 rounded-xl overflow-hidden flex flex-col justify-between transition-all duration-200 shadow-lg group"
              >
                {/* 9:16 Player Area */}
                <div className="relative aspect-[9/16] bg-slate-950 flex items-center justify-center overflow-hidden border-b border-slate-800/80">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={posterUrl(clip)}
                    alt=""
                    loading="lazy"
                    decoding="async"
                    className="w-full h-full object-cover"
                    onError={(e) => {
                      e.currentTarget.style.visibility = 'hidden';
                    }}
                  />

                  {/* Opens the big player */}
                  <button
                    onClick={() => setOpenIndex(index)}
                    aria-label="Play clip"
                    title="Play in the big player"
                    className="absolute inset-0 flex items-center justify-center bg-black/30 opacity-90 group-hover:opacity-100 group-hover:bg-black/20 transition-all cursor-pointer"
                  >
                    <motion.div
                      whileHover={{ scale: 1.15 }}
                      whileTap={{ scale: 0.95 }}
                      className="w-14 h-14 rounded-xl bg-blue-600 text-white flex items-center justify-center shadow-xl"
                    >
                      <Play className="w-6 h-6 fill-white ml-0.5" />
                    </motion.div>
                  </button>

                  {/* Top Left Duration */}
                  <div className="absolute top-3.5 left-3.5 flex items-center gap-1.5 pointer-events-none z-10">
                    <span className="text-[11px] font-mono font-semibold px-2.5 py-1 rounded-xl bg-slate-950/85 text-slate-200 border border-slate-700/70 backdrop-blur-md flex items-center gap-1">
                      <Clock className="w-3 h-3 text-cyan-400" />
                      {formatDuration(clip.duration)}
                    </span>
                  </div>

                  {/* Top Right Score */}
                  <div className="absolute top-3.5 right-3.5 pointer-events-none z-10">
                    <span className="text-[11px] font-mono font-bold px-2.5 py-1 rounded-xl bg-blue-600 text-white shadow-md border border-blue-400/30">
                      ★ {typeof clip.highlightScore === 'number' ? clip.highlightScore.toFixed(1) : '9.0'}
                    </span>
                  </div>
                </div>

                {/* Card Info & Actions */}
                <div className="p-6 space-y-4 flex-1 flex flex-col justify-between">
                  <div className="space-y-2">
                    <h3 className="text-sm font-bold text-white truncate">
                      {clip.title || `Viral Short #${index + 1}`}
                    </h3>
                    {clip.transcript && (
                      <p className="text-xs text-slate-400 line-clamp-2 italic leading-relaxed">
                        &ldquo;{clip.transcript}&rdquo;
                      </p>
                    )}
                    {clip.styleReason && (
                      <p className="text-[11px] font-mono text-neutral-400">
                        Auto pick: {clip.template.replace(/_/g, ' ')} + {clip.subtitleStyle.replace(/_/g, ' ')} ({clip.styleReason})
                      </p>
                    )}
                    {clip.campaign && (
                      <div className="space-y-1 rounded-xl border border-amber-400/30 bg-amber-500/10 p-2.5">
                        <p className="flex items-center gap-1.5 text-[11px] font-bold text-amber-200">
                          <Megaphone className="w-3 h-3 shrink-0" />
                          <span className="truncate">For {clip.campaign.title}</span>
                          {clip.campaign.url && (
                            <a href={clip.campaign.url} target="_blank" rel="noreferrer" className="ml-auto shrink-0 font-semibold underline hover:text-white" title="Submit your post link here after posting">
                              Submit
                            </a>
                          )}
                        </p>
                        {(clip.campaign.checks || []).map((ch) => (
                          <p key={ch.rule} className={`text-[11px] ${ch.ok === false ? 'text-rose-300' : ch.ok ? 'text-emerald-300' : 'text-slate-400'}`}>
                            {ch.ok === false ? '✕' : ch.ok ? '✓' : '•'} {ch.rule}
                            {ch.note ? <span className="text-slate-500"> ({ch.note})</span> : null}
                          </p>
                        ))}
                      </div>
                    )}
                    {clip.streamTime && (
                      <p className="text-[11px] font-mono text-neutral-400">
                        Chat spike at {clip.streamTime}
                        {clip.chatSpikeReason ? ` · ${clip.chatSpikeReason}` : ''}
                      </p>
                    )}
                    {clip.low_quality_warning && (
                      <div className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-300 text-[11px] font-medium">
                        <AlertCircle className="w-3.5 h-3.5 shrink-0 text-amber-400" />
                        <span>{clip.low_quality_warning}</span>
                      </div>
                    )}
                    <ReelPost clip={clip} />
                  </div>

                  <div className="space-y-3 pt-3 border-t border-slate-800">
                    <div className="flex items-center justify-between text-[11px] text-slate-400 font-mono">
                      <span className="flex items-center gap-1 capitalize">
                        <Layers className="w-3 h-3 text-cyan-400" />
                        {clip.template?.replace('_', ' ')}
                      </span>
                      <span className="flex items-center gap-1 text-slate-400">
                        <Coins className="w-3 h-3 text-amber-400" />
                        <strong className="text-amber-400">{tokensForClip}</strong> tokens
                      </span>
                    </div>

                    <div className="grid grid-cols-2 gap-2.5">
                      <motion.a
                        whileHover={{ y: -2 }}
                        whileTap={{ scale: 0.98 }}
                        href={clip.downloadUrl}
                        download
                        className="flex items-center justify-center gap-2 py-2.5 px-3 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold transition shadow-md cursor-pointer"
                      >
                        <Download className="w-3.5 h-3.5" />
                        <span>Download</span>
                      </motion.a>

                      <motion.button
                        whileHover={{ y: -2 }}
                        whileTap={{ scale: 0.98 }}
                        type="button"
                        onClick={() => handleCopyUrl(clip.id, clip.videoUrl)}
                        className="flex items-center justify-center gap-2 py-2.5 px-3 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-xl text-xs font-semibold transition border border-slate-700 cursor-pointer"
                      >
                        {isCopied ? (
                          <Check className="w-3.5 h-3.5 text-emerald-400" />
                        ) : (
                          <Copy className="w-3.5 h-3.5 text-cyan-400" />
                        )}
                        <span>{isCopied ? 'Copied!' : 'Copy Link'}</span>
                      </motion.button>
                    </div>

                    {onEditClip && (
                      <div className="grid grid-cols-2 gap-2">
                      <motion.button
                        whileHover={{ y: -2 }}
                        whileTap={{ scale: 0.98 }}
                        type="button"
                        onClick={() => onEditClip(clip, 'edit')}
                        title={
                          clip.editable === false
                            ? 'Made before editing existed: open to see why it cannot be edited'
                            : 'Change the layout, captions, colours, text, music or effects'
                        }
                        className="w-full flex items-center justify-center gap-2 py-2.5 px-3 bg-slate-800 hover:bg-slate-700 text-slate-100 rounded-xl text-xs font-bold transition border border-violet-500/40 cursor-pointer"
                      >
                        <Wand2 className="w-3.5 h-3.5 text-violet-400" />
                        <span>Edit / Trim</span>
                        {clip.editedAt && <span className="text-[10px] font-mono text-slate-400">· edited</span>}
                      </motion.button>
                      <motion.button
                        whileHover={{ y: -2 }}
                        whileTap={{ scale: 0.98 }}
                        type="button"
                        onClick={() => onEditClip(clip, 'studio')}
                        title="Open in the Studio: every layer apart (captions, texts, pictures, music, sounds, effects, crop)"
                        className="w-full flex items-center justify-center gap-2 py-2.5 px-3 bg-blue-500/15 hover:bg-blue-500/25 border border-blue-500/35 text-white rounded-xl text-xs font-semibold transition cursor-pointer"
                      >
                        <Clapperboard className="w-3.5 h-3.5" />
                        <span>Studio</span>
                      </motion.button>
                      </div>
                    )}

                    {onDeleteClip && (
                      <button
                        onClick={() => onDeleteClip(clip.id)}
                        className="w-full text-center text-[11px] text-slate-500 hover:text-rose-400 transition cursor-pointer pt-1 flex items-center justify-center gap-1"
                      >
                        <Trash2 className="w-3 h-3" />
                        <span>Delete Clip</span>
                      </button>
                    )}
                  </div>
                </div>
              </motion.div>
            );
          })}
        </AnimatePresence>
      </div>

      {/* Big player: the only <video> on the page, so it streams without waiting. No exit
          animation: closing removes it at once, so an unfinished fade can never leave an
          invisible full-screen layer over the page. */}
      {openClip && (
          <motion.div
            key="player"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.15 }}
            className="fixed inset-0 z-50 bg-black/85 backdrop-blur-sm flex items-center justify-center p-4"
            onClick={() => setOpenIndex(null)}
            role="dialog"
            aria-modal="true"
            aria-label={openClip.title || 'Clip player'}
          >
            <div className="relative flex items-center gap-3 md:gap-6" onClick={(e) => e.stopPropagation()}>
              <button
                type="button"
                onClick={() => setOpenIndex((i) => (i === null ? i : Math.max(0, i - 1)))}
                disabled={openIndex === 0}
                aria-label="Previous clip"
                className="hidden sm:flex w-11 h-11 rounded-xl bg-white/10 hover:bg-white/20 text-white items-center justify-center disabled:opacity-30 cursor-pointer"
              >
                <ChevronLeft className="w-6 h-6" />
              </button>
              <div className="flex flex-col items-center gap-3">
                <video
                  key={openClip.id}
                  src={openClip.videoUrl}
                  poster={posterUrl(openClip)}
                  controls
                  autoPlay
                  playsInline
                  preload="auto"
                  className="h-[min(88vh,1200px)] max-w-[92vw] aspect-[9/16] object-contain rounded-xl bg-black shadow-2xl"
                />
                <div className="flex items-center gap-3 max-w-[92vw]">
                  <span className="text-sm font-semibold text-white truncate">{openClip.title}</span>
                  <span className="text-[11px] font-mono text-slate-300">
                    {(openIndex ?? 0) + 1} / {clips.length}
                  </span>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setOpenIndex((i) => (i === null ? i : Math.min(clips.length - 1, i + 1)))}
                disabled={openIndex === clips.length - 1}
                aria-label="Next clip"
                className="hidden sm:flex w-11 h-11 rounded-xl bg-white/10 hover:bg-white/20 text-white items-center justify-center disabled:opacity-30 cursor-pointer"
              >
                <ChevronRight className="w-6 h-6" />
              </button>
              <button
                type="button"
                onClick={() => setOpenIndex(null)}
                aria-label="Close player"
                title="Close (Esc)"
                className="absolute -top-2 -right-2 sm:top-0 sm:right-0 w-10 h-10 rounded-xl bg-white/15 hover:bg-white/25 text-white flex items-center justify-center cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
          </motion.div>
      )}
    </div>
  );
}
