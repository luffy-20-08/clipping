'use client';

import React, { useMemo, useState } from 'react';
import { FileText, FolderOpen, PlusCircle, RefreshCw, Search, Trash2, X } from 'lucide-react';
import OutputGallery from '@/components/OutputGallery';
import type { ClipOutput } from '@/types';
import { BACKEND_URL } from './constants';

interface LibraryViewProps {
  clips: ClipOutput[];
  libraryFolder: string;
  onOpenFolder: () => void;
  onNewClips: () => void;
  onDeleteClip: (id: string) => void;
  onEditClip: (clip: ClipOutput, mode?: 'edit' | 'studio') => void;
  deleteAllStep: 0 | 1 | 2;
  setDeleteAllStep: (step: 0 | 1 | 2) => void;
  deletingAll: boolean;
  onConfirmDeleteAll: () => void;
}

export default function LibraryView({
  clips,
  libraryFolder,
  onOpenFolder,
  onNewClips,
  onDeleteClip,
  onEditClip,
  deleteAllStep,
  setDeleteAllStep,
  deletingAll,
  onConfirmDeleteAll,
}: LibraryViewProps) {
  const [query, setQuery] = useState('');

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return clips;
    return clips.filter(
      (c) =>
        (c.title || '').toLowerCase().includes(q) ||
        (c.transcript || '').toLowerCase().includes(q) ||
        (c.template || '').toLowerCase().includes(q)
    );
  }, [clips, query]);

  return (
    <div className="space-y-6">
      {/* Studio Toolbar */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4">
        <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-4">
          <div className="space-y-1 min-w-0">
            <h2 className="text-lg font-bold text-white">Clip Library</h2>
            <p className="text-xs text-slate-400">
              Every rendered short stays safely on your disk until you choose to delete it.
            </p>
            {libraryFolder && (
              <p className="text-[11px] font-mono text-slate-500 truncate">
                {clips.length} clip{clips.length === 1 ? '' : 's'} · {libraryFolder}
              </p>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={onOpenFolder}
              className="px-3.5 py-2 rounded-lg border border-slate-800 bg-slate-950 hover:bg-slate-800 text-slate-200 text-xs font-semibold cursor-pointer flex items-center gap-1.5"
            >
              <FolderOpen className="w-3.5 h-3.5" />
              <span>Open Folder</span>
            </button>

            {clips.length > 0 && (
              <a
                href={`${BACKEND_URL}/api/library/export.csv`}
                download="clip_post_log.csv"
                className="px-3.5 py-2 rounded-lg border border-slate-800 bg-slate-950 hover:bg-slate-800 text-slate-200 text-xs font-semibold cursor-pointer flex items-center gap-1.5"
              >
                <FileText className="w-3.5 h-3.5" />
                <span>Export CSV</span>
              </a>
            )}

            {clips.length > 0 && (
              <button
                type="button"
                onClick={() => setDeleteAllStep(1)}
                className="px-3.5 py-2 rounded-lg border border-rose-500/35 bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 text-xs font-semibold cursor-pointer flex items-center gap-1.5"
              >
                <Trash2 className="w-3.5 h-3.5" />
                <span>Delete All</span>
              </button>
            )}

            <button
              type="button"
              onClick={onNewClips}
              className="px-3.5 py-2 bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg text-xs font-semibold cursor-pointer flex items-center gap-1.5"
            >
              <PlusCircle className="w-3.5 h-3.5" />
              <span>New Clips</span>
            </button>
          </div>
        </div>

        {/* Search Input */}
        {clips.length > 0 && (
          <div className="relative max-w-md">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter clips by title, transcript, or layout..."
              className="w-full bg-slate-950 border border-slate-800 focus:border-indigo-500 rounded-lg pl-9 pr-8 py-2 text-xs text-white placeholder:text-slate-500"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery('')}
                className="absolute right-2 top-1/2 -translate-y-1/2 p-1 text-slate-400 hover:text-white cursor-pointer"
                aria-label="Clear filter"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        )}
      </div>

      <OutputGallery
        clips={filtered}
        onReset={onNewClips}
        onDeleteClip={onDeleteClip}
        onEditClip={onEditClip}
      />

      {/* Double-Confirmation Delete All Modal */}
      {deleteAllStep > 0 && (
        <div
          className="fixed inset-0 z-[90] bg-black/75 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => !deletingAll && setDeleteAllStep(0)}
        >
          <div
            role="alertdialog"
            aria-modal="true"
            className="w-full max-w-md bg-slate-900 border border-rose-500/40 rounded-xl shadow-2xl p-6 space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <h3 className="text-base font-bold text-white flex items-center gap-2">
              <Trash2 className="w-5 h-5 text-rose-400" />
              {deleteAllStep === 1 ? `Delete all ${clips.length} clips?` : 'Final confirmation'}
            </h3>
            {deleteAllStep === 1 ? (
              <p className="text-xs text-slate-300 leading-relaxed">
                Every clip in your library will be permanently removed from disk along with its edit footage.
                Full live recordings and active recording clips are kept.
              </p>
            ) : (
              <p className="text-xs text-rose-200 bg-rose-500/10 border border-rose-500/30 rounded-lg p-3.5 leading-relaxed">
                {clips.length} video files will be permanently deleted (not sent to Recycle Bin). Queued posts for
                these clips will not run.
              </p>
            )}
            <div className="flex justify-end gap-2">
              <button
                type="button"
                autoFocus
                disabled={deletingAll}
                onClick={() => setDeleteAllStep(0)}
                className="px-4 py-2 rounded-lg text-xs font-semibold text-slate-200 hover:bg-slate-800 cursor-pointer disabled:opacity-40"
              >
                {deleteAllStep === 1 ? 'Cancel' : 'Keep my clips'}
              </button>
              <button
                type="button"
                disabled={deletingAll}
                onClick={() => (deleteAllStep === 1 ? setDeleteAllStep(2) : onConfirmDeleteAll())}
                className="px-4 py-2 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold cursor-pointer disabled:opacity-60 flex items-center gap-2"
              >
                {deletingAll && <RefreshCw className="w-3.5 h-3.5 animate-spin" />}
                <span>{deleteAllStep === 1 ? 'Continue' : deletingAll ? 'Deleting...' : 'Delete Everything'}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
