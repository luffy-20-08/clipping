'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Clock, ImagePlus, Loader2, Star, X, AlertCircle } from 'lucide-react';
import { uploadMomentScreenshot } from '@/lib/api';

/** A screenshot of a moment the user wants clipped. The backend finds it in the video. */
export interface MomentShot {
  key: string;
  name: string;
  previewUrl: string;
  screenshotId?: string;
  status: 'uploading' | 'ready' | 'error';
  error?: string;
  time: string;
  note: string;
}

export interface MomentsValue {
  text: string;
  shots: MomentShot[];
  onlyMine: boolean;
}

export const EMPTY_MOMENTS: MomentsValue = { text: '', shots: [], onlyMine: false };

const TIME_RE = /^(\d{1,2}:)?\d{1,2}:\d{2}$|^\d+(\.\d+)?$/;

/** What gets sent to /api/process (undefined fields when nothing was given). */
export function momentsPayload(v: MomentsValue) {
  const shots = v.shots
    .filter((s) => s.status === 'ready' && s.screenshotId)
    .map((s) => ({ screenshot_id: s.screenshotId, time: s.time.trim() || undefined, note: s.note.trim() || undefined }));
  const text = v.text.trim();
  const any = Boolean(text) || shots.length > 0;
  return {
    moments_text: text || undefined,
    moment_screenshots: shots.length ? shots : undefined,
    only_my_moments: any ? v.onlyMine : undefined,
  };
}

export function momentsCount(v: MomentsValue): number {
  return v.text.split('\n').filter((l) => l.trim().length > 2).length + v.shots.filter((s) => s.status === 'ready').length;
}

interface Props {
  value: MomentsValue;
  onChange: (updater: (v: MomentsValue) => MomentsValue) => void;
  isLink: boolean;
}

export default function MomentsInput({ value, onChange, isLink }: Props) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [open, setOpen] = useState(momentsCount(value) > 0);
  const count = momentsCount(value);
  const uploading = value.shots.some((s) => s.status === 'uploading');

  // Object URLs are revoked when a shot is removed; revoke the rest on unmount.
  const shotsRef = useRef(value.shots);
  useEffect(() => {
    shotsRef.current = value.shots;
  }, [value.shots]);
  useEffect(() => () => shotsRef.current.forEach((s) => URL.revokeObjectURL(s.previewUrl)), []);

  const patchShot = (key: string, patch: Partial<MomentShot>) =>
    onChange((v) => ({ ...v, shots: v.shots.map((s) => (s.key === key ? { ...s, ...patch } : s)) }));

  const addFiles = (files: FileList | File[]) => {
    const images = Array.from(files).filter((f) => f.type.startsWith('image/') || /\.(png|jpe?g|webp|bmp)$/i.test(f.name));
    if (!images.length) return;
    setOpen(true);
    const fresh: MomentShot[] = images.slice(0, 20).map((f, i) => ({
      key: `${Date.now()}_${i}_${Math.random().toString(36).slice(2, 7)}`,
      name: f.name || 'Pasted screenshot',
      previewUrl: URL.createObjectURL(f),
      status: 'uploading',
      time: '',
      note: '',
    }));
    onChange((v) => ({ ...v, shots: [...v.shots, ...fresh] }));
    fresh.forEach((shot, i) => {
      uploadMomentScreenshot(images[i])
        .then((r) => patchShot(shot.key, { status: 'ready', screenshotId: r.fileId }))
        .catch((e: unknown) => patchShot(shot.key, { status: 'error', error: e instanceof Error ? e.message : 'Upload failed' }));
    });
  };

  const removeShot = (key: string) =>
    onChange((v) => {
      const gone = v.shots.find((s) => s.key === key);
      if (gone) URL.revokeObjectURL(gone.previewUrl);
      return { ...v, shots: v.shots.filter((s) => s.key !== key) };
    });

  return (
    <div
      className="p-5 bg-slate-950/70 border border-slate-800 rounded-xl space-y-4"
      onPaste={(e) => {
        const files = Array.from(e.clipboardData.files || []);
        if (files.some((f) => f.type.startsWith('image/'))) {
          e.preventDefault();
          addFiles(files);
        }
      }}
    >
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center justify-between gap-3 text-left cursor-pointer"
        title="Tell it where the good parts are. Each moment becomes a clip, before any automatic picks."
      >
        <span className="min-w-0 flex items-start gap-2.5">
          <Star className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
          <span className="min-w-0">
            <span className="block text-xs font-semibold text-white">
              Clip-worthy moments <span className="text-slate-500 font-normal">(optional)</span>
            </span>
            <span className="block text-[11px] text-slate-400">
              {count > 0
                ? `${count} moment${count === 1 ? '' : 's'} added. Each one becomes a clip.`
                : 'Type times or add screenshots of the parts you want clipped.'}
            </span>
          </span>
        </span>
        <span className="text-[11px] font-semibold text-blue-400 shrink-0">{open ? 'Hide' : count > 0 ? 'Edit' : 'Add'}</span>
      </button>

      {open && (
        <div className="space-y-4">
          <label className="space-y-1.5 block">
            <span className="text-[11px] font-semibold text-slate-300 flex items-center gap-1.5">
              <Clock className="w-3.5 h-3.5 text-violet-400" /> Times, one per line
            </span>
            <textarea
              value={value.text}
              onChange={(e) => onChange((v) => ({ ...v, text: e.target.value }))}
              rows={4}
              placeholder={'1:02:30 he crashes the car\n12:00-12:45 the whole chase\nthe part where he finds Miami'}
              title="A time (h:mm:ss or m:ss) clips around that moment with some build-up. A range (12:00-12:45) is clipped exactly. Words without a time are searched in what is said."
              className="w-full bg-slate-950/80 border border-slate-800 focus:border-violet-500 focus:ring-1 focus:ring-violet-500 rounded-xl px-3.5 py-2.5 text-[11px] font-mono text-white placeholder:text-slate-500 transition resize-y"
            />
            <span className="block text-[11px] text-slate-500">
              A time clips around it, a range clips exactly, and words with no time are looked up in what is said.
            </span>
          </label>

          <div className="space-y-2">
            <div
              onClick={() => fileRef.current?.click()}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                if (e.dataTransfer.files?.length) addFiles(e.dataTransfer.files);
              }}
              className={`rounded-xl p-5 text-center cursor-pointer transition border-2 border-dashed ${
                dragging ? 'border-emerald-500 bg-emerald-500/10' : 'border-slate-700 hover:border-blue-500 bg-slate-900/50'
              }`}
              title="Screenshots of the video (full screen or the YouTube/Twitch page). The frame is found in the video; if the player time is visible, an AI provider can read it too."
            >
              <input
                ref={fileRef}
                type="file"
                accept="image/png,image/jpeg,image/webp,image/bmp"
                multiple
                className="hidden"
                onChange={(e) => {
                  if (e.target.files?.length) addFiles(e.target.files);
                  e.target.value = '';
                }}
              />
              <ImagePlus className="w-5 h-5 text-blue-400 mx-auto mb-1.5" />
              <p className="text-xs font-semibold text-white">Add screenshots of moments</p>
              <p className="text-[11px] text-slate-400 mt-0.5">Drop, click to pick, or paste with Ctrl+V. Each one is found in the video.</p>
            </div>

            {value.shots.length > 0 && (
              <ul className="space-y-2">
                {value.shots.map((s, i) => {
                  const badTime = s.time.trim() !== '' && !TIME_RE.test(s.time.trim());
                  return (
                    <li key={s.key} className="flex gap-3 p-3 bg-slate-900 border border-slate-800 rounded-xl">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={s.previewUrl} alt={`Screenshot ${i + 1}`} className="w-24 h-14 object-cover rounded-xl shrink-0 bg-slate-800" />
                      <div className="min-w-0 flex-1 space-y-1.5">
                        <div className="flex items-center gap-2 text-[11px]">
                          <span className="font-semibold text-white truncate">Screenshot {i + 1}</span>
                          {s.status === 'uploading' && (
                            <span className="flex items-center gap-1 text-slate-400">
                              <Loader2 className="w-3 h-3 animate-spin" /> Uploading
                            </span>
                          )}
                          {s.status === 'error' && (
                            <span className="flex items-center gap-1 text-rose-400 truncate" title={s.error}>
                              <AlertCircle className="w-3 h-3 shrink-0" /> {s.error}
                            </span>
                          )}
                        </div>
                        <div className="flex gap-2">
                          <input
                            type="text"
                            inputMode="numeric"
                            value={s.time}
                            onChange={(e) => patchShot(s.key, { time: e.target.value })}
                            placeholder="time (optional)"
                            title="Roughly when it happens (h:mm:ss). Makes finding it faster and surer, and is used if the frame can't be found."
                            className={`w-32 bg-slate-950/80 border rounded-xl px-2.5 py-1.5 text-[11px] font-mono text-white placeholder:text-slate-500 ${
                              badTime ? 'border-rose-500' : 'border-slate-800 focus:border-blue-500'
                            }`}
                          />
                          <input
                            type="text"
                            value={s.note}
                            onChange={(e) => patchShot(s.key, { note: e.target.value })}
                            placeholder="what happens (optional)"
                            maxLength={120}
                            className="min-w-0 flex-1 bg-slate-950/80 border border-slate-800 focus:border-blue-500 rounded-xl px-2.5 py-1.5 text-[11px] text-white placeholder:text-slate-500"
                          />
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => removeShot(s.key)}
                        className="p-1.5 h-fit text-slate-400 hover:text-white hover:bg-slate-800 rounded-xl transition cursor-pointer"
                        title="Remove this screenshot"
                      >
                        <X className="w-4 h-4" />
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
            {uploading && <p className="text-[11px] text-slate-400">Wait for the screenshots to finish uploading before you start.</p>}
            {isLink && value.shots.length > 0 && (
              <p className="text-[11px] text-slate-500">
                For a link, a small low-quality copy of the video is downloaded to find the screenshots. Adding the time makes it much faster.
              </p>
            )}
          </div>

          <button
            type="button"
            onClick={() => onChange((v) => ({ ...v, onlyMine: !v.onlyMine }))}
            className="w-full flex items-center justify-between gap-3 p-3.5 rounded-xl bg-slate-900 border border-slate-800 hover:border-slate-700 text-left cursor-pointer transition"
            title="Off: your moments come first and automatic highlights fill up to the clip count. On: only your moments are clipped."
          >
            <span className="min-w-0">
              <span className="block text-xs font-semibold text-white">Only clip my moments</span>
              <span className="block text-[11px] text-slate-400">
                {value.onlyMine ? 'No automatic picks.' : 'Automatic highlights fill the rest of the clip count.'}
              </span>
            </span>
            <span className={`relative w-10 h-6 rounded-xl transition shrink-0 ${value.onlyMine ? 'bg-blue-600' : 'bg-slate-700'}`}>
              <span className={`absolute top-1 w-4 h-4 rounded-xl bg-white shadow transition-all ${value.onlyMine ? 'left-5' : 'left-1'}`} />
            </span>
          </button>
          {isLink && <p className="text-[11px] text-slate-500">Not used for streams that are live right now; those are clipped from chat and reactions.</p>}
        </div>
      )}
    </div>
  );
}
