'use client';

import React from 'react';
import { Clapperboard, Radio } from 'lucide-react';
import LiveStreams, { isRunning, type LiveSessionItem } from '@/components/LiveStreams';
import CompletedSessions from '@/components/CompletedSessions';
import VideoJobs, { isVideoRunning, type VideoJobItem } from '@/components/VideoJobs';
import type { ClipOutput } from '@/types';
import { BACKEND_URL } from './constants';

export type QueueSubTab = 'videos' | 'live';

interface QueueViewProps {
  subTab: QueueSubTab;
  setSubTab: (tab: QueueSubTab) => void;
  liveSessions: LiveSessionItem[];
  selectedLiveId: string | null;
  setSelectedLiveId: (id: string | null) => void;
  onStopLive: (id: string) => void;
  videoJobs: VideoJobItem[];
  selectedVideoId: string | null;
  setSelectedVideoId: (id: string | null) => void;
  onCancelVideo: (id: string) => void;
  onClearFinishedVideos: () => void;
  libraryClips: ClipOutput[];
  onDeleteClip: (id: string) => void;
  onEditClip: (clip: ClipOutput, mode?: 'edit' | 'studio') => void;
  onNewClip: () => void;
  onLibraryChanged: () => void;
  notify: (type: 'success' | 'error' | 'info', title: string, message?: string) => void;
}

export default function QueueView({
  subTab,
  setSubTab,
  liveSessions,
  selectedLiveId,
  setSelectedLiveId,
  onStopLive,
  videoJobs,
  selectedVideoId,
  setSelectedVideoId,
  onCancelVideo,
  onClearFinishedVideos,
  libraryClips,
  onDeleteClip,
  onEditClip,
  onNewClip,
  onLibraryChanged,
  notify,
}: QueueViewProps) {
  const liveCount = liveSessions.filter(isRunning).length;
  const videoCount = videoJobs.filter(isVideoRunning).length;

  return (
    <div className="space-y-6">
      {/* Unified Header & Segmented Switcher */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-bold text-white">Live &amp; Render Queue</h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Monitor live stream chat-spike capture and background video clipping jobs in one place.
          </p>
        </div>

        <div className="flex items-center gap-1.5 p-1 bg-slate-950 rounded-lg border border-slate-800 self-start sm:self-auto">
          <button
            type="button"
            onClick={() => {
              setSubTab('videos');
              setSelectedVideoId(null);
            }}
            className={`flex items-center gap-2 px-3.5 py-2 rounded-md text-xs font-semibold transition cursor-pointer ${
              subTab === 'videos' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-white'
            }`}
          >
            <Clapperboard className="w-3.5 h-3.5" />
            <span>Video Jobs</span>
            {videoCount > 0 && (
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-black/25 text-white">
                {videoCount}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={() => {
              setSubTab('live');
              setSelectedLiveId(null);
            }}
            className={`flex items-center gap-2 px-3.5 py-2 rounded-md text-xs font-semibold transition cursor-pointer ${
              subTab === 'live' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-white'
            }`}
          >
            <Radio className="w-3.5 h-3.5" />
            <span>Live Streams</span>
            {liveCount > 0 && (
              <span className="flex items-center gap-1 text-[10px] font-mono px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                {liveCount}
              </span>
            )}
          </button>
        </div>
      </div>

      {subTab === 'videos' ? (
        <VideoJobs
          videos={videoJobs}
          selectedId={selectedVideoId}
          onSelect={setSelectedVideoId}
          libraryClips={libraryClips}
          onDeleteClip={onDeleteClip}
          onEditClip={onEditClip}
          onNewVideo={onNewClip}
          onCancel={onCancelVideo}
          onClearFinished={onClearFinishedVideos}
        />
      ) : (
        <LiveStreams
          sessions={liveSessions}
          selectedId={selectedLiveId}
          onSelect={setSelectedLiveId}
          onStop={onStopLive}
          libraryClips={libraryClips}
          onDeleteClip={onDeleteClip}
          onEditClip={onEditClip}
          onNewStream={onNewClip}
          apiBase={BACKEND_URL}
          onLibraryChanged={onLibraryChanged}
          notify={notify}
          footer={
            <CompletedSessions
              apiBase={BACKEND_URL}
              libraryClips={libraryClips}
              refreshKey={liveSessions.filter((s) => !isRunning(s)).length}
              onDeleteClip={onDeleteClip}
              onEditClip={onEditClip}
              onLibraryChanged={onLibraryChanged}
              notify={notify}
            />
          }
        />
      )}
    </div>
  );
}
