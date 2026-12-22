'use client';

import React, { useEffect, useState } from 'react';
import { Check, ChevronLeft, ChevronRight, Copy, Play, X } from 'lucide-react';
import type { ClipOutput } from '@/types';
import { useAgent } from './AgentContext';
import { Spinner, useDialog } from './ui';
import { MEDIA_HELP } from '@/lib/errors';

interface ClipGalleryProps {
  clips: ClipOutput[];
  onDeleteClip?: (id: string) => void;
  onEditClip?: (clip: ClipOutput, mode?: 'edit' | 'studio') => void;
  onCreateDraft?: (clip: ClipOutput) => void | Promise<void>;
}

const length = (sec: number) => `${Math.floor(sec / 60)}:${String(Math.round(sec % 60)).padStart(2, '0')}`;
const nameOf = (c: ClipOutput) => c.hookCaption || c.postTitle || c.title;

function CopyRow({ label, text }: { label: string; text: string }) {
  const { notify } = useAgent();
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setDone(true);
          window.setTimeout(() => setDone(false), 1500);
        } catch {
          notify('error', 'Could not copy', 'Select the text and press Ctrl+C.');
        }
      }}
      className="flex w-full cursor-pointer items-start justify-between gap-3 border-t border-slate-800 py-2.5 text-left first:border-t-0"
    >
      <span className="min-w-0">
        <span className="block text-xs text-slate-400">{label}</span>
        <span className="block break-words text-sm text-slate-100">{text}</span>
      </span>
      {done ? <Check aria-hidden className="mt-1 h-4 w-4 shrink-0 text-emerald-400" /> : <Copy aria-hidden className="mt-1 h-4 w-4 shrink-0 text-slate-400" />}
      <span className="sr-only">{done ? 'Copied' : 'Copy'}</span>
    </button>
  );
}

export default function ClipGallery({ clips, onDeleteClip, onEditClip, onCreateDraft }: ClipGalleryProps) {
  const { notify } = useAgent();
  const [openId, setOpenId] = useState<string | null>(null);
  const [drafting, setDrafting] = useState(false);
  const at = clips.findIndex((c) => c.id === openId);
  const open = at >= 0 ? clips[at] : null;
  const dialog = useDialog(Boolean(open), () => setOpenId(null));

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      // The video uses the arrow keys itself to jump around while it has focus.
      if ((e.target as HTMLElement)?.tagName === 'VIDEO') return;
      if (e.key === 'ArrowRight' && at < clips.length - 1) setOpenId(clips[at + 1].id);
      if (e.key === 'ArrowLeft' && at > 0) setOpenId(clips[at - 1].id);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, at, clips]);

  const act = (fn: () => void) => {
    setOpenId(null);
    fn();
  };

  return (
    <>
      <ul className="grid grid-cols-2 gap-x-4 gap-y-6 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
        {clips.map((c) => (
          <li key={c.id} className="min-w-0">
            <button
              type="button"
              onClick={() => setOpenId(c.id)}
              aria-label={`Open ${nameOf(c)}, ${length(c.duration)} long`}
              className="group relative block aspect-[9/16] w-full cursor-pointer overflow-hidden rounded-lg bg-slate-800"
            >
              {/* eslint-disable-next-line @next/next/no-img-element -- served by the local backend */}
              <img src={c.videoUrl.replace('/stream', '/poster')} alt="" loading="lazy" className="h-full w-full object-cover" />
              <span aria-hidden className="absolute bottom-2 left-2 flex h-9 w-9 items-center justify-center rounded-md bg-[var(--sign)] text-[var(--sign-ink)]">
                <Play className="h-4 w-4" fill="currentColor" />
              </span>
              <span aria-hidden className="absolute bottom-2 right-2 rounded-md bg-black/75 px-1.5 py-0.5 text-xs font-semibold tabular-nums text-[#fff]">
                {length(c.duration)}
              </span>
            </button>
            <p className="mt-2 line-clamp-2 text-sm font-semibold text-slate-100" title={nameOf(c)}>{nameOf(c)}</p>
            {(c.chatSpikeReason || c.campaign || c.low_quality_warning) && (
              <p className="line-clamp-1 text-xs text-slate-400">
                {c.low_quality_warning ? 'Low video quality' : c.campaign ? `Campaign: ${c.campaign.title}` : c.chatSpikeReason}
              </p>
            )}
            <div className="mt-2 flex flex-wrap gap-1.5">
              {onEditClip && (
                <button type="button" aria-label={`Edit ${nameOf(c)}`} onClick={() => onEditClip(c, 'edit')} className="btn btn-sm btn-line">Edit</button>
              )}
              {onCreateDraft && (
                <button type="button" aria-label={`Prepare a post for ${nameOf(c)}`} onClick={() => void onCreateDraft(c)} className="btn btn-sm btn-bare">Post</button>
              )}
            </div>
          </li>
        ))}
      </ul>

      {open && (
        <div onClick={() => setOpenId(null)} className="fixed inset-0 z-[85] flex items-center justify-center overflow-y-auto bg-black/80 p-3 sm:p-6">
          <div
            ref={dialog}
            role="dialog"
            aria-modal="true"
            aria-label={nameOf(open)}
            onClick={(e) => e.stopPropagation()}
            className="panel m-auto grid w-full max-w-4xl overflow-hidden rounded-xl border md:grid-cols-[auto_minmax(0,1fr)]"
          >
            <video key={open.id} src={open.videoUrl} onError={() => notify('error', 'This video could not be played', MEDIA_HELP)} controls autoPlay playsInline className="mx-auto aspect-[9/16] max-h-[55vh] bg-black md:max-h-[88vh]" />
            <div className="flex max-h-[88vh] min-w-0 flex-col overflow-y-auto p-5">
              <div className="flex items-start justify-between gap-3">
                <h2 className="sign-type min-w-0 break-words text-xl text-slate-50">{nameOf(open)}</h2>
                <button type="button" onClick={() => setOpenId(null)} aria-label="Close" className="btn btn-sm btn-bare w-9 shrink-0 px-0">
                  <X aria-hidden className="h-5 w-5" />
                </button>
              </div>
              {open.styleReason && (
                <details className="mt-2 text-sm text-slate-400">
                  <summary className="cursor-pointer font-semibold text-slate-300">Why it looks like this</summary>
                  <p className="mt-1">{open.styleReason}</p>
                </details>
              )}
              {open.low_quality_warning && <p className="mt-3 rounded-lg bg-amber-500/10 px-3 py-2 text-sm text-slate-200">{open.low_quality_warning}</p>}

              <div className="mt-5 flex flex-wrap gap-2">
                {onCreateDraft && (
                  <button
                    type="button"
                    disabled={drafting}
                    onClick={async () => {
                      setDrafting(true);
                      await onCreateDraft(open);
                      setDrafting(false);
                    }}
                    className="btn btn-main"
                  >
                    {drafting && <Spinner />} Prepare a post
                  </button>
                )}
                {onEditClip && (
                  <>
                    <button type="button" onClick={() => act(() => onEditClip(open, 'edit'))} className="btn btn-line">Edit</button>
                    <button type="button" onClick={() => act(() => onEditClip(open, 'studio'))} className="btn btn-line">Open in Studio</button>
                  </>
                )}
                <a href={open.downloadUrl} download className="btn btn-line">Download</a>
                {onDeleteClip && (
                  <button type="button" onClick={() => act(() => onDeleteClip(open.id))} className="btn btn-bare hover:text-rose-400!">Delete</button>
                )}
              </div>

              <div className="mt-5">
                {open.hookCaption && <CopyRow label="Hook on the clip" text={open.hookCaption} />}
                {(open.altHooks || []).map((h) => <CopyRow key={h} label="Another hook" text={h} />)}
                {open.postTitle && <CopyRow label="Title" text={open.postTitle} />}
                {open.hashtags?.length ? <CopyRow label="Hashtags" text={open.hashtags.join(' ')} /> : null}
                {open.transcript && <CopyRow label="What is said" text={open.transcript} />}
              </div>

              <div className="mt-auto flex items-center justify-between gap-2 pt-5">
                <button type="button" disabled={at <= 0} onClick={() => setOpenId(clips[at - 1].id)} className="btn btn-sm btn-line">
                  <ChevronLeft aria-hidden className="h-4 w-4" /> Previous
                </button>
                <span className="text-xs tabular-nums text-slate-400">{at + 1} of {clips.length}</span>
                <button type="button" disabled={at >= clips.length - 1} onClick={() => setOpenId(clips[at + 1].id)} className="btn btn-sm btn-line">
                  Next <ChevronRight aria-hidden className="h-4 w-4" />
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
