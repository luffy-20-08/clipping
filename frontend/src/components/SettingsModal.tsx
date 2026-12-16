'use client';

import React, { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  X,
  Key,
  Cpu,
  Sparkles,
  Eye,
  EyeOff,
  ShieldCheck,
  Check,
  ExternalLink,
} from 'lucide-react';

interface SettingsModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSave: (provider: string, apiKey: string) => void;
  currentProvider?: string;
  currentApiKey?: string;
}

export interface AIProviderOption {
  id: string;
  name: string;
  model: string;
  desc: string;
  keyPlaceholder: string;
  portalUrl: string;
}

export const AI_PROVIDERS: AIProviderOption[] = [
  {
    id: 'local',
    name: 'Local Heuristics (Offline & Free)',
    model: 'Whisper Word Timestamps + Audio RMS Peaks',
    desc: 'Zero-cost local analysis running 100% on your machine. No API key required.',
    keyPlaceholder: '',
    portalUrl: '',
  },
  {
    id: 'gemini',
    name: 'Google Gemini',
    model: 'gemini-1.5-flash / gemini-2.0-flash',
    desc: 'Google Deepmind multimodal LLM for high-speed viral transcript reasoning.',
    keyPlaceholder: 'AIzaSy...',
    portalUrl: 'https://aistudio.google.com/app/apikey',
  },
  {
    id: 'openai',
    name: 'OpenAI',
    model: 'gpt-4o-mini / gpt-4o',
    desc: 'Industry standard reasoning engine for viral hook extraction.',
    keyPlaceholder: 'sk-proj-...',
    portalUrl: 'https://platform.openai.com/api-keys',
  },
  {
    id: 'anthropic',
    name: 'Anthropic Claude',
    model: 'claude-3-5-haiku-20241022',
    desc: 'Nuanced conversational comprehension and narrative pacing.',
    keyPlaceholder: 'sk-ant-...',
    portalUrl: 'https://console.anthropic.com/settings/keys',
  },
  {
    id: 'groq',
    name: 'Groq Cloud LPU',
    model: 'llama-3.3-70b-versatile',
    desc: 'Ultra-fast sub-second LPU inference for instant transcript analysis.',
    keyPlaceholder: 'gsk_...',
    portalUrl: 'https://console.groq.com/keys',
  },
];

export default function SettingsModal({
  isOpen,
  onClose,
  onSave,
  currentProvider = 'local',
  currentApiKey = '',
}: SettingsModalProps) {
  const [selectedProvider, setSelectedProvider] = useState<string>(currentProvider);
  const [apiKey, setApiKey] = useState<string>(currentApiKey);
  const [showPassword, setShowPassword] = useState<boolean>(false);
  const [saveSuccess, setSaveSuccess] = useState<boolean>(false);

  useEffect(() => {
    if (!isOpen) return;
    const t = window.setTimeout(() => {
      setSelectedProvider(currentProvider);
      setApiKey(currentApiKey);
    }, 0);
    return () => window.clearTimeout(t);
  }, [currentProvider, currentApiKey, isOpen]);

  const activeProviderObj =
    AI_PROVIDERS.find((p) => p.id === selectedProvider) || AI_PROVIDERS[0];

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    onSave(selectedProvider, apiKey.trim());
    setSaveSuccess(true);
    setTimeout(() => {
      setSaveSuccess(false);
      onClose();
    }, 600);
  };

  return (
    <AnimatePresence>
      {isOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-6 overflow-y-auto">
          {/* Backdrop with dark blur */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            onClick={onClose}
            className="fixed inset-0 bg-black/60 backdrop-blur-sm"
          />

          {/* Modal container: themed surface */}
          <motion.div
            initial={{ opacity: 0, scale: 0.95 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 0.95 }}
            transition={{ type: 'spring', stiffness: 320, damping: 25 }}
            className="relative w-full max-w-lg bg-slate-900 text-slate-100 rounded-xl shadow-2xl border border-slate-800 overflow-hidden z-10 my-auto"
          >
            {/* Header */}
            <div className="p-6 md:p-8 pb-4 border-b border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-violet-600/10 border border-violet-500/25 text-violet-400 flex items-center justify-center shadow-xs">
                  <Sparkles className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-extrabold text-slate-100 tracking-tight">
                    AI Highlight Engine Configuration
                  </h3>
                  <p className="text-xs text-slate-300">
                    Switch between local heuristics and external AI models.
                  </p>
                </div>
              </div>
              <button
                onClick={onClose}
                className="p-2 text-slate-400 hover:text-slate-100 hover:bg-slate-800 rounded-xl transition cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Form Body */}
            <form onSubmit={handleSave} className="p-6 md:p-8 space-y-6">
              {/* Active AI Provider Dropdown */}
              <div className="space-y-2">
                <label className="text-xs font-bold text-slate-100 block flex items-center justify-between">
                  <span>Active AI Provider</span>
                  {activeProviderObj.portalUrl && (
                    <a
                      href={activeProviderObj.portalUrl}
                      target="_blank"
                      rel="noreferrer"
                      className="text-[11px] text-violet-400 hover:underline flex items-center gap-1 font-semibold"
                    >
                      <span>Get API Key</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                </label>

                <div className="relative">
                  <select
                    value={selectedProvider}
                    onChange={(e) => setSelectedProvider(e.target.value)}
                    className="w-full bg-slate-900 border border-slate-700 text-slate-100 rounded-xl px-4 py-3 text-xs font-medium focus:outline-none focus:ring-2 focus:ring-violet-500 focus:border-violet-500 cursor-pointer shadow-xs"
                  >
                    {AI_PROVIDERS.map((prov) => (
                      <option key={prov.id} value={prov.id} className="py-2 text-slate-100">
                        {prov.name} ({prov.model})
                      </option>
                    ))}
                  </select>
                </div>

                <p className="text-[11px] text-slate-300 leading-relaxed pt-1">
                  {activeProviderObj.desc}
                </p>
              </div>

              {/* Dynamic API Key Password Input */}
              {selectedProvider !== 'local' && (
                <motion.div
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: 'auto' }}
                  exit={{ opacity: 0, height: 0 }}
                  transition={{ duration: 0.25 }}
                  className="space-y-2 overflow-hidden"
                >
                  <label className="text-xs font-bold text-slate-100 block flex items-center gap-2">
                    <Key className="w-3.5 h-3.5 text-violet-400" />
                    <span>{activeProviderObj.name} API Key</span>
                  </label>

                  <div className="relative">
                    <input
                      type={showPassword ? 'text' : 'password'}
                      value={apiKey}
                      onChange={(e) => setApiKey(e.target.value)}
                      placeholder={activeProviderObj.keyPlaceholder || 'Paste your secret key here...'}
                      required
                      className="w-full bg-slate-900 border border-slate-700 text-slate-100 rounded-xl pl-4 pr-11 py-3 text-xs font-mono placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-violet-500 focus:border-violet-500 shadow-xs"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword(!showPassword)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 p-1.5 text-slate-400 hover:text-slate-100 transition cursor-pointer"
                    >
                      {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>

                  <div className="flex items-center gap-1.5 text-[11px] text-slate-400 pt-0.5">
                    <ShieldCheck className="w-3.5 h-3.5 text-violet-400" />
                    <span>
                      Stored locally in browser and sent directly to local backend. Never logged.
                    </span>
                  </div>
                </motion.div>
              )}

              {/* Action Buttons */}
              <div className="pt-2 flex items-center justify-end gap-3 border-t border-slate-800">
                <button
                  type="button"
                  onClick={onClose}
                  className="px-5 py-2.5 rounded-xl text-xs font-semibold text-slate-100 hover:bg-slate-800 transition border border-slate-700 cursor-pointer"
                >
                  Cancel
                </button>

                <button
                  type="submit"
                  className="px-6 py-2.5 bg-violet-600 hover:bg-violet-700 text-white rounded-xl text-xs font-bold transition shadow-md hover:shadow-lg flex items-center gap-2 cursor-pointer"
                >
                  {saveSuccess ? (
                    <>
                      <Check className="w-3.5 h-3.5" />
                      <span>Saved!</span>
                    </>
                  ) : (
                    <span>Save Configuration</span>
                  )}
                </button>
              </div>
            </form>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}
