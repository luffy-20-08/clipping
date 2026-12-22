import {
  InsightsData,
  JobStatus,
  LiveStats,
  PostQueueAddResponse,
  QueueItem,
  QueueSchedule,
  QueueState,
  ReelDraft,
  ReelsAnalysisResponse,
  ReelsAnalyticsReport,
  ReelsDraftsResponse,
  ReelsRulesResponse,
  ReelsSyncResponse,
  RunReelsAnalysisResponse,
  SocialAccountsResponse,
  SystemStatus,
  TokenHealth,
  TokenStatus,
  TrainingReadiness,
} from '@/types';

export const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';

export const BACKEND_DOWN = `The backend at ${API_BASE} is not answering. Start it with .\\start.ps1, then try again.`;

async function apiJson<T>(path: string, init?: RequestInit): Promise<T> {
  const url = path.startsWith('http') ? path : `${API_BASE}${path}`;
  let res: Response;
  try {
    res = await fetch(url, {
      ...init,
      headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    });
  } catch {
    throw new Error(BACKEND_DOWN);
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((d: { msg?: string }) => d.msg).filter(Boolean).join('. ')
      : data.detail;
    throw new Error(detail || data.message || `The backend answered with an error (HTTP ${res.status}).`);
  }
  return data as T;
}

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

export function logoPreviewUrl(path: string): string | null {
  const p = path.trim();
  if (/^https?:\/\//i.test(p)) return p;
  const m = p.replace(/\\/g, '/').match(/\/assets\/logos\/([^/]+)$/i);
  return m ? `${API_BASE}/api/logos/${encodeURIComponent(m[1])}` : null;
}

export async function registerLocalPath(
  filePath: string
): Promise<{ fileId: string; filePath: string }> {
  const data = await apiJson<{ fileId?: string; file_id?: string; id?: string; filePath?: string; file_path?: string }>(
    '/api/register-path',
    {
      method: 'POST',
      body: JSON.stringify({ filePath, file_path: filePath }),
    }
  );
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
  const data = await apiJson<{ jobId?: string; job_id?: string; id?: string }>('/api/process', {
    method: 'POST',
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
  return {
    jobId: data.jobId || data.job_id || data.id || '',
  };
}

export async function getJobStatus(jobId: string): Promise<JobStatus> {
  return apiJson<JobStatus>(`/api/jobs/${encodeURIComponent(jobId)}`);
}

export async function getTokenStatus(): Promise<TokenStatus> {
  return apiJson<TokenStatus>('/api/tokens');
}

export async function refillTokens(): Promise<TokenStatus> {
  return apiJson<TokenStatus>('/api/tokens/refill', { method: 'POST' });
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

export async function listLiveSessions(): Promise<LiveSessionRecord[]> {
  const data = await apiJson<{ sessions?: LiveSessionRecord[] }>('/api/live');
  return data.sessions || [];
}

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
  const data = await apiJson<{ videos?: VideoJobRecord[] }>('/api/videos');
  return data.videos || [];
}

export async function cancelVideoJob(jobId: string): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' });
  } catch {
    throw new Error('Could not reach the backend. Start it with .\\start.ps1 (or run.py in backend/) and try again.');
  }
  if (!res.ok) {
    if (res.status === 404 && !(await res.clone().text()).includes('Job not found')) {
      throw new Error('The backend is missing the cancel route. Restart run.py to load it.');
    }
    const err = await res.json().catch(() => ({ detail: 'Could not cancel' }));
    throw new Error(err.detail || 'Could not cancel');
  }
}

export interface CookieTestResult {
  ok: boolean;
  signed_in: boolean;
  message: string;
}

export async function testBrowserCookies(browser: string): Promise<CookieTestResult> {
  return apiJson<CookieTestResult>('/api/cookies/test', {
    method: 'POST',
    body: JSON.stringify({ browser }),
  });
}

export async function stopLiveJob(jobId: string): Promise<void> {
  await apiJson(`/api/jobs/${encodeURIComponent(jobId)}/stop`, { method: 'POST' });
}

export function subscribeJobEvents(
  jobId: string,
  onUpdate: (data: JobStatus) => void,
  onError?: (err: unknown) => void
): () => void {
  const url = `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/events`;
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

/** Throws when the backend cannot be reached, so callers never show made-up hardware details. */
export async function getSystemStatus(): Promise<SystemStatus> {
  const data = await apiJson<Record<string, unknown>>('/api/system/status', {
    signal: AbortSignal.timeout(10000),
  });
  return {
    ffmpegAvailable: Boolean(data.ffmpegAvailable ?? data.ffmpeg_available),
    hardwareAccel: String(data.hardwareAccel ?? data.hardware_accel ?? 'CPU'),
    device: String(data.device ?? ''),
    ollamaAvailable: Boolean(data.ollamaAvailable ?? data.ollama_available),
  };
}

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
  return apiJson<{ folder: string; clips: LibraryClipRecord[] }>('/api/library');
}

export async function deleteLibraryClip(clipId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/library/${encodeURIComponent(clipId)}`, { method: 'DELETE' });
  if (!res.ok && res.status !== 404) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Delete failed (HTTP ${res.status})`);
  }
}

export async function deleteAllLibraryClips(): Promise<{ deleted: number; kept_live: number; failed: { id: string; title?: string; error: string }[] }> {
  return apiJson('/api/library/delete-all', {
    method: 'POST',
    body: JSON.stringify({ confirm: 'DELETE ALL' }),
  });
}

export async function openClipsFolder(clipId?: string): Promise<void> {
  const q = clipId ? `?clip_id=${encodeURIComponent(clipId)}` : '';
  await apiJson(`/api/library/open-folder${q}`, { method: 'POST' });
}

export async function regenerateClipPost(clipId: string): Promise<LibraryClipRecord> {
  return apiJson<LibraryClipRecord>(`/api/library/${encodeURIComponent(clipId)}/post`, { method: 'POST' });
}

export async function generateMissingPosts(start: boolean): Promise<{ running: boolean; done: number; total: number }> {
  return apiJson<{ running: boolean; done: number; total: number }>('/api/library/posts/missing', {
    method: start ? 'POST' : 'GET',
  });
}

// ---------------------------------------------------------------------------
// Social, Insights, Drafts & Post Queue
// ---------------------------------------------------------------------------

export async function getInsights(refresh = false): Promise<InsightsData> {
  return apiJson<InsightsData>(`/api/social/insights${refresh ? '?refresh=true' : ''}`);
}

export async function getYouTubeAuthUrl(accountId?: string): Promise<string> {
  const data = await apiJson<{ url: string }>('/api/social/youtube/auth-url', {
    method: 'POST',
    body: JSON.stringify(accountId ? { account_id: accountId } : {}),
  });
  return data.url;
}

export async function startYouTubeOAuth(payload: {
  client_id?: string;
  client_secret?: string;
  account_id?: string;
}): Promise<string> {
  const data = await apiJson<{ url: string }>('/api/social/youtube/auth-url', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  return data.url;
}

export async function getSocialAccounts(): Promise<SocialAccountsResponse> {
  return apiJson<SocialAccountsResponse>('/api/social/accounts');
}

export async function connectInstagram(payload: {
  access_token: string;
  business_id?: string;
}): Promise<{ connected: boolean; name: string; token_health?: TokenHealth | null }> {
  return apiJson('/api/social/instagram/connect', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function refreshInstagramToken(accountId?: string): Promise<{ refreshed: boolean; token_health?: TokenHealth | null }> {
  return apiJson('/api/social/instagram/refresh', {
    method: 'POST',
    body: JSON.stringify(accountId ? { account_id: accountId } : {}),
  });
}

export async function exchangeInstagramToken(shortLivedToken: string): Promise<{
  connected?: boolean;
  name?: string;
  token_health?: TokenHealth | null;
  [key: string]: unknown;
}> {
  return apiJson('/api/social/instagram/exchange', {
    method: 'POST',
    body: JSON.stringify({ short_lived_token: shortLivedToken }),
  });
}

export async function disconnectSocialAccount(accountId: string): Promise<{ disconnected: string }> {
  return apiJson(`/api/social/accounts/${encodeURIComponent(accountId)}`, {
    method: 'DELETE',
  });
}

export async function getPostQueue(): Promise<QueueState> {
  return apiJson<QueueState>('/api/post-queue');
}

export async function updatePostQueueSchedule(changes: Partial<QueueSchedule>): Promise<QueueState> {
  return apiJson<QueueState>('/api/post-queue/schedule', {
    method: 'PUT',
    body: JSON.stringify(changes),
  });
}

export async function addToPostQueue(payload: {
  clip_id: string;
  platforms?: ('youtube' | 'instagram')[];
  title?: string;
  caption?: string;
  hashtags?: string[];
  accounts?: string[];
  approved_draft_id?: string;
}): Promise<PostQueueAddResponse> {
  return apiJson<PostQueueAddResponse>('/api/post-queue', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function updatePostQueueItem(
  itemId: string,
  body: Record<string, unknown>
): Promise<QueueItem> {
  return apiJson<QueueItem>(`/api/post-queue/${encodeURIComponent(itemId)}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
}

export async function removePostQueueItem(itemId: string): Promise<{ removed: string }> {
  return apiJson<{ removed: string }>(`/api/post-queue/${encodeURIComponent(itemId)}`, {
    method: 'DELETE',
  });
}

/** Your OK for one queued post. Nothing in the queue is posted without it while draft mode is on. */
export async function approvePostQueueItem(itemId: string): Promise<QueueItem> {
  return apiJson<QueueItem>(`/api/post-queue/${encodeURIComponent(itemId)}/approve`, { method: 'POST' });
}

export async function postQueueItemNow(itemId: string): Promise<{ posting: string }> {
  return apiJson<{ posting: string }>(`/api/post-queue/${encodeURIComponent(itemId)}/post-now`, {
    method: 'POST',
  });
}

// ---------------------------------------------------------------------------
// Reels Intelligence, Local Content Analysis, Training Readiness, Rules & Drafts
// ---------------------------------------------------------------------------

export async function getTrainingReadiness(): Promise<TrainingReadiness> {
  return apiJson<TrainingReadiness>('/api/reels/training-readiness');
}

export async function getReelsAnalysis(): Promise<ReelsAnalysisResponse> {
  return apiJson<ReelsAnalysisResponse>('/api/reels/analysis');
}

export async function runReelsAnalysis(payload?: {
  post_ids?: string[];
  download_missing?: boolean;
  force?: boolean;
}): Promise<RunReelsAnalysisResponse> {
  return apiJson<RunReelsAnalysisResponse>('/api/reels/analysis/run', {
    method: 'POST',
    body: JSON.stringify(payload || {}),
  });
}

export async function syncReelsAnalytics(options?: {
  refresh?: boolean;
  analyze_local?: boolean;
}): Promise<ReelsSyncResponse> {
  const params = new URLSearchParams();
  params.set('refresh', String(options?.refresh ?? true));
  if (options?.analyze_local !== undefined) {
    params.set('analyze_local', String(options.analyze_local));
  }
  return apiJson<ReelsSyncResponse>(`/api/reels/analytics/sync?${params.toString()}`, {
    method: 'POST',
  });
}

export async function getReelsAnalyticsReport(): Promise<ReelsAnalyticsReport> {
  return apiJson<ReelsAnalyticsReport>('/api/reels/analytics/report');
}

export async function getReelsRules(): Promise<ReelsRulesResponse> {
  return apiJson<ReelsRulesResponse>('/api/reels/rules');
}

export async function approveReelsRule(payload: { id?: string; rule?: string }): Promise<ReelsRulesResponse> {
  return apiJson<ReelsRulesResponse>('/api/reels/rules/approve', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function rejectReelsRule(payload: { id?: string; rule?: string }): Promise<ReelsRulesResponse> {
  return apiJson<ReelsRulesResponse>('/api/reels/rules/reject', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function getReelsDrafts(status?: string): Promise<ReelsDraftsResponse> {
  const q = status ? `?status=${encodeURIComponent(status)}` : '';
  return apiJson<ReelsDraftsResponse>(`/api/reels/drafts${q}`);
}

export async function createReelDraft(payload: {
  clip_id?: string;
  reel_path?: string;
  account_id?: string;
  ai_provider?: string;
  api_key?: string;
}): Promise<ReelDraft> {
  return apiJson<ReelDraft>('/api/reels/drafts', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function approveReelDraft(
  draftId: string,
  payload: {
    option_index?: number;
    custom_caption?: string;
    approved_time?: string;
    publish_now?: boolean;
    account_id?: string;
  }
): Promise<ReelDraft> {
  return apiJson<ReelDraft>(`/api/reels/drafts/${encodeURIComponent(draftId)}/approve`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function rejectReelDraft(draftId: string): Promise<ReelDraft> {
  return apiJson<ReelDraft>(`/api/reels/drafts/${encodeURIComponent(draftId)}/reject`, {
    method: 'POST',
  });
}

export async function getReelsPublishLog(limit = 50): Promise<{ logs: ReelsDraftsResponse['logs']; csv_path: string }> {
  return apiJson(`/api/reels/publish-log?limit=${limit}`);
}
