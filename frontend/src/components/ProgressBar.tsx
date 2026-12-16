'use client';

import React from 'react';
import { motion } from 'framer-motion';
import {
  Music,
  FileAudio,
  BrainCircuit,
  Film,
  Sparkles,
  CheckCircle2,
  XCircle,
  Loader2,
  AlertTriangle,
  RotateCcw,
  X,
} from 'lucide-react';
import { JobStatus } from '@/types';

interface ProgressBarProps {
  job: JobStatus;
  onCancel?: () => void;
  onRetry?: () => void;
}

interface StageConfig {
  key: string;
  label: string;
  icon: React.ElementType;
}

const STAGES: StageConfig[] = [
  { key: 'extracting_audio', label: 'Audio Extract', icon: Music },
  { key: 'transcribing', label: 'Whisper AI', icon: FileAudio },
  { key: 'detecting_highlights', label: 'Viral Highlights', icon: BrainCircuit },
  { key: 'rendering', label: 'Render 9:16', icon: Film },
  { key: 'subtitles', label: 'Burn Subtitles', icon: Sparkles },
];

export default function ProgressBar({ job, onCancel, onRetry }: ProgressBarProps) {
  const getStageIndex = (status: JobStatus['status']): number => {
    switch (status) {
      case 'queued':
      case 'downloading':
      case 'extracting_audio':
        return 0;
      case 'transcribing':
        return 1;
      case 'detecting_highlights':
      case 'live_recording':
        return 2;
      case 'rendering':
        return 3;
      case 'completed':
        return 5;
      case 'failed':
        return -1;
      default:
        return 0;
    }
  };

  const currentStageIdx = getStageIndex(job.status);
  const isFailed = job.status === 'failed';
  const isCompleted = job.status === 'completed';
  const isLive = job.status === 'live_recording';

  return (
    <motion.div
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3 }}
      className="w-full bg-slate-900 border border-slate-800 rounded-xl p-6 md:p-8 shadow-2xl space-y-6"
    >
      {/* Title & Progress Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="space-y-1.5">
          <div className="flex items-center gap-3">
            <h3 className="text-lg md:text-xl font-bold text-white tracking-tight">
              {isCompleted
                ? 'Processing Complete'
                : isFailed
                ? 'Processing Failed'
                : isLive
                ? 'Live Chat-Spike Clipping'
                : 'Generating Vertical Shorts'}
            </h3>
            {!isCompleted && !isFailed && (
              <span className="flex items-center gap-1.5 text-xs text-cyan-400 bg-cyan-500/10 border border-cyan-500/25 px-3 py-1 rounded-xl font-medium">
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                Active Pipeline
              </span>
            )}
            {isCompleted && (
              <span className="flex items-center gap-1.5 text-xs text-emerald-400 bg-emerald-500/10 border border-emerald-500/25 px-3 py-1 rounded-xl font-medium">
                <CheckCircle2 className="w-3.5 h-3.5" />
                Ready for Export
              </span>
            )}
          </div>
          <p className="text-xs md:text-sm text-slate-400">
            {job.stage || 'Executing local pipeline tasks with Whisper and FFmpeg...'}
          </p>
        </div>

        <div className="flex items-center gap-4 self-start sm:self-auto">
          {isLive ? (
            <span className="text-xs font-mono font-bold px-3 py-1 rounded-xl bg-emerald-500/15 border border-emerald-500/35 text-emerald-300">
              LIVE
            </span>
          ) : (
            <div className="flex items-baseline gap-1.5 font-mono">
              <span className="text-3xl font-extrabold text-blue-400">
                {Math.round(job.progress)}%
              </span>
              <span className="text-xs text-slate-400 font-sans">done</span>
            </div>
          )}

          {!isCompleted && !isFailed && onCancel && (
            <button
              onClick={onCancel}
              title="Cancel processing"
              className="p-2 rounded-xl bg-slate-800/80 hover:bg-slate-700 text-slate-400 hover:text-white transition cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      {/* Main Progress Bar Track with Gradient Fill and Shimmer */}
      <div className="relative w-full h-3 bg-slate-950/80 rounded-xl overflow-hidden border border-slate-800">
        <motion.div
          className={`h-full rounded-xl relative overflow-hidden ${
            isFailed
              ? 'bg-rose-500'
              : 'bg-blue-600'
          }`}
          initial={false}
          animate={{ width: `${Math.min(100, Math.max(3, job.progress))}%` }}
          transition={{ type: 'spring', stiffness: 60, damping: 20, mass: 1 }}
        >
          {!isCompleted && !isFailed && (
            <div className="absolute inset-0 hidden animate-shimmer" />
          )}
        </motion.div>
      </div>

      {/* Multi-Stage Visual Stepper */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 pt-2">
        {STAGES.map((stg, idx) => {
          const Icon = stg.icon;
          const isStageDone = isCompleted || (!isFailed && currentStageIdx > idx);
          const isStageActive = !isFailed && !isCompleted && currentStageIdx === idx;
          const isStageFailed = isFailed && currentStageIdx === idx;

          return (
            <div
              key={stg.key}
              className={`p-3.5 rounded-xl border transition-all duration-200 flex flex-col justify-between ${
                isStageActive
                  ? 'bg-cyan-500/10 border-cyan-500/50 text-white shadow-lg'
                  : isStageDone
                  ? 'bg-emerald-500/10 border-emerald-500/30 text-slate-200'
                  : isStageFailed
                  ? 'bg-rose-500/10 border-rose-500/40 text-rose-300'
                  : 'bg-slate-950/40 border-slate-800/60 text-slate-500'
              }`}
            >
              <div className="flex items-center justify-between mb-2">
                <div
                  className={`w-7 h-7 rounded-xl flex items-center justify-center transition-colors ${
                    isStageActive
                      ? 'bg-blue-600 text-white shadow-md'
                      : isStageDone
                      ? 'bg-emerald-500/20 text-emerald-400'
                      : isStageFailed
                      ? 'bg-rose-500/20 text-rose-400'
                      : 'bg-slate-800 text-slate-500'
                  }`}
                >
                  {isStageDone ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                  ) : isStageActive ? (
                    <Loader2 className="w-4 h-4 animate-spin text-white" />
                  ) : isStageFailed ? (
                    <XCircle className="w-4 h-4 text-rose-400" />
                  ) : (
                    <Icon className="w-3.5 h-3.5" />
                  )}
                </div>
                <span className="text-[10px] font-mono text-slate-500">0{idx + 1}</span>
              </div>

              <span
                className={`text-xs font-semibold truncate ${
                  isStageActive
                    ? 'text-cyan-300'
                    : isStageDone
                    ? 'text-slate-200'
                    : isStageFailed
                    ? 'text-rose-400'
                    : 'text-slate-500'
                }`}
              >
                {stg.label}
              </span>
            </div>
          );
        })}
      </div>

      {/* Error Action Banner */}
      {isFailed && (
        <div className="p-4 bg-rose-500/10 border border-rose-500/30 rounded-xl flex items-center justify-between gap-4 text-xs text-rose-300">
          <div className="flex items-center gap-2.5 min-w-0">
            <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
            <span className="font-mono truncate">{job.error || 'Video processing pipeline halted.'}</span>
          </div>
          {onRetry && (
            <button
              onClick={onRetry}
              className="px-4 py-2 bg-rose-600 hover:bg-rose-500 text-white rounded-xl text-xs font-bold transition shrink-0 cursor-pointer flex items-center gap-1.5"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Retry</span>
            </button>
          )}
        </div>
      )}
    </motion.div>
  );
}
