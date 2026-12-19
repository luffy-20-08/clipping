import { InsightsData, LiveStats, JobStatus, SystemStatus, TokenStatus } from '@/types';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';

export async function uploadVideoFile(
  file: File,
  onProgress?: (percent: number) => void
): Promise<{ fileId: string; filePath: string }> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${API_BASE}/api/upload`);

    if (xhr.upload && onProgress) {
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) {
          const percent = Math.round((event.loaded / event.total) * 100);
          onProgress(percent);
        }
      };
    }

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          const res = JSON.parse(xhr.responseText);
          resolve({
            fileId: res.fileId || res.file_id || res.id || '',
            filePath: res.filePath || res.file_path || res.path || '',
          });
        } catch {
          reject(new Error('Invalid JSON response from server'));
        }
      } else {
        try {
          const errRes = JSON.parse(xhr.responseText);
          reject(new Error(errRes.detail || errRes.message || `Upload failed with status ${xhr.status}`));
        } catch {
          reject(new Error(`Upload failed with status ${xhr.status}`));
        }
      }
    };

    xhr.onerror = () => {
      reject(new Error('Network error during file upload'));
    };

    const formData = new FormData();
    formData.append('file', file);
    xhr.send(formData);
  });
}

export async function uploadChatFile(
  file: File
): Promise<{ fileId: string; filePath: string; filename: string }> {
  const formData = new FormData();
  formData.append('file', file);

  const res = await fetch(`${API_BASE}/api/upload-chat`, {
    method: 'POST',
    body: formData,
  });

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Failed to upload chat log' }));
    throw new Error(err.detail || err.message || 'Failed to upload chat log');
  }

  const data = await res.json();
  return {
    fileId: data.file_id || data.fileId || '',
    filePath: data.file_path || data.filePath || '',
    filename: data.filename || file.name,
  };
}

/** Uploads a screenshot of a moment to clip (found in the video by the backend). */
export async function uploadMomentScreenshot(file: File): Promise<{ fileId: string; filePath: string }> {
  const formData = new FormData();
  formData.append('file', file, file.name || 'screenshot.png');
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/upload-screenshot`, { method: 'POST', body: formData });
  } catch {
    throw new Error('Could not reach the backend. Start it with .\\start.ps1 (or run.py in backend/) and try again.');
  }
  if (!res.ok) {
    if (res.status === 404) throw new Error('The backend is missing the screenshot route. Restart run.py to load it.');
    const err = await res.json().catch(() => ({ detail: 'Upload failed' }));
    throw new Error(err.detail || err.message || 'Upload failed');
  }
  const data = await res.json();
  return { fileId: data.file_id || data.fileId || '', filePath: data.file_path || data.filePath || '' };
}

export async function uploadLogoFile(
  file: File
): Promise<{ filePath: string; filename: string }> {
  const formData = new FormData();
  formData.append('file', file);

  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/upload-logo`, { method: 'POST', body: formData });
  } catch {
    throw new Error('Could not reach the backend. Start it with .\\start.ps1 (or run.py in backend/) and try again.');
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Failed to upload logo' }));
    if (res.status === 404) throw new Error('The backend is missing the logo upload route. Restart run.py to load it.');
    throw new Error(err.detail || err.message || 'Failed to upload logo');
  }
  const data = await res.json();
  return { filePath: data.file_path || data.filePath || '', filename: data.filename || file.name };
}

/** Preview URL for a logo saved by uploadLogoFile, or null for a path/URL typed by hand. */
export function logoPreviewUrl(path: string): string | null {
  const p = path.trim();
  if (/^https?:\/\//i.test(p)) return p;
  const m = p.replace(/\\/g, '/').match(/\/assets\/logos\/([^/]+)$/i);
  return m ? `${API_BASE}/api/logos/${encodeURIComponent(m[1])}` : null;
}

export async function registerLocalPath(
  filePath: string
): Promise<{ fileId: string; filePath: string }> {
  const res = await fetch(`${API_BASE}/api/register-path`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ filePath, file_path: filePath }),
  });

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Failed to register local path' }));
    throw new Error(err.detail || err.message || 'Failed to register local path');
  }

  const data = await res.json();
  return {
    fileId: data.fileId || data.file_id || data.id || '',
    filePath: data.filePath || data.file_path || filePath,
  };
}

export async function startProcessing(payload: {
  fileId?: string;
  filePath?: string;
  chatLogPath?: string;
  chatFileId?: string;
  clipCount: number;
  duration: number | string;
  template: string;
  subtitleStyle: string;
}): Promise<{ jobId: string }> {
  const res = await fetch(`${API_BASE}/api/process`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...payload,
      file_id: payload.fileId,
      file_path: payload.filePath,
      chat_log_path: payload.chatLogPath,
      chat_file_id: payload.chatFileId,
      clip_count: payload.clipCount,
      subtitle_style: payload.subtitleStyle,
    }),
  });

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Failed to start processing' }));
    throw new Error(err.detail || err.message || 'Failed to start processing');
  }

  const data = await res.json();
  return {
    jobId: data.jobId || data.job_id || data.id,
  };
}

export async function getJobStatus(jobId: string): Promise<JobStatus> {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}`);
  if (!res.ok) {
    throw new Error(`Failed to fetch job status: ${res.statusText}`);
  }
  return res.json();
}

export async function getTokenStatus(): Promise<TokenStatus> {
  const res = await fetch(`${API_BASE}/api/tokens`);
  if (!res.ok) {
    return {
      tokens_remaining: 50000,
      total_allocated: 50000,
      tokens_used_total: 0,
      jobs_processed: 0,
    };
  }
  return res.json();
}

export async function refillTokens(): Promise<TokenStatus> {
  const res = await fetch(`${API_BASE}/api/tokens/refill`, {
    method: 'POST',
  });
  if (!res.ok) {
    throw new Error('Failed to refill tokens');
  }
  return res.json();
}

export interface LiveSessionRecord {
  job_id: string;
  status: string;
  stage: string;
  clips: LibraryClipRecord[];
  url: string;
  title: string;
  started_at: number;
  live?: LiveStats | null;
  error_message?: string | null;
}

/** Live sessions still recording on the backend (several can run at once). */
export async function listLiveSessions(): Promise<LiveSessionRecord[]> {
  const res = await fetch(`${API_BASE}/api/live`);
  if (!res.ok) throw new Error(`Could not list live sessions (HTTP ${res.status})`);
  const data = await res.json();
  return data.sessions || [];
}

/** A normal (not live) clipping job as listed by GET /api/videos. */
export interface VideoJobRecord {
  job_id: string;
  status: string;
  progress: number;
  stage: string;
  clips: LibraryClipRecord[];
  error?: string | null;
  error_message?: string | null;
  url: string;
  file_name: string;
  title: string;
  started_at: number;
}

export async function listVideoJobs(): Promise<VideoJobRecord[]> {
  const res = await fetch(`${API_BASE}/api/videos`);
  if (!res.ok) throw new Error(`Could not list videos (HTTP ${res.status})`);
  const data = await res.json();
  return data.videos || [];
}

/** Cancels a normal (not live) video that is waiting or being clipped. */
export async function cancelVideoJob(jobId: string): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/jobs/${jobId}/cancel`, { method: 'POST' });
  } catch {
    throw new Error('Could not reach the backend. Start it with .\\start.ps1 (or run.py in backend/) and try again.');
  }
  if (!res.ok) {
    if (res.status === 404 && !(await res.clone().text()).includes('Job not found'))
      throw new Error('The backend is missing the cancel route. Restart run.py to load it.');
    const err = await res.json().catch(() => ({ detail: 'Could not cancel' }));
    throw new Error(err.detail || 'Could not cancel');
  }
}

export interface CookieTestResult {
  ok: boolean;
  signed_in: boolean;
  message: string;
}

/** Can the backend read this browser's YouTube sign-in? (read locally; only counts come back) */
export async function testBrowserCookies(browser: string): Promise<CookieTestResult> {
  const res = await fetch(`${API_BASE}/api/cookies/test`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ browser }),
  });
  if (!res.ok) throw new Error(`Cookie test failed (HTTP ${res.status}). Restart the backend and try again.`);
  return res.json();
}

/** Ends a running live chat-spike session; detected spikes still render, then the job completes. */
export async function stopLiveJob(jobId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}/stop`, { method: 'POST' });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Could not stop the live session (HTTP ${res.status})`);
  }
}

export function subscribeJobEvents(
  jobId: string,
  onUpdate: (data: JobStatus) => void,
  onError?: (err: unknown) => void
): () => void {
  const url = `${API_BASE}/api/jobs/${jobId}/events`;
  const eventSource = new EventSource(url);

  eventSource.addEventListener('status', (event: MessageEvent) => {
    try {
      const data = JSON.parse(event.data);
      onUpdate(data);
      if (data.status === 'completed' || data.status === 'failed') {
        eventSource.close();
      }
    } catch (e) {
      console.error('Failed to parse SSE message:', e);
    }
  });

  eventSource.onerror = (err) => {
    if (onError) onError(err);
    eventSource.close();
  };

  return () => {
    eventSource.close();
  };
}

export async function getSystemStatus(): Promise<SystemStatus> {
  try {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 10000);
    const res = await fetch(`${API_BASE}/api/system/status`, {
      signal: controller.signal,
    });
    clearTimeout(timeoutId);
    if (!res.ok) {
      throw new Error('System status unreachable');
    }
    const data = await res.json();
    return {
      ffmpegAvailable: Boolean(data.ffmpegAvailable ?? data.ffmpeg_available),
      hardwareAccel: data.hardwareAccel ?? data.hardware_accel ?? 'CPU',
      device: data.device ?? 'Online',
      ollamaAvailable: Boolean(data.ollamaAvailable ?? data.ollama_available),
    };
  } catch {
    return {
      ffmpegAvailable: false,
      hardwareAccel: 'CPU',
      device: 'Backend Offline',
      ollamaAvailable: false,
    };
  }
}

// ------------------------------------------------------------------------------
// Clip library: every finished clip is kept in the Clips folder until the user deletes it.
// ------------------------------------------------------------------------------

/** Raw clip record from the backend (ClipInfo fields + library info). */
export interface LibraryClipRecord {
  id: string;
  title?: string;
  duration?: number;
  highlight_score?: number;
  transcript?: string;
  video_url?: string;
  download_url?: string;
  template?: string;
  subtitle_style?: string;
  tokens_used?: number;
  source?: string;
  low_quality_warning?: string;
  stream_time?: string;
  chat_spike?: { reason?: string };
  style_reason?: string;
  post_title?: string;
  hook_caption?: string;
  alt_hooks?: string[];
  post_description?: string;
  hashtags?: string[];
  campaign?: {
    id: string;
    title?: string;
    source_name?: string;
    url?: string | null;
    rate_per_1k?: number | null;
    checks?: { rule: string; ok: boolean | null; note?: string }[];
  };
  thumbnail_url?: string;
  editable?: boolean;
  edited_at?: string;
  agent_notes?: string[];
  job_label?: string;
  file_path?: string;
  folder?: string;
  created_at?: string;
  size_bytes?: number;
}

export async function getLibrary(): Promise<{ folder: string; clips: LibraryClipRecord[] }> {
  const res = await fetch(`${API_BASE}/api/library`);
  if (!res.ok) throw new Error(`Could not load the Clips library (HTTP ${res.status}). Is the backend running?`);
  return res.json();
}

/** Permanently deletes a clip's video file from the Clips folder. */
export async function deleteLibraryClip(clipId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/library/${encodeURIComponent(clipId)}`, { method: 'DELETE' });
  if (!res.ok && res.status !== 404) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Delete failed (HTTP ${res.status})`);
  }
}

/** Permanently deletes every clip in My Clips (only after the user confirmed twice). */
export async function deleteAllLibraryClips(): Promise<{ deleted: number; kept_live: number; failed: { id: string; title?: string; error: string }[] }> {
  const res = await fetch(`${API_BASE}/api/library/delete-all`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirm: 'DELETE ALL' }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Delete failed (HTTP ${res.status})`);
  return data;
}

/** Opens the Clips folder (or one clip's job folder) in File Explorer on this PC. */
export async function openClipsFolder(clipId?: string): Promise<void> {
  const q = clipId ? `?clip_id=${encodeURIComponent(clipId)}` : '';
  const res = await fetch(`${API_BASE}/api/library/open-folder${q}`, { method: 'POST' });
  if (!res.ok) throw new Error(`Could not open the folder (HTTP ${res.status})`);
}

/** Re-writes one clip's post title, description, hashtags and thumbnail (re-transcribes the clip). */
export async function regenerateClipPost(clipId: string): Promise<LibraryClipRecord> {
  const res = await fetch(`${API_BASE}/api/library/${encodeURIComponent(clipId)}/post`, { method: 'POST' });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Could not write the post (HTTP ${res.status})`);
  }
  return res.json();
}

/** Starts (or reports) the background job that writes posts for clips that have none. */
export async function generateMissingPosts(start: boolean): Promise<{ running: boolean; done: number; total: number }> {
  const res = await fetch(`${API_BASE}/api/library/posts/missing`, { method: start ? 'POST' : 'GET' });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

/** YouTube + Instagram stats for the Insights page. `refresh` skips the few-minute cache. */
export async function getInsights(refresh = false): Promise<InsightsData> {
  const res = await fetch(`${API_BASE}/api/social/insights${refresh ? '?refresh=true' : ''}`);
  if (!res.ok) throw new Error(`Could not load insights (HTTP ${res.status}).`);
  return res.json();
}

/** Google sign-in link that asks again for upload + stats permissions (opens in a popup). */
export async function getYouTubeAuthUrl(accountId?: string): Promise<string> {
  const res = await fetch(`${API_BASE}/api/social/youtube/auth-url`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(accountId ? { account_id: accountId } : {}),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data.url;
}
