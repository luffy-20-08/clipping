'use client';

import React, { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  Check,
  Copy,
  Download,
  Hash,
  ImagePlus,
  Loader2,
  RefreshCw,
  Sparkles,
  Type,
  UploadCloud,
  Wand2,
  X,
} from 'lucide-react';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';

interface Thumb {
  name: string;
  style: string;
  label: string;
  text: string;
  time: number;
  width: number;
  height: number;
  url: string;
}

interface Pack {
  pack_id: string;
  status: 'working' | 'done' | 'failed';
  progress: number;
  stage: string;
  source_name: string;
  orientation: 'vertical' | 'landscape' | null;
  thumbnails: Thumb[];
  titles: string[];
  description: string;
  hashtags: string[];
  writer: string;
  error: string | null;
}

interface ThumbnailStudioProps {
  /** AI chosen in Settings; Gemini with a key writes the titles, otherwise Ollama or the built-in writer. */
  aiProvider: string;
  apiKey: string;
  onOpenSettings: () => void;
  notify: (type: 'success' | 'error' | 'info', title: string, message?: string) => void;
}

const STEPS = [
  { at: 10, label: 'Upload the clip' },
  { at: 45, label: 'Listen to what is said' },
  { at: 60, label: 'Pick the most eye-catching frames' },
  { at: 72, label: 'Write titles and a caption' },
  { at: 100, label: 'Design the thumbnails' },
];

function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 1400);
        } catch {
          // clipboard blocked: nothing to do
        }
      }}
      className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-xs font-semibold bg-slate-800/80 hover:bg-slate-700 text-slate-200 transition cursor-pointer shrink-0"
    >
      <AnimatePresence mode="wait" initial={false}>
        <motion.span
          key={done ? 'done' : 'copy'}
          initial={{ scale: 0.5, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          exit={{ scale: 0.5, opacity: 0 }}
          transition={{ duration: 0.15 }}
          className="inline-flex"
        >
          {done ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
        </motion.span>
      </AnimatePresence>
      {done ? 'Copied' : label}
    </button>
  );
}

export default function ThumbnailStudio({ aiProvider, apiKey, onOpenSettings, notify }: ThumbnailStudioProps) {
  const [file, setFile] = useState<File | null>(null);
  const [context, setContext] = useState('');
  const [dragging, setDragging] = useState(false);
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [pack, setPack] = useState<Pack | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [redoing, setRedoing] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const pollRef = useRef<number | null>(null);

  const busy = uploadPct !== null || pack?.status === 'working';

  useEffect(() => () => {
    if (pollRef.current) window.clearInterval(pollRef.current);
  }, []);

  const poll = (packId: string) => {
    if (pollRef.current) window.clearInterval(pollRef.current);
    pollRef.current = window.setInterval(async () => {
      try {
        const res = await fetch(`${API}/api/thumbnails/${packId}`);
        if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `HTTP ${res.status}`);
        const data: Pack = await res.json();
        setPack(data);
        if (data.status !== 'working') {
          if (pollRef.current) window.clearInterval(pollRef.current);
          if (data.status === 'done') notify('success', 'Thumbnails ready', 'Pick your favourite and grab a title.');
          else setError(data.error || 'Could not make thumbnails for this clip.');
        }
      } catch (e) {
        if (pollRef.current) window.clearInterval(pollRef.current);
        setError(
          e instanceof Error && e.message.includes('fetch')
            ? 'Lost the connection to the backend. Is it still running?'
            : e instanceof Error
            ? e.message
            : String(e)
        );
      }
    }, 1200);
  };

  const pickFile = (f: File | undefined | null) => {
    if (!f) return;
    if (!f.type.startsWith('video/') && !/\.(mp4|mov|mkv|webm|avi|m4v|flv|wmv)$/i.test(f.name)) {
      setError(`"${f.name}" is not a video. Use an MP4, MOV, MKV or WEBM clip.`);
      return;
    }
    setError(null);
    setFile(f);
  };

  const start = () => {
    if (!file || busy) return;
    setError(null);
    setPack(null);
    setEdits({});
    setUploadPct(0);
    const form = new FormData();
    form.append('file', file);
    form.append('context', context);
    if (aiProvider !== 'local') form.append('ai_provider', aiProvider);
    if (aiProvider !== 'local' && apiKey) form.append('api_key', apiKey);
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${API}/api/thumbnails`);
    xhr.upload.onprogress = (e) => e.lengthComputable && setUploadPct(Math.round((e.loaded / e.total) * 100));
    xhr.onload = () => {
      setUploadPct(null);
      try {
        const data = JSON.parse(xhr.responseText);
        if (xhr.status >= 300) throw new Error(data.detail || `HTTP ${xhr.status}`);
        setPack({
          pack_id: data.pack_id,
          status: 'working',
          progress: 10,
          stage: 'Listening to the clip...',
          source_name: file.name,
          orientation: null,
          thumbnails: [],
          titles: [],
          description: '',
          hashtags: [],
          writer: '',
          error: null,
        });
        poll(data.pack_id);
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      }
    };
    xhr.onerror = () => {
      setUploadPct(null);
      setError('Could not reach the backend. Start it with: cd backend; .\\venv\\Scripts\\python.exe run.py');
    };
    xhr.send(form);
  };

  const redo = async (t: Thumb) => {
    if (!pack) return;
    const text = (edits[t.name] ?? t.text).trim();
    setRedoing(t.name);
    try {
      const res = await fetch(`${API}/api/thumbnails/${pack.pack_id}/redo`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: t.name, text }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setPack((p) => (p ? { ...p, thumbnails: p.thumbnails.map((x) => (x.name === t.name ? data : x)) } : p));
      setEdits((e) => {
        const next = { ...e };
        delete next[t.name];
        return next;
      });
    } catch (e) {
      notify('error', 'Could not redo the thumbnail', e instanceof Error ? e.message : String(e));
    } finally {
      setRedoing(null);
    }
  };

  const reset = () => {
    if (pollRef.current) window.clearInterval(pollRef.current);
    setFile(null);
    setPack(null);
    setEdits({});
    setError(null);
    setContext('');
  };

  const progress = uploadPct !== null ? Math.max(2, uploadPct * 0.1) : pack?.progress ?? 0;
  const vertical = pack?.orientation !== 'landscape';
  const builtIn = pack?.writer === 'built-in writer';

  return (
    <div className="space-y-8">
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="space-y-1">
          <h2 className="text-2xl sign-type text-white flex items-center gap-2">
            <Wand2 className="w-6 h-6 text-slate-300" />
            Thumbnail <span className="text-fresh">Maker</span>
          </h2>
          <p className="text-sm text-slate-400 max-w-2xl">
            Drop in any clip. You get three click-worthy thumbnails made from its best moments, plus title ideas, a
            caption and hashtags ready to paste.
          </p>
        </div>
        {(pack || file) && !busy && (
          <button
            type="button"
            onClick={reset}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-100 text-xs font-semibold transition cursor-pointer shrink-0"
          >
            <ImagePlus className="w-4 h-4" />
            New clip
          </button>
        )}
      </div>

      {/* Upload */}
      {!pack && (
        <motion.div
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          className="bg-slate-900 border border-slate-800 rounded-xl p-6 md:p-8 space-y-6"
        >
          <div
            role="button"
            tabIndex={0}
            onClick={() => !busy && inputRef.current?.click()}
            onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && inputRef.current?.click()}
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              pickFile(e.dataTransfer.files?.[0]);
            }}
            className={`rounded-xl border-2 border-dashed p-12 text-center cursor-pointer transition-all duration-200 ${
              dragging
                ? 'border-[var(--sign)] bg-[var(--sign)]/15 scale-[1.01]'
                : file
                ? 'border-cyan-500/50 bg-cyan-500/5'
                : 'border-slate-700 hover:border-[var(--sign)] hover:bg-slate-800/40'
            }`}
          >
            <input
              ref={inputRef}
              type="file"
              accept="video/*,.mkv,.flv,.wmv"
              className="hidden"
              onChange={(e) => pickFile(e.target.files?.[0])}
            />
            <motion.div
              animate={dragging ? { y: -6, scale: 1.08 } : { y: 0, scale: 1 }}
              className="mx-auto w-14 h-14 rounded-xl bg-blue-600 flex items-center justify-center shadow-lg"
            >
              <UploadCloud className="w-7 h-7 text-white" />
            </motion.div>
            <p className="mt-4 text-sm font-bold text-white">
              {file ? file.name : 'Drop your clip here or click to choose'}
            </p>
            <p className="text-xs text-slate-400 mt-1">
              {file
                ? `${(file.size / 1024 / 1024).toFixed(1)} MB · click to pick a different clip`
                : 'MP4, MOV, MKV or WEBM. Vertical clips get 1080×1920 thumbnails, wide videos 1280×720.'}
            </p>
          </div>

          <label className="block space-y-2">
            <span className="text-xs font-bold text-slate-200 flex items-center gap-1.5">
              <Type className="w-4 h-4 text-slate-300" />
              What happens in it? <span className="font-normal text-slate-500">(optional, makes the titles better)</span>
            </span>
            <input
              value={context}
              onChange={(e) => setContext(e.target.value)}
              maxLength={300}
              placeholder="e.g. Valorant clutch 1v4 with a knife, streamer goes crazy"
              className="w-full bg-slate-950/70 border border-slate-800 rounded-xl px-4 py-3 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-[var(--sign)]"
            />
          </label>

          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <p className="text-xs text-slate-400 flex items-center gap-1.5">
              <Sparkles className="w-3.5 h-3.5 text-slate-300" />
              {aiProvider === 'gemini' && apiKey
                ? 'Titles are written by Gemini with your key.'
                : 'Titles are written by Ollama if it is running, otherwise by the built-in writer.'}
            </p>
            <button
              type="button"
              onClick={start}
              disabled={!file || busy}
              className="relative overflow-hidden inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-sm font-bold shadow-lg disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer transition"
            >
              {file && !busy && (
                <span className="pointer-events-none absolute inset-0 -translate-x-full animate-shimmer hidden" />
              )}
              {busy ? <Loader2 className="relative w-4 h-4 animate-spin" /> : <Wand2 className="relative w-4 h-4" />}
              <span className="relative">{uploadPct !== null ? `Uploading ${uploadPct}%` : 'Make thumbnails'}</span>
            </button>
          </div>
        </motion.div>
      )}

      {error && (
        <div className="flex items-start justify-between gap-4 bg-rose-500/10 border border-rose-500/30 rounded-xl p-4 text-xs text-rose-300">
          <span>{error}</span>
          <button type="button" onClick={() => setError(null)} className="cursor-pointer">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Progress */}
      {pack && pack.status === 'working' && (
        <motion.div
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-5"
        >
          <div className="flex items-center justify-between text-xs">
            <span className="font-bold text-white truncate">{pack.source_name}</span>
            <span className="font-mono text-cyan-400 font-bold">{Math.round(progress)}%</span>
          </div>
          <div className="h-2.5 bg-slate-950/80 rounded-xl overflow-hidden">
            <motion.div
              className="relative h-full rounded-xl bg-blue-600 overflow-hidden"
              initial={false}
              animate={{ width: `${Math.max(3, progress)}%` }}
              transition={{ type: 'spring', stiffness: 60, damping: 20 }}
            >
              <span className="absolute inset-0 hidden animate-shimmer" />
            </motion.div>
          </div>
          <div className="grid sm:grid-cols-5 gap-3">
            {STEPS.map((s, i) => {
              const done = progress >= s.at;
              const active = !done && (i === 0 || progress >= STEPS[i - 1].at);
              return (
                <div
                  key={s.label}
                  className={`flex items-center gap-2 p-3 rounded-xl border text-xs font-semibold transition-colors ${
                    done
                      ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                      : active
                      ? 'border-[var(--sign)] bg-[var(--sign)]/15 text-slate-100'
                      : 'border-slate-800 text-slate-500'
                  }`}
                >
                  {done ? (
                    <Check className="w-3.5 h-3.5 shrink-0" />
                  ) : active ? (
                    <Loader2 className="w-3.5 h-3.5 shrink-0 animate-spin" />
                  ) : (
                    <span className="w-3.5 h-3.5 shrink-0 rounded-xl border border-slate-600" />
                  )}
                  {s.label}
                </div>
              );
            })}
          </div>
        </motion.div>
      )}

      {/* Results */}
      {pack && pack.thumbnails.length > 0 && (
        <div className="space-y-6">
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-base sign-type text-white">Thumbnails</h3>
              <span className="text-xs text-slate-400">Change the words and press Redo to try your own.</span>
            </div>
            <div className={`grid gap-6 ${vertical ? 'grid-cols-1 sm:grid-cols-2 lg:grid-cols-3' : 'grid-cols-1 lg:grid-cols-2'}`}>
              <AnimatePresence>
                {pack.thumbnails.map((t, i) => (
                  <motion.div
                    key={t.style}
                    initial={{ opacity: 0, y: 16, scale: 0.97 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    transition={{ delay: i * 0.08, duration: 0.3 }}
                    className="lift bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3"
                  >
                    <div
                      className="relative overflow-hidden rounded-xl bg-black"
                      style={{ aspectRatio: `${t.width} / ${t.height}` }}
                    >
                      <AnimatePresence mode="popLayout" initial={false}>
                        <motion.img
                          key={t.url}
                          src={`${API}${t.url}`}
                          alt={`${t.label} thumbnail: ${t.text}`}
                          initial={{ opacity: 0, scale: 1.04 }}
                          animate={{ opacity: 1, scale: 1 }}
                          exit={{ opacity: 0 }}
                          transition={{ duration: 0.35 }}
                          className="absolute inset-0 w-full h-full object-cover"
                        />
                      </AnimatePresence>
                      {redoing === t.name && (
                        <div className="absolute inset-0 bg-black/50 flex items-center justify-center">
                          <Loader2 className="w-8 h-8 text-white animate-spin" />
                        </div>
                      )}
                      <span className="absolute top-2 left-2 px-2.5 py-1 rounded-xl bg-black/70 text-white text-xs font-bold">
                        {t.label}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <input
                        value={edits[t.name] ?? t.text}
                        onChange={(e) => setEdits((x) => ({ ...x, [t.name]: e.target.value.toUpperCase() }))}
                        onKeyDown={(e) => e.key === 'Enter' && void redo(t)}
                        maxLength={40}
                        aria-label={`Words on the ${t.label} thumbnail`}
                        className="flex-1 min-w-0 bg-slate-950/70 border border-slate-800 rounded-xl px-3 py-2 text-xs font-bold text-slate-100 focus:outline-none focus:ring-2 focus:ring-[var(--sign)]"
                      />
                      <button
                        type="button"
                        onClick={() => void redo(t)}
                        disabled={redoing !== null}
                        title="Redraw with these words"
                        className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-100 text-xs font-semibold transition cursor-pointer disabled:opacity-50"
                      >
                        <RefreshCw className={`w-3.5 h-3.5 ${redoing === t.name ? 'animate-spin' : ''}`} />
                        Redo
                      </button>
                      <a
                        href={`${API}${t.url}?download=1`}
                        title="Download this thumbnail"
                        className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold transition"
                      >
                        <Download className="w-3.5 h-3.5" />
                      </a>
                    </div>
                  </motion.div>
                ))}
              </AnimatePresence>
            </div>
          </div>

          {pack.titles.length > 0 && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-4">
                <div className="flex items-center justify-between gap-3">
                  <h3 className="text-base sign-type text-white flex items-center gap-2">
                    <Sparkles className="w-4 h-4 text-slate-300" />
                    Title ideas
                  </h3>
                  <span className="text-xs font-mono text-slate-400">by {pack.writer}</span>
                </div>
                <div className="space-y-2">
                  {pack.titles.map((title, i) => (
                    <motion.div
                      key={title}
                      initial={{ opacity: 0, x: -8 }}
                      animate={{ opacity: 1, x: 0 }}
                      transition={{ delay: 0.1 + i * 0.05 }}
                      className="flex items-center justify-between gap-3 p-3 rounded-xl bg-slate-950/50 border border-slate-800"
                    >
                      <span className="text-sm text-slate-100">{title}</span>
                      <CopyButton text={title} />
                    </motion.div>
                  ))}
                </div>
                {builtIn && (
                  <p className="text-xs text-slate-400">
                    Want AI-written titles?{' '}
                    <button type="button" onClick={onOpenSettings} className="text-slate-300 hover:text-slate-300 font-semibold cursor-pointer">
                      Add a Gemini key in Settings
                    </button>{' '}
                    or run Ollama, then make thumbnails again.
                  </p>
                )}
              </div>

              <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-4">
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-3">
                    <h3 className="text-base sign-type text-white">Caption</h3>
                    <CopyButton text={pack.description} />
                  </div>
                  <p className="whitespace-pre-line text-sm text-slate-200 bg-slate-950/50 border border-slate-800 rounded-xl p-3">
                    {pack.description}
                  </p>
                </div>
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-3">
                    <h3 className="text-base sign-type text-white flex items-center gap-1.5">
                      <Hash className="w-4 h-4 text-cyan-400" />
                      Hashtags
                    </h3>
                    <CopyButton text={pack.hashtags.join(' ')} label="Copy all" />
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {pack.hashtags.map((h) => (
                      <span
                        key={h}
                        className="px-2.5 py-1 rounded-xl bg-cyan-500/10 border border-cyan-500/25 text-cyan-300 text-xs font-semibold"
                      >
                        {h}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
