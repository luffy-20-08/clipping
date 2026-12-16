'use client';

import React, { useEffect, useState } from 'react';
import {
  Sparkles,
  Video,
  Cpu,
  HardDrive,
  CheckCircle2,
  AlertCircle,
  RefreshCw,
  Coins,
  PlusCircle,
} from 'lucide-react';
import { getSystemStatus, getTokenStatus, refillTokens } from '@/lib/api';
import { SystemStatus, TokenStatus } from '@/types';

interface HeaderProps {
  tokensRemainingOverride?: number;
}

export default function Header({ tokensRemainingOverride }: HeaderProps) {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [tokenStatus, setTokenStatus] = useState<TokenStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [isRefilling, setIsRefilling] = useState(false);

  const fetchData = async () => {
    setLoading(true);
    try {
      const [s, t] = await Promise.all([getSystemStatus(), getTokenStatus()]);
      setStatus(s);
      setTokenStatus(t);
    } catch {
      setStatus({
        ffmpegAvailable: false,
        hardwareAccel: 'CPU',
        device: 'Offline',
        ollamaAvailable: false,
      });
    } finally {
      setLoading(false);
    }
  };

  const handleRefill = async () => {
    setIsRefilling(true);
    try {
      const updated = await refillTokens();
      setTokenStatus(updated);
    } catch (e) {
      console.error('Failed to refill tokens:', e);
    } finally {
      setIsRefilling(false);
    }
  };

  useEffect(() => {
    const t = window.setTimeout(() => void fetchData(), 0);
    const interval = setInterval(fetchData, 12000);
    return () => {
      window.clearTimeout(t);
      clearInterval(interval);
    };
  }, []);

  const displayTokens =
    typeof tokensRemainingOverride === 'number'
      ? tokensRemainingOverride
      : tokenStatus?.tokens_remaining ?? 50000;

  const isConnected = status && status.device !== 'Backend Offline' && status.device !== 'Offline';

  return (
    <header className="w-full border-b border-zinc-800 bg-zinc-950/80 backdrop-blur-md sticky top-0 z-50">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-3 flex flex-col md:flex-row items-center justify-between gap-3">
        {/* Brand */}
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-blue-600 flex items-center justify-center shadow-lg ring-1 ring-white/20">
            <Video className="w-5 h-5 text-white" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-bold text-white">
                AutoShorts AI
              </h1>
              <span className="text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 rounded-full bg-violet-500/10 text-violet-400 border border-violet-500/20">
                100% Free & Local
              </span>
            </div>
            <p className="text-xs text-zinc-400">
              Free Local AI Video Clipper · Whisper + LLM Viral Detection + FFmpeg
            </p>
          </div>
        </div>

        {/* Live System Status & Simulated SaaS Token Counter */}
        <div className="flex flex-wrap items-center gap-2 text-xs">
          {/* Simulated SaaS Tokens Counter */}
          <div className="flex items-center gap-1.5 px-3 py-1 rounded-full bg-amber-950/40 border border-amber-500/40 text-amber-300 shadow-sm shadow-amber-500/10">
            <Coins className="w-3.5 h-3.5 text-amber-400 animate-pulse" />
            <span className="font-mono font-bold tracking-tight">
              {displayTokens.toLocaleString()}
            </span>
            <span className="text-[11px] text-amber-400/80">Tokens</span>
            <button
              onClick={handleRefill}
              disabled={isRefilling}
              title="Refill 50,000 simulated free tokens"
              className="ml-1 pl-1.5 border-l border-amber-500/40 text-[10px] uppercase font-bold text-amber-300 hover:text-white transition flex items-center gap-0.5 cursor-pointer"
            >
              <PlusCircle className="w-3 h-3" />
              <span>{isRefilling ? '...' : '+50k'}</span>
            </button>
          </div>

          {/* Connection status */}
          <div
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-xs font-medium ${
              isConnected
                ? 'bg-emerald-950/40 border-emerald-500/30 text-emerald-300'
                : 'bg-amber-950/40 border-amber-500/30 text-amber-300'
            }`}
          >
            <span
              className={`w-2 h-2 rounded-full ${
                isConnected ? 'bg-emerald-400 animate-pulse' : 'bg-amber-400'
              }`}
            />
            <span>{isConnected ? 'Backend Ready' : 'Backend Standby'}</span>
          </div>

          {/* Hardware Accel */}
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-zinc-900 border border-zinc-800 text-zinc-300">
            <Cpu className="w-3.5 h-3.5 text-violet-400" />
            <span>
              {status?.hardwareAccel && status.hardwareAccel !== 'CPU'
                ? `GPU (${status.hardwareAccel})`
                : 'CPU Mode'}
            </span>
          </div>

          {/* FFmpeg status */}
          <div
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-full border ${
              status?.ffmpegAvailable
                ? 'bg-zinc-900 border-zinc-800 text-zinc-300'
                : 'bg-red-950/30 border-red-800/40 text-red-300'
            }`}
          >
            <HardDrive className="w-3.5 h-3.5 text-blue-400" />
            <span>{status?.ffmpegAvailable ? 'FFmpeg Ready' : 'FFmpeg Missing'}</span>
          </div>

          {/* Refresh button */}
          <button
            onClick={fetchData}
            disabled={loading}
            title="Refresh status"
            className="p-1.5 rounded-full hover:bg-zinc-800 text-zinc-400 hover:text-zinc-200 transition cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>
    </header>
  );
}
