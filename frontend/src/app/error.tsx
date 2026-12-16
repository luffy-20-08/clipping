'use client';

import React, { useEffect } from 'react';
import { AlertTriangle, RefreshCw, Terminal } from 'lucide-react';

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error('AutoShorts Global Runtime Error:', error);
  }, [error]);

  const getActionableAdvice = (err: Error) => {
    const msg = (err.message || '').toLowerCase();
    if (
      msg.includes('fetch') ||
      msg.includes('network') ||
      msg.includes('failed to fetch') ||
      msg.includes('econnrefused')
    ) {
      return {
        title: 'Backend Offline',
        desc: 'Local backend offline. Please run uvicorn main:app in your terminal.',
        command: 'cd backend && uvicorn main:app --reload --port 8000',
      };
    }
    if (msg.includes('cuda') || msg.includes('cublas') || msg.includes('gpu')) {
      return {
        title: 'GPU Driver Warning',
        desc: 'GPU not detected. Falling back to slower CPU transcription.',
        command: 'powershell -File install_dependencies.ps1',
      };
    }
    return {
      title: 'Execution Interrupted',
      desc: error.message || 'An unexpected operation error occurred in the local runtime.',
      command: null,
    };
  };

  const advice = getActionableAdvice(error);

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-950 text-slate-100 p-6 font-sans">
      <div className="bg-slate-900/80 backdrop-blur-xl border border-slate-800 rounded-xl p-8 space-y-5 max-w-md w-full shadow-2xl">
        <div className="flex items-center gap-3.5">
          <div className="w-10 h-10 rounded-xl bg-rose-500/20 text-rose-400 border border-rose-500/30 flex items-center justify-center">
            <AlertTriangle className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-white">{advice.title}</h2>
            <p className="text-xs text-slate-400">AutoShorts Recovery Engine</p>
          </div>
        </div>

        <div className="p-4 bg-slate-950/80 border border-slate-800 rounded-xl space-y-2 text-xs">
          <p className="text-slate-200 font-medium leading-relaxed">{advice.desc}</p>
          {advice.command && (
            <div className="mt-2 pt-2 border-t border-slate-800">
              <span className="text-[10px] text-slate-500 font-mono block mb-1">
                Suggested Command:
              </span>
              <div className="flex items-center gap-2 p-2 bg-slate-900 border border-slate-800 rounded-lg font-mono text-[11px] text-cyan-400">
                <Terminal className="w-3.5 h-3.5 shrink-0" />
                <span className="truncate">{advice.command}</span>
              </div>
            </div>
          )}
        </div>

        <div className="flex gap-3 pt-2">
          <button
            onClick={() => reset()}
            className="flex-1 flex items-center justify-center gap-2 py-3 px-4 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold transition shadow-lg cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Retry Operation</span>
          </button>
          <button
            onClick={() => (window.location.href = '/')}
            className="py-3 px-5 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-xl text-xs font-semibold transition border border-slate-700 cursor-pointer"
          >
            Studio
          </button>
        </div>
      </div>
    </div>
  );
}
