'use client';

import React, { useState, useRef, DragEvent } from 'react';
import {
  Upload,
  FolderOpen,
  FileVideo,
  CheckCircle2,
  AlertCircle,
  X,
  ArrowRight,
  Loader2,
  MessageSquare,
  Sparkles,
} from 'lucide-react';
import { uploadVideoFile, registerLocalPath, uploadChatFile } from '@/lib/api';

export interface SelectedVideo {
  fileId?: string;
  filePath?: string;
  fileName: string;
  fileSize?: number;
}

export interface SelectedChat {
  chatFileId?: string;
  chatPath?: string;
  chatName: string;
}

interface VideoInputProps {
  onVideoSelected: (video: SelectedVideo | null) => void;
  selectedVideo: SelectedVideo | null;
  onChatSelected?: (chat: SelectedChat | null) => void;
  selectedChat?: SelectedChat | null;
  disabled?: boolean;
}

export default function VideoInput({
  onVideoSelected,
  selectedVideo,
  onChatSelected,
  selectedChat = null,
  disabled = false,
}: VideoInputProps) {
  const [activeTab, setActiveTab] = useState<'upload' | 'local'>('upload');
  const [isDragging, setIsDragging] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [localPathInput, setLocalPathInput] = useState('');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Chat Log states
  const [chatLocalPath, setChatLocalPath] = useState('');
  const [isUploadingChat, setIsUploadingChat] = useState(false);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const chatInputRef = useRef<HTMLInputElement>(null);

  const handleDragOver = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    if (disabled) return;
    setIsDragging(true);
  };

  const handleDragLeave = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const handleDrop = async (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
    if (disabled) return;

    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      const file = e.dataTransfer.files[0];
      await handleFileUpload(file);
    }
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      const file = e.target.files[0];
      await handleFileUpload(file);
    }
  };

  const handleFileUpload = async (file: File) => {
    setErrorMessage(null);
    setIsProcessing(true);
    setUploadProgress(0);

    try {
      const result = await uploadVideoFile(file, (percent) => {
        setUploadProgress(percent);
      });

      onVideoSelected({
        fileId: result.fileId,
        filePath: result.filePath,
        fileName: file.name,
        fileSize: file.size,
      });
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Upload failed';
      setErrorMessage(msg);
      onVideoSelected(null);
    } finally {
      setIsProcessing(false);
      setUploadProgress(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    }
  };

  const handleRegisterLocalPath = async () => {
    if (!localPathInput.trim()) {
      setErrorMessage('Please enter a valid file path');
      return;
    }

    setErrorMessage(null);
    setIsProcessing(true);

    try {
      const result = await registerLocalPath(localPathInput.trim());
      onVideoSelected({
        fileId: result.fileId,
        filePath: result.filePath,
        fileName: localPathInput.split(/[\\/]/).pop() || 'local_video.mp4',
      });
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Invalid local path';
      setErrorMessage(msg);
      onVideoSelected(null);
    } finally {
      setIsProcessing(false);
    }
  };

  const handleChatUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      const file = e.target.files[0];
      setIsUploadingChat(true);
      try {
        const res = await uploadChatFile(file);
        if (onChatSelected) {
          onChatSelected({
            chatFileId: res.fileId,
            chatPath: res.filePath,
            chatName: file.name,
          });
        }
      } catch (err: unknown) {
        setErrorMessage(err instanceof Error ? err.message : 'Chat upload failed');
      } finally {
        setIsUploadingChat(false);
        if (chatInputRef.current) chatInputRef.current.value = '';
      }
    }
  };

  const handleApplyChatLocalPath = () => {
    if (!chatLocalPath.trim()) return;
    if (onChatSelected) {
      onChatSelected({
        chatPath: chatLocalPath.trim(),
        chatName: chatLocalPath.split(/[\\/]/).pop() || 'chat_log.json',
      });
    }
  };

  const formatFileSize = (bytes?: number) => {
    if (!bytes) return '';
    const mb = bytes / (1024 * 1024);
    if (mb >= 1024) {
      return `${(mb / 1024).toFixed(2)} GB`;
    }
    return `${mb.toFixed(1)} MB`;
  };

  return (
    <div className="bg-zinc-900/60 border border-zinc-800 rounded-xl p-6 shadow-xl backdrop-blur-sm space-y-6">
      {/* Title & Tabs */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-base font-bold text-white flex items-center gap-2">
            <span>1. Choose Video Source</span>
          </h2>
          <p className="text-xs text-zinc-400 mt-0.5">
            Select a raw livestream recording, podcast, or gaming video
          </p>
        </div>

        {/* Mode Toggle */}
        {!selectedVideo && (
          <div className="flex bg-zinc-950 p-1 rounded-xl border border-zinc-800 text-xs">
            <button
              type="button"
              onClick={() => setActiveTab('upload')}
              className={`px-3 py-1.5 rounded-lg font-medium transition cursor-pointer ${
                activeTab === 'upload'
                  ? 'bg-zinc-800 text-white shadow-sm'
                  : 'text-zinc-400 hover:text-zinc-200'
              }`}
            >
              Upload Video
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('local')}
              className={`px-3 py-1.5 rounded-lg font-medium transition cursor-pointer ${
                activeTab === 'local'
                  ? 'bg-zinc-800 text-white shadow-sm'
                  : 'text-zinc-400 hover:text-zinc-200'
              }`}
            >
              Local File Path
            </button>
          </div>
        )}
      </div>

      {/* Selected Video State */}
      {selectedVideo ? (
        <div className="p-4 bg-violet-950/20 border border-violet-500/40 rounded-xl flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-lg bg-violet-600/20 border border-violet-500/30 flex items-center justify-center text-violet-400">
              <FileVideo className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-sm font-semibold text-white">
                  {selectedVideo.fileName}
                </span>
                <CheckCircle2 className="w-4 h-4 text-emerald-400" />
              </div>
              <p className="text-xs text-zinc-400">
                {selectedVideo.filePath ? (
                  <span className="font-mono text-[11px] text-zinc-300">
                    {selectedVideo.filePath}
                  </span>
                ) : (
                  formatFileSize(selectedVideo.fileSize)
                )}
              </p>
            </div>
          </div>

          {!disabled && (
            <button
              type="button"
              onClick={() => onVideoSelected(null)}
              className="p-1.5 rounded-lg hover:bg-zinc-800 text-zinc-400 hover:text-zinc-200 transition cursor-pointer"
              title="Remove video"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>
      ) : (
        <>
          {/* Tab 1: Drag & Drop Upload */}
          {activeTab === 'upload' && (
            <div
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
              onClick={() => !disabled && !isProcessing && fileInputRef.current?.click()}
              className={`border-2 border-dashed rounded-xl p-8 text-center transition cursor-pointer ${
                isDragging
                  ? 'border-violet-500 bg-violet-500/10'
                  : 'border-zinc-800 hover:border-zinc-700 bg-zinc-950/40 hover:bg-zinc-950/60'
              } ${disabled || isProcessing ? 'opacity-50 cursor-not-allowed' : ''}`}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept="video/*,.mkv,.mp4,.mov,.avi,.webm"
                onChange={handleFileChange}
                disabled={disabled || isProcessing}
                className="hidden"
              />

              <div className="flex flex-col items-center gap-3">
                <div className="w-12 h-12 rounded-full bg-zinc-900 border border-zinc-800 flex items-center justify-center text-violet-400">
                  {isProcessing ? (
                    <Loader2 className="w-6 h-6 animate-spin" />
                  ) : (
                    <Upload className="w-6 h-6" />
                  )}
                </div>

                <div>
                  <p className="text-sm font-medium text-zinc-200">
                    {isProcessing ? 'Uploading video...' : 'Drag and drop your video file here'}
                  </p>
                  <p className="text-xs text-zinc-500 mt-1">
                    Supports MP4, MKV, MOV, WEBM (No file size limits on local backend)
                  </p>
                </div>

                {uploadProgress !== null && (
                  <div className="w-full max-w-xs mt-2">
                    <div className="flex justify-between text-xs text-zinc-400 mb-1">
                      <span>Uploading...</span>
                      <span>{uploadProgress}%</span>
                    </div>
                    <div className="w-full h-1.5 bg-zinc-800 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-violet-500 transition-all duration-300"
                        style={{ width: `${uploadProgress}%`, transition: 'width 600ms cubic-bezier(0.22, 1, 0.36, 1)' }}
                      />
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Tab 2: Direct Local File Path */}
          {activeTab === 'local' && (
            <div className="p-6 bg-zinc-950/40 border border-zinc-800 rounded-xl space-y-4">
              <div>
                <label className="block text-xs font-medium text-zinc-300 mb-1.5">
                  Absolute Local Video Path
                </label>
                <div className="flex gap-2">
                  <div className="relative flex-1">
                    <input
                      type="text"
                      value={localPathInput}
                      onChange={(e) => setLocalPathInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') handleRegisterLocalPath();
                      }}
                      disabled={disabled || isProcessing}
                      placeholder="e.g. C:\Videos\podcast_ep42.mp4 or O:\recordings\livestream.mkv"
                      className="w-full px-4 py-2.5 bg-zinc-900 border border-zinc-700/80 rounded-xl text-sm text-zinc-100 placeholder-zinc-500 focus:outline-none focus:ring-2 focus:ring-violet-500 font-mono text-xs"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={handleRegisterLocalPath}
                    disabled={disabled || isProcessing || !localPathInput.trim()}
                    className="px-4 py-2.5 bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white rounded-xl text-xs font-semibold flex items-center gap-1.5 transition shadow-sm cursor-pointer"
                  >
                    {isProcessing ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <>
                        Load Path <ArrowRight className="w-3.5 h-3.5" />
                      </>
                    )}
                  </button>
                </div>
              </div>

              <div className="text-[11px] text-zinc-400 flex items-center gap-2 bg-zinc-900/60 p-2.5 rounded-lg border border-zinc-800/60">
                <FolderOpen className="w-4 h-4 text-violet-400 shrink-0" />
                <span>
                  Tip: Local file paths load instantaneously with zero network overhead, ideal for 50GB+ 4K streams!
                </span>
              </div>
            </div>
          )}
        </>
      )}

      {/* Secondary Optional Section: Chat Log (Twitch / YouTube) */}
      <div className="border-t border-zinc-800/80 pt-5">
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2">
            <MessageSquare className="w-4 h-4 text-pink-400" />
            <span className="text-xs font-bold text-zinc-200">
              Chat Log for Reaction Spikes (Optional)
            </span>
            <span className="text-[10px] bg-pink-950/60 border border-pink-500/30 text-pink-300 px-2 py-0.5 rounded-full font-mono">
              Twitch / YouTube VOD
            </span>
          </div>
        </div>

        {selectedChat ? (
          <div className="p-3 bg-pink-950/20 border border-pink-500/40 rounded-xl flex items-center justify-between text-xs">
            <div className="flex items-center gap-2.5">
              <MessageSquare className="w-4 h-4 text-pink-400" />
              <div>
                <span className="font-semibold text-white">{selectedChat.chatName}</span>
                <span className="text-[11px] text-pink-300 ml-2 font-mono">
                  (Hype Spikes Active: LMAO, W, Pog, KEKW)
                </span>
              </div>
            </div>
            {!disabled && (
              <button
                type="button"
                onClick={() => onChatSelected && onChatSelected(null)}
                className="p-1 rounded hover:bg-zinc-800 text-zinc-400 hover:text-zinc-200 transition cursor-pointer"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
            {/* Upload Chat File */}
            <div>
              <input
                ref={chatInputRef}
                type="file"
                accept=".json,.txt,.log"
                onChange={handleChatUpload}
                disabled={disabled || isUploadingChat}
                className="hidden"
              />
              <button
                type="button"
                onClick={() => chatInputRef.current?.click()}
                disabled={disabled || isUploadingChat}
                className="w-full py-2.5 px-3 bg-zinc-950 border border-dashed border-zinc-800 hover:border-pink-500/50 rounded-xl text-zinc-400 hover:text-zinc-200 flex items-center justify-center gap-2 transition cursor-pointer"
              >
                {isUploadingChat ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Upload className="w-3.5 h-3.5 text-pink-400" />
                )}
                <span>Upload Chat Log (.json / .txt)</span>
              </button>
            </div>

            {/* Local Chat Path */}
            <div className="flex gap-2">
              <input
                type="text"
                value={chatLocalPath}
                onChange={(e) => setChatLocalPath(e.target.value)}
                placeholder="Or paste local chat path..."
                disabled={disabled}
                className="flex-1 px-3 py-1.5 bg-zinc-950 border border-zinc-800 rounded-xl text-xs text-zinc-200 placeholder-zinc-500 font-mono focus:outline-none focus:ring-1 focus:ring-pink-500"
              />
              <button
                type="button"
                onClick={handleApplyChatLocalPath}
                disabled={disabled || !chatLocalPath.trim()}
                className="px-3 py-1.5 bg-zinc-800 hover:bg-zinc-700 disabled:opacity-50 text-white rounded-xl text-xs font-semibold cursor-pointer"
              >
                Add
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Error Message */}
      {errorMessage && (
        <div className="mt-3 p-3 bg-red-950/40 border border-red-500/30 rounded-xl text-xs text-red-300 flex items-center gap-2">
          <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />
          <span>{errorMessage}</span>
        </div>
      )}
    </div>
  );
}
