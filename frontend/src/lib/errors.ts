/**
 * One place that turns any failure into a plain message: what happened and what to do next.
 * Use `requestJson` / `request` for backend calls and `errorText(e)` for anything caught.
 */
export const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';

export const BACKEND_DOWN = `The backend at ${API_BASE} is not answering. Start it with .\\start.ps1, then try again.`;
export const BACKEND_CRASHED =
  'The backend is on, but it hit an error on this request. Try again. If it happens again, the reason is in the backend window.';
export const BACKEND_RESTARTED =
  'The backend restarted, so this job stopped. Clips that were already finished are in your library. Start it again for the rest.';
export const NO_REASON = 'No reason was given. Try again. If it happens again, look in the backend window for the details.';
export const MEDIA_HELP =
  'The file may have been moved or deleted, or the backend may be off. Check that the backend is on, then reload the page.';
const TOO_SLOW = 'The backend took too long to answer. It may be busy with a clip. Wait a moment, then try again.';
const UNREADABLE = 'The backend sent an answer that could not be read. Restart the backend, then try again.';

export function statusText(status: number): string {
  if (status === 401 || status === 403) return 'This was refused. Check the sign-in for this account in Settings, then try again.';
  if (status === 404) return 'This was not found. It may have been deleted, so reload the page and try again.';
  if (status === 405) return 'The running backend is an older version without this feature. Restart it, then try again.';
  if (status === 409) return 'Something else is using this right now. Wait for it to finish, then try again.';
  if (status === 413) return 'This file is too large. Use a smaller file.';
  if (status === 422 || status === 400) return 'The backend could not use what was sent. Check the values you entered, then try again.';
  if (status === 429) return 'Too many tries in a short time. Wait a few minutes, then try again.';
  if (status >= 500) return BACKEND_CRASHED;
  return `The backend answered with an error (code ${status}). Try again.`;
}

/** The message inside an error answer, or a plain one for its status code. */
export function answerText(status: number, body: unknown): string {
  const b = (body && typeof body === 'object' ? body : {}) as { detail?: unknown; message?: unknown };
  // FastAPI's own words for a route that does not exist
  if (status === 404 && b.detail === 'Not Found') return statusText(405);
  if (Array.isArray(b.detail)) {
    const parts = b.detail
      .map((d: { msg?: string; loc?: unknown[] }) => {
        const field = d?.loc?.length ? String(d.loc[d.loc.length - 1]).replace(/_/g, ' ') : '';
        return d?.msg ? (field ? `${field}: ${d.msg}` : d.msg) : '';
      })
      .filter(Boolean);
    if (parts.length) return `Check these values, then try again. ${parts.join('. ')}`;
  }
  for (const v of [b.detail, b.message]) {
    if (typeof v === 'string' && v.trim() && !/^internal server error$/i.test(v.trim())) return v.trim();
  }
  return statusText(status);
}

/** Any caught value as a plain message. Raw browser wording is replaced, our own messages pass through. */
export function errorText(e: unknown, fallback = NO_REASON): string {
  const name = e instanceof Error ? e.name : '';
  const msg = (e instanceof Error ? e.message : typeof e === 'string' ? e : '').trim();
  if (name === 'TimeoutError' || name === 'AbortError') return TOO_SLOW;
  if (/failed to fetch|networkerror|load failed|network request failed/i.test(msg)) return BACKEND_DOWN;
  if (name === 'SyntaxError' || /unexpected token|not valid json|unexpected end of json/i.test(msg)) return UNREADABLE;
  const code = msg.match(/^HTTP (\d{3})$/);
  if (code) return statusText(Number(code[1]));
  if (name === 'TypeError' || name === 'ReferenceError' || name === 'RangeError') {
    return `This page hit a problem. Reload it and try again. (${msg || name})`;
  }
  return msg || fallback;
}

/**
 * A crashed request reaches the browser without CORS headers, so it looks exactly like a backend
 * that is off. An opaque request tells the two apart.
 */
export async function unreachableText(): Promise<string> {
  try {
    await fetch(`${API_BASE}/`, { mode: 'no-cors', cache: 'no-store', signal: AbortSignal.timeout(3000) });
    return BACKEND_CRASHED;
  } catch (e) {
    return e instanceof Error && e.name === 'TimeoutError' ? TOO_SLOW : BACKEND_DOWN;
  }
}

/** fetch() that throws a plain message when the backend is off, crashes or answers with an error. */
export async function request(url: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(url, init);
  } catch (e) {
    const aborted = e instanceof Error && (e.name === 'TimeoutError' || e.name === 'AbortError');
    throw new Error(aborted ? TOO_SLOW : await unreachableText());
  }
  if (!res.ok) throw new Error(answerText(res.status, await res.json().catch(() => null)));
  return res;
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function requestJson<T = any>(url: string, init?: RequestInit): Promise<T> {
  const res = await request(url, init);
  try {
    return (await res.json()) as T;
  } catch {
    throw new Error(UNREADABLE);
  }
}

/** Same as answerText, for XMLHttpRequest uploads. */
export function xhrText(xhr: XMLHttpRequest): string {
  try {
    return answerText(xhr.status, JSON.parse(xhr.responseText));
  } catch {
    return statusText(xhr.status);
  }
}
