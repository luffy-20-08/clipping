"""
User-picked clip moments ("Clip-worthy moments" on the dashboard).

The user tells us where the good parts are, three ways, one per line or per screenshot:
- a time:            "1:02:30 he crashes the car"   (also "12:30", "1h2m30s", "750s")
- a range:           "12:00-12:45 the whole chase"  (clipped exactly)
- just a description: "the part where he finds Miami" (searched in the transcript)
- a screenshot of the moment, optionally with a time hint. `locate_screenshots` finds the
  frame in the video:
    1. When an AI provider is available (Gemini key, or an Ollama vision model), it reads the
       player's time from the screenshot ("1:23:45 / 3:00:00") and the frame search is then
       only done near that time.
    2. Frame matching: the video's keyframes are decoded small and grey (fast, GPU decode
       when available), the screenshot's video area is located (multi-scale template match,
       since screenshots often include the browser / player around the video), every keyframe
       is scored at that spot with normalised cross-correlation, and the best hit is refined
       at 10 fps around it.

Every moment becomes a highlight with source "user_moment"; main.py puts them first.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

logger = logging.getLogger("user_moments")

SHOTS_DIR_NAME = "moment_shots"
SHOT_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}

COARSE_W = 80            # keyframe thumbnails for the full search (80 x 45 for 16:9)
REFINE_W = 160           # frames for the 10 fps refinement
REFINE_FPS = 10.0
REFINE_CANDIDATES = 5     # separate candidate times refined per screenshot
DENSE_MAX_SEC = 1800      # no match on keyframes: videos up to 30 min are also searched every second
MAX_COARSE_FRAMES = 9000
MATCH_MIN_SCORE = 0.70   # normalised cross-correlation: real matches (re-encoded, scaled, JPEG) score 0.85-0.99
MATCH_MARGIN = 0.06      # ...and clearly better than the best frame elsewhere
NEAR_WINDOW_SEC = 45.0   # search around an AI-read / typed time

_TS = r"(?:\d{1,2}:)?\d{1,2}:\d{2}(?:\.\d+)?|\d+h(?:\s*\d+m)?(?:\s*\d+s)?|\d+m(?:\s*\d+s)?|\d+(?:\.\d+)?s\b"
_RANGE_RE = re.compile(rf"({_TS})\s*(?:-|–|—|to|until)\s*({_TS})", re.I)
_TIME_RE = re.compile(rf"(?<![\d:])({_TS})(?![\d:])", re.I)


# ---------------------------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------------------------

def parse_time(value: Any) -> Optional[float]:
    """'1:02:30' / '12:30' / '1h2m30s' / '45s' / 750 -> seconds; None for empty or unreadable."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value >= 0 else None
    s = str(value).strip().lower().replace(" ", "")
    if not s:
        return None
    if ":" in s:
        try:
            parts = [float(p) for p in s.split(":")]
        except ValueError:
            return None
        if len(parts) > 3 or any(p < 0 for p in parts):
            return None
        sec = 0.0
        for p in parts:
            sec = sec * 60 + p
        return sec
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", s)
    if m and any(m.groups()):
        h, mi, se = m.groups()
        return int(h or 0) * 3600 + int(mi or 0) * 60 + float(se or 0)
    try:
        return float(s)
    except ValueError:
        return None


def parse_moments_text(text: Optional[str]) -> List[Dict[str, Any]]:
    """One moment per line (or ';'): [{'time', 'end', 'note'}], time/end None when not given."""
    out: List[Dict[str, Any]] = []
    for raw in re.split(r"[\n;]+", text or ""):
        line = raw.strip(" \t-•*·,")
        if not line:
            continue
        start = end = None
        note = line
        m = _RANGE_RE.search(line)
        if m:
            start, end = parse_time(m.group(1)), parse_time(m.group(2))
            note = (line[:m.start()] + " " + line[m.end():])
        else:
            m = _TIME_RE.search(line)
            if m:
                start = parse_time(m.group(1))
                note = (line[:m.start()] + " " + line[m.end():])
        note = re.sub(r"^\s*(?:at|@|around|from)\s+", "", note.strip(" \t-–—:,.|"), flags=re.I)
        note = re.sub(r"\s+", " ", note).strip(" \t-–—:,.|")
        if end is not None and start is not None and end <= start + 1:
            end = None
        if start is None and len(note) < 3:
            continue
        out.append({"time": start, "end": end, "note": note[:120]})
    return out


_STOP = set("""a an the and or but of to in on at for with is was are were be been it its this that
there here he she they we you i me my his her their our your him them then than so very just like
part where when moment clip bit time thing guy one gets got get goes say says said""".split())


def _tokens(text: str) -> List[str]:
    return [t for t in re.findall(r"[a-z0-9']+", text.lower()) if len(t) >= 3 and t not in _STOP]


def find_by_description(note: str, words: Sequence[Dict[str, Any]], window: float = 20.0) -> Optional[Tuple[float, float]]:
    """Where in the transcript the note's words are said: (time, share of note words found)."""
    want = list(dict.fromkeys(_tokens(note)))
    if not want or not words:
        return None
    wt = [(float(w.get("start", 0)), re.sub(r"[^a-z0-9']", "", str(w.get("word", "")).lower())) for w in words]

    def hit(tok: str, word: str) -> bool:
        return bool(word) and (word == tok or (len(tok) >= 5 and len(word) >= 5 and word[:5] == tok[:5]))

    best: Optional[Tuple[int, float, float]] = None
    j = 0
    for i, (t0, _) in enumerate(wt):
        while j < len(wt) and wt[j][0] < t0 + window:
            j += 1
        found = {tok for tok in want if any(hit(tok, w) for _, w in wt[i:j])}
        if not found:
            continue
        first = min(t for t, w in wt[i:j] if any(hit(tok, w) for tok in found))
        if best is None or len(found) > best[0]:
            best = (len(found), first, len(found) / len(want))
    if best is None:
        return None
    need = 1 if len(want) == 1 else max(2, int(np.ceil(len(want) * 0.5)))
    return (best[1], best[2]) if best[0] >= need else None


# ---------------------------------------------------------------------------------------------
# Screenshots: AI read of the player time
# ---------------------------------------------------------------------------------------------

_AI_PROMPT = (
    "This is a screenshot from a video (often a YouTube/Twitch player). If the player's CURRENT "
    "playback time is visible (e.g. '1:23:45 / 3:02:10' - the first number), return it. Do not "
    "guess from anything else. Return ONLY JSON: {\"time\": \"h:mm:ss\" or null, "
    "\"description\": \"what happens in the frame, max 12 words\"}"
)


def _vision_model(tags: List[Dict[str, Any]]) -> Optional[str]:
    keys = ("llava", "vision", "moondream", "bakllava", "qwen2.5vl", "qwen2-vl", "qwen2.5-vl", "minicpm-v", "gemma3", "llama4")
    for m in tags:
        if any(k in m.get("name", "").lower() for k in keys):
            return m["name"]
    return None


def ai_read_shot(path: Path, provider: Optional[str], api_key: Optional[str]) -> Dict[str, Any]:
    """{'time': seconds|None, 'description': str, 'reader': str}; empty dict when no AI is usable."""
    import httpx
    try:
        data = path.read_bytes()
    except OSError:
        return {}
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/webp" if path.suffix.lower() == ".webp" else "image/bmp"
    b64 = base64.b64encode(data).decode()
    text, reader = None, ""
    try:
        if provider == "gemini" and api_key:
            from core.config import GEMINI_MODEL
            r = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json={"contents": [{"parts": [{"text": _AI_PROMPT}, {"inline_data": {"mime_type": mime, "data": b64}}]}],
                      "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"}},
                timeout=40)
            r.raise_for_status()
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            reader = f"Gemini ({GEMINI_MODEL})"
        else:
            tags = httpx.get("http://localhost:11434/api/tags", timeout=2).json().get("models", [])
            model = _vision_model(tags)
            if not model:
                return {}
            r = httpx.post("http://localhost:11434/api/generate",
                           json={"model": model, "prompt": _AI_PROMPT, "images": [b64], "format": "json", "stream": False},
                           timeout=60)
            r.raise_for_status()
            text = r.json().get("response", "")
            reader = f"Ollama ({model})"
    except Exception as e:
        logger.info(f"[Moments] AI could not read {path.name}: {e}")
        return {}
    try:
        obj = json.loads(text or "{}")
    except ValueError:
        m = re.search(r"\{.*\}", text or "", re.S)
        try:
            obj = json.loads(m.group(0)) if m else {}
        except ValueError:
            obj = {}
    t = parse_time(obj.get("time")) if isinstance(obj, dict) else None
    desc = str(obj.get("description") or "").strip()[:100] if isinstance(obj, dict) else ""
    return {"time": t, "description": desc, "reader": reader}


# ---------------------------------------------------------------------------------------------
# Screenshots: frame matching
# ---------------------------------------------------------------------------------------------

FEAT_W = 480             # frames kept for finding where the video sits inside a screenshot
FEAT_FRAMES = 160


def _probe(video: str) -> Tuple[int, int, float, float]:
    """(width, height, duration, start_time)."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration,start_time",
             "-of", "json", str(video)], capture_output=True, text=True, timeout=30).stdout
        j = json.loads(out or "{}")
        st = (j.get("streams") or [{}])[0]
        fmt = j.get("format") or {}
        return int(st.get("width") or 0), int(st.get("height") or 0), float(fmt.get("duration") or 0), float(fmt.get("start_time") or 0)
    except Exception:
        return 0, 0, 0.0, 0.0


def _raw(buf: bytes, w: int, h: int) -> np.ndarray:
    a = np.frombuffer(buf, np.uint8)
    return a[: a.size // (w * h) * w * h].reshape(-1, h, w)


def _decode(video: str, w: int, h: int, vf_extra: str = "", pre: Sequence[str] = (), dur: Optional[float] = None,
            timeout: float = 1800) -> np.ndarray:
    """Grey w x h frames as an (N, h, w) uint8 array."""
    vf = f"{vf_extra + ',' if vf_extra else ''}scale={w}:{h}:flags=area,format=gray"
    for hw in (["-hwaccel", "auto"], []):
        cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", *hw, *pre, "-i", str(video),
               *(["-t", f"{dur:.3f}"] if dur else []), "-an", "-sn", "-vf", vf, "-f", "rawvideo", "pipe:1"]
        try:
            res = subprocess.run(cmd, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            continue
        if res.returncode == 0 and res.stdout:
            return _raw(res.stdout, w, h)
    return np.zeros((0, h, w), np.uint8)


def _decode_keyframes(video: str, w: int, h: int, bw: int, bh: int, every: int, pre: Sequence[str],
                      dur: Optional[float], tmp: Path) -> Tuple[np.ndarray, List[float], np.ndarray]:
    """One pass over the keyframes: all of them at w x h (+ pts times), every `every`-th at bw x bh."""
    fc = (f"[0:v]split=2[a][b];[a]scale={w}:{h}:flags=area,format=gray,showinfo[o1];"
          f"[b]select=not(mod(n\\,{every})),scale={bw}:{bh}:flags=area,format=gray[o2]")
    for hw in (["-hwaccel", "auto"], []):
        tmp.unlink(missing_ok=True)
        cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "info", *hw, "-skip_frame", "nokey", *pre, "-i", str(video),
               *(["-t", f"{dur:.3f}"] if dur else []), "-an", "-sn", "-filter_complex", fc,
               "-map", "[o1]", "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1",
               "-map", "[o2]", "-fps_mode", "passthrough", "-f", "rawvideo", "-y", str(tmp)]
        try:
            res = subprocess.run(cmd, capture_output=True, timeout=3600)
        except subprocess.TimeoutExpired:
            continue
        if res.returncode == 0 and res.stdout:
            small = _raw(res.stdout, w, h)
            big = _raw(tmp.read_bytes(), bw, bh) if tmp.exists() else np.zeros((0, bh, bw), np.uint8)
            tmp.unlink(missing_ok=True)
            times = [float(x) for x in re.findall(r"pts_time:\s*(-?[\d.]+)", res.stderr.decode("utf-8", "replace"))]
            return small, times, big
    tmp.unlink(missing_ok=True)
    return np.zeros((0, h, w), np.uint8), [], np.zeros((0, bh, bw), np.uint8)


def _norm_rows(a: np.ndarray) -> np.ndarray:
    a = a.reshape(a.shape[0], -1).astype(np.float32)
    a -= a.mean(axis=1, keepdims=True)
    a /= (np.linalg.norm(a, axis=1, keepdims=True) + 1e-6)
    return a


def _load_shot(path: Path) -> Optional[np.ndarray]:
    import cv2
    try:
        buf = np.frombuffer(path.read_bytes(), np.uint8)
    except OSError:
        return None
    img = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
    return img if img is not None and img.size else None


Box = Tuple[float, float, float, float]   # where the whole video frame lies in screenshot pixels (x, y, w, h)


def _view(shot: np.ndarray, box: Box, w: int, h: int) -> Tuple[np.ndarray, Tuple[int, int, int, int]]:
    """The screenshot's picture of the frame scaled to w x h, and the frame area it covers
    (a screenshot may show only part of the frame: a crop, or a player cut off by the window)."""
    import cv2
    H, W = shot.shape[:2]
    x, y, bw, bh = box
    sx0, sy0 = max(0.0, x), max(0.0, y)
    sx1, sy1 = min(float(W), x + bw), min(float(H), y + bh)
    if sx1 - sx0 < 4 or sy1 - sy0 < 4:
        return np.zeros((2, 2), np.uint8), (0, 0, 2, 2)
    a0, b0 = int(round((sx0 - x) / bw * w)), int(round((sy0 - y) / bh * h))
    a1, b1 = int(round((sx1 - x) / bw * w)), int(round((sy1 - y) / bh * h))
    a1, b1 = max(a0 + 2, min(w, a1)), max(b0 + 2, min(h, b1))
    region = shot[int(sy0):int(np.ceil(sy1)), int(sx0):int(np.ceil(sx1))]
    return cv2.resize(region, (a1 - a0, b1 - b0), interpolation=cv2.INTER_AREA), (a0, b0, a1, b1)


def _ncc(frames: np.ndarray, shot: np.ndarray, box: Box) -> np.ndarray:
    n, h, w = frames.shape
    ref, (a0, b0, a1, b1) = _view(shot, box, w, h)
    if n == 0:
        return np.zeros(0, np.float32)
    return _norm_rows(np.ascontiguousarray(frames[:, b0:b1, a0:a1])) @ _norm_rows(ref[None])[0]


def _feature_boxes(shot: np.ndarray, feats: Sequence[Tuple[Any, Any]], bw: int, bh: int) -> List[Box]:
    """Boxes from similarity transforms between the screenshot and the frames sharing the most
    ORB features. Even when the exact frame isn't among them, a stream's fixed parts (HUD,
    facecam, overlay) place the video correctly."""
    import cv2
    if not feats:
        return []
    H, W = shot.shape[:2]
    k = min(1.0, 1280.0 / W)
    small = cv2.resize(shot, (int(W * k), int(H * k)), interpolation=cv2.INTER_AREA) if k < 1 else shot
    kp_s, des_s = cv2.ORB_create(nfeatures=3000, fastThreshold=12).detectAndCompute(small, None)
    if des_s is None or len(kp_s) < 20:
        return []
    bf = cv2.BFMatcher(cv2.NORM_HAMMING)
    ranked = []
    for fi, (kp_f, des_f) in enumerate(feats):
        if des_f is None or len(kp_f) < 10:
            continue
        good = [p[0] for p in bf.knnMatch(des_f, des_s, k=2) if len(p) == 2 and p[0].distance < 0.78 * p[1].distance]
        ranked.append((len(good), fi, good))
    ranked.sort(key=lambda x: -x[0])
    boxes: List[Box] = []
    corners = np.float32([[0, 0], [bw, 0], [bw, bh], [0, bh]]).reshape(-1, 1, 2)
    for n, fi, good in ranked[:6]:
        if n < 12:
            break
        kp_f = feats[fi][0]
        src = np.float32([kp_f[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
        dst = np.float32([kp_s[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
        M, inl = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=4.0)
        if M is None or inl is None or int(inl.sum()) < 10:
            continue
        pts = cv2.transform(corners, M).reshape(-1, 2) / k
        x0, y0 = pts.min(axis=0)
        x1, y1 = pts.max(axis=0)
        if (x1 - x0) < 0.15 * W or (x1 - x0) > 5 * W:
            continue
        box = (float(x0), float(y0), float(x1 - x0), float(y1 - y0))
        if not any(abs(box[0] - b[0]) < 0.03 * W and abs(box[2] - b[2]) < 0.03 * W for b in boxes):
            boxes.append(box)
    return boxes[:3]


def _template_boxes(shot: np.ndarray, frames: np.ndarray, fw: int, fh: int) -> List[Box]:
    """Backup when features fail (flat, dark footage): multi-scale template match of some frames."""
    import cv2
    H, W = shot.shape[:2]
    if len(frames) == 0:
        return []
    sub = frames[np.linspace(0, len(frames) - 1, min(len(frames), 120)).astype(int)]
    found: List[Tuple[float, Box]] = []
    for f in np.arange(0.95, 0.3, -0.05):
        k = (fw / f) / W
        rw, rh = int(round(W * k)), int(round(H * k))
        if rw < fw or rh < fh:
            continue
        img = cv2.resize(shot, (rw, rh), interpolation=cv2.INTER_AREA)
        best = (-1.0, (0, 0))
        for fr in sub:
            _, mx, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img, fr, cv2.TM_CCOEFF_NORMED))
            if mx > best[0]:
                best = (mx, loc)
        found.append((best[0], (best[1][0] / k, best[1][1] / k, fw / k, fh / k)))
    found.sort(key=lambda x: -x[0])
    return [b for _, b in found[:2]]


def _pick(frames: np.ndarray, shot: np.ndarray, boxes: Sequence[Box]) -> Tuple[np.ndarray, int]:
    """Scores per frame at the placement whose best frame stands out most (z-score + level):
    a wrong placement (e.g. the whole browser page) scores every frame about the same."""
    best_s, best_i, best_z = None, 0, -1e9
    for i, b in enumerate(boxes):
        s = _ncc(frames, shot, b)
        if not s.size:
            continue
        z = (float(s.max()) - float(s.mean())) / (float(s.std()) + 1e-6) + 4.0 * float(s.max())
        if z > best_z:
            best_s, best_i, best_z = s, i, z
    return (best_s if best_s is not None else np.zeros(len(frames), np.float32)), best_i


def _refine(video: str, shot: np.ndarray, box: Box, t: float, half: float, aspect: float, offset: float) -> Tuple[float, float]:
    rw, rh = REFINE_W, max(2, int(round(REFINE_W / aspect / 2)) * 2)
    a = max(0.0, t - half)
    frames = _decode(video, rw, rh, vf_extra=f"fps={REFINE_FPS}", pre=["-ss", f"{a + offset:.3f}"], dur=2 * half, timeout=300)
    if len(frames) == 0:
        return t, -1.0
    s = _ncc(frames, shot, box)
    i = int(np.argmax(s))
    return round(a + i / REFINE_FPS, 2), float(s[i])


class FrameIndex:
    """Small grey keyframes of a whole video, decoded once and shared by all screenshots."""

    def __init__(self, video: str, start: float = 0.0, end: Optional[float] = None):
        import cv2
        self.video = video
        W, H, dur, self.offset = _probe(video)
        self.aspect = (W / H) if W and H else 16 / 9
        self.fw, self.fh = COARSE_W, max(2, int(round(COARSE_W / self.aspect / 2)) * 2)
        self.bw, self.bh = FEAT_W, max(2, int(round(FEAT_W / self.aspect / 2)) * 2)
        self.duration = dur
        self.start = max(0.0, start)
        self.end = min(dur, end) if (end and dur) else (end or dur)
        pre = ["-ss", f"{self.start + self.offset:.3f}"] if self.start > 0 else []
        span = (self.end - self.start) if self.end else None
        every = max(1, int(round((span or 3600) / 3.0 / FEAT_FRAMES)))      # ~FEAT_FRAMES at a 3 s GOP
        tmp = Path(video).with_name(f".moments_{abs(hash(video)) % 10**8}.raw")
        try:
            tmp.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        frames, times, big = _decode_keyframes(video, self.fw, self.fh, self.bw, self.bh, every, pre, span, tmp)
        if len(times) == len(frames) and len(frames):
            # -ss before -i restarts timestamps at the seek point; otherwise they carry the file's start_time
            ts = np.array(times, np.float64) + (self.start if pre else -self.offset)
        else:
            ts = np.array([], np.float64)
        sparse = span and len(frames) < max(10, span / 15.0)          # huge GOPs: decode 0.5 fps instead
        if sparse or len(ts) != len(frames):
            frames = _decode(video, self.fw, self.fh, vf_extra="fps=0.5", pre=pre, dur=span)
            ts = self.start + np.arange(len(frames)) * 2.0
            pick = np.linspace(0, max(0, len(frames) - 1), min(len(frames), FEAT_FRAMES)).astype(int)
            big = np.stack([cv2.resize(frames[i], (self.bw, self.bh), interpolation=cv2.INTER_CUBIC) for i in pick]) if len(pick) else big
        if len(frames) > MAX_COARSE_FRAMES:
            keep = np.linspace(0, len(frames) - 1, MAX_COARSE_FRAMES).astype(int)
            frames, ts = frames[keep], ts[keep]
        self.frames, self.times = frames, ts
        self.gap = float(np.median(np.diff(ts))) if len(ts) > 2 else 2.0
        orb = cv2.ORB_create(nfeatures=800, fastThreshold=12)
        self.feats = [orb.detectAndCompute(f, None) for f in big[:FEAT_FRAMES * 2]]
        logger.info(f"[Moments] Indexed {len(frames)} frames of {Path(video).name} (every {self.gap:.1f}s, {len(self.feats)} for placement)")

    def _dense(self) -> Tuple[np.ndarray, np.ndarray]:
        """1 frame a second (decodes every frame: about 5 min per hour of 1080p), built once."""
        if getattr(self, "_dense_cache", None) is None:
            pre = ["-ss", f"{self.start + self.offset:.3f}"] if self.start > 0 else []
            span = (self.end - self.start) if self.end else None
            fr = _decode(self.video, self.fw, self.fh, vf_extra="fps=1", pre=pre, dur=span, timeout=3600)
            self._dense_cache = (fr, self.start + np.arange(len(fr)) + 0.5)
            logger.info(f"[Moments] Dense index: {len(fr)} frames at 1 fps")
        return self._dense_cache

    def _search(self, shot: np.ndarray, box: Box, frames: np.ndarray, times: np.ndarray,
                mask: Optional[np.ndarray] = None) -> Tuple[float, float, float]:
        """Best (time, score) after refining the top separate candidates at 10 fps, and the runner-up score."""
        scores = _ncc(frames, shot, box)
        cand = np.where(mask, scores, -2.0) if mask is not None else scores
        gap = float(np.median(np.diff(times))) if len(times) > 2 else 2.0
        half = max(3.0, 1.5 * gap)
        picks: List[int] = []
        for i in np.argsort(-cand):
            if cand[i] <= -1.5 or len(picks) >= REFINE_CANDIDATES:
                break
            if all(abs(times[i] - times[j]) > 2 * half for j in picks):
                picks.append(int(i))
        results = []
        for i in picks:
            t, fine = _refine(self.video, shot, box, float(times[i]), half, self.aspect, self.offset)
            ok = fine >= float(cand[i]) - 0.05
            results.append((fine if ok else float(cand[i]) - 0.05, t if ok else float(times[i])))
        if not results:
            return 0.0, -1.0, -1.0
        results.sort(key=lambda x: -x[0])
        score, t = results[0]
        rival = results[1][0] if len(results) > 1 else -1.0
        return t, score, rival

    def locate(self, shot: np.ndarray, near: Optional[float] = None, window: float = NEAR_WINDOW_SEC,
               dense_max_sec: float = DENSE_MAX_SEC) -> Dict[str, Any]:
        """{'time', 'score', 'confident'} in video time (seconds from the video's start).
        near: a time hint (typed, or read off the player): only window seconds around it are
        searched, frame by frame at 10 fps."""
        none = {"time": None, "score": 0.0, "confident": False}
        if not len(self.frames):
            return none
        H, W = shot.shape[:2]
        # Feature boxes are checked by geometry, so they win; z-scores over keyframes are only a
        # tie-break (on fast motion the keyframes near the moment look different from it).
        boxes = _feature_boxes(shot, self.feats, self.bw, self.bh)
        if not boxes:
            boxes = [(0.0, 0.0, float(W), float(H))] + _template_boxes(shot, self.frames, self.fw, self.fh)
        _, bi = _pick(self.frames, shot, boxes)
        box = boxes[bi]
        how = "keyframes"
        if near is not None:
            a = max(self.start, near - window)
            b = min(self.end or near + window, near + window)
            if b - a < 1:
                return none
            fr = _decode(self.video, REFINE_W, max(2, int(round(REFINE_W / self.aspect / 2)) * 2),
                         vf_extra=f"fps={REFINE_FPS}", pre=["-ss", f"{a + self.offset:.3f}"], dur=b - a, timeout=600)
            if not len(fr):
                return none
            s = _ncc(fr, shot, box)
            i = int(np.argmax(s))
            t, score, rival, how = round(a + i / REFINE_FPS, 2), float(s[i]), -1.0, "near the hint"
        else:
            t, score, rival = self._search(shot, box, self.frames, self.times)
            span = (self.end or 0) - self.start
            if not (score >= MATCH_MIN_SCORE and score - rival >= MATCH_MARGIN) and 0 < span <= dense_max_sec:
                fr, ts = self._dense()
                if len(fr):
                    t2, s2, r2 = self._search(shot, box, fr, ts)
                    if s2 > score:
                        t, score, rival, how = t2, s2, r2, "every second"
        confident = score >= MATCH_MIN_SCORE and (near is not None or score - rival >= MATCH_MARGIN or score >= 0.9)
        logger.info(f"[Moments] Screenshot match at {t:.1f}s score={score:.2f} (rival {rival:.2f}, {how}, "
                    f"box {[int(v) for v in box]}) -> {'OK' if confident else 'weak'}")
        return {"time": t, "score": round(score, 3), "confident": bool(confident)}


def download_match_video(url: str, out_dir: Path, section: Optional[Tuple[float, Optional[float]]],
                         cookies_from_browser: Optional[str], cookies_file: Optional[str], job_id: Optional[str]) -> Optional[str]:
    """Link mode has no video yet: fetch a tiny (<=240p, video only) copy just for the frame search."""
    import yt_dlp
    from pipeline.downloader import download_with_retry_ladder
    out_dir.mkdir(parents=True, exist_ok=True)
    opts: Dict[str, Any] = {
        "format": "wv*[height>=144][height<=240]/bv*[height<=240]/wv*/worst",
        "outtmpl": str(out_dir / "match_%(id)s.%(ext)s"),
        "quiet": True, "no_warnings": True, "noprogress": True,
        "concurrent_fragment_downloads": 8,
    }
    if section:
        a, b = section
        opts["download_ranges"] = yt_dlp.utils.download_range_func(None, [(a or 0.0, b if b else float("inf"))])
        opts["force_keyframes_at_cuts"] = True   # else the file starts up to ~10 s early and every match is off
    try:
        download_with_retry_ladder(url, opts, cookies_from_browser, cookies_file, min_height=0, is_audio=True,
                                   job_id=job_id, log_prefix="[Moments]")
    except Exception as e:
        logger.warning(f"[Moments] Small video for screenshot matching failed: {e}")
        return None
    files = [p for p in out_dir.glob("match_*") if p.suffix.lower() not in (".part", ".ytdl")]
    return str(max(files, key=lambda p: p.stat().st_size)) if files else None


# ---------------------------------------------------------------------------------------------
# Everything together
# ---------------------------------------------------------------------------------------------

def resolve_moments(
    *,
    text: Optional[str],
    shots: Sequence[Dict[str, Any]],
    words: Sequence[Dict[str, Any]],
    video_dur: float,
    offset: float = 0.0,
    match_video: Optional[Callable[[], Optional[str]]] = None,
    match_video_offset: float = 0.0,
    ai_provider: Optional[str] = None,
    api_key: Optional[str] = None,
    progress: Optional[Callable[[str], None]] = None,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """
    -> (moments [{'time', 'end', 'note', 'how'}] in pipeline time (seconds from the analysed
    audio's start, i.e. video time minus `offset`), notes for the user).
    shots: [{'path', 'time' (hint, video time, optional), 'note'}].
    match_video: returns the video to search screenshots in (called only when needed); its
    time 0 is video time `match_video_offset`.
    """
    say = progress or (lambda _m: None)
    moments: List[Dict[str, Any]] = []
    notes: List[str] = []

    def add(t: float, end: Optional[float], note: str, how: str, label: str) -> None:
        a = t - offset
        b = (end - offset) if end is not None else None
        if a < -1 or (video_dur and a > video_dur + 1):
            notes.append(f"{label}: {_fmt(t)} is outside the part being clipped, skipped")
            return
        a = min(max(0.0, a), max(0.0, video_dur - 1)) if video_dur else max(0.0, a)
        if b is not None and video_dur:
            b = min(b, video_dur)
        moments.append({"time": round(a, 2), "end": round(b, 2) if b is not None and b > a + 1 else None,
                        "note": note, "how": how})

    for i, m in enumerate(parse_moments_text(text), 1):
        label = f"Moment \"{m['note'][:30]}\"" if m["note"] else f"Moment {i}"
        if m["time"] is not None:
            add(m["time"], m["end"], m["note"], "your time", label)
            continue
        hit = find_by_description(m["note"], words)
        if hit:
            add(hit[0] + offset, None, m["note"], f"found in the talk ({int(hit[1] * 100)}% of the words)", label)
        else:
            notes.append(f"{label}: no time given and those words weren't found in the talk, skipped")

    index: Optional[FrameIndex] = None
    tried_index = False
    for i, s in enumerate(shots, 1):
        path = Path(str(s.get("path") or ""))
        label = f"Screenshot {i}"
        shot = _load_shot(path) if path.is_file() else None
        if shot is None:
            notes.append(f"{label}: the image couldn't be opened, skipped")
            continue
        hint = parse_time(s.get("time"))
        note = str(s.get("note") or "").strip()[:120]
        how = ""
        if hint is None:
            say(f"Reading the time in screenshot {i} of {len(shots)}...")
            ai = ai_read_shot(path, ai_provider, api_key)
            if ai.get("time") is not None:
                hint, how = ai["time"], f"{ai['reader']} read {_fmt(ai['time'])} on the player"
            note = note or ai.get("description", "")
        if not tried_index:
            tried_index = True
            say("Indexing the video's frames to find your screenshots...")
            try:
                vid = match_video() if match_video else None
                if vid:
                    index = FrameIndex(vid)
            except Exception as e:
                logger.warning(f"[Moments] Frame index failed: {e}")
        if index is not None:
            say(f"Finding screenshot {i} of {len(shots)} in the video...")
            local_hint = (hint - match_video_offset) if hint is not None else None
            r = index.locate(shot, near=local_hint)
            if not r["confident"] and local_hint is not None:
                wide = index.locate(shot)                 # the hint may be off (other upload, trimmed file)
                if wide["confident"]:
                    r = wide
            if r["confident"] and r["time"] is not None:
                add(r["time"] + match_video_offset, None, note, f"frame match {int(r['score'] * 100)}%"
                    + (f", {how}" if how else ""), label)
                continue
        if hint is not None:
            add(hint, None, note, how or "your time", label)
        else:
            notes.append(f"{label}: couldn't find that frame in the video. Add the time it happens next to it")
    return moments, notes


def _fmt(sec: float) -> str:
    sec = int(max(0, round(sec)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def moments_to_highlights(moments: Sequence[Dict[str, Any]], words: Sequence[Dict[str, Any]], video_dur: float,
                          dmin: float, dmax: float, pre_sec: float = 6.0) -> List[Dict[str, Any]]:
    """
    A point moment gets a clip with build-up before it (opening on a hook line when there is
    one) and at least 2 s after it; a range is clipped exactly. Overlapping moments merge.
    """
    from pipeline.hook_finder import best_window
    out: List[Dict[str, Any]] = []
    for m in sorted(moments, key=lambda x: x["time"]):
        t, end = float(m["time"]), m.get("end")
        if end is not None:
            a, b = t, float(end)
            reason = "your range"
        else:
            lo = max(0.0, t - dmax + 2.0)
            hi = min(video_dur, t + dmax) if video_dur else t + dmax
            rel = [{**w, "start": float(w["start"]) - lo, "end": float(w["end"]) - lo}
                   for w in words if lo <= float(w.get("start", 0)) < hi]
            mt = t - lo
            pre = min(pre_sec, 0.4 * dmax)
            off, length, why = best_window(
                rel, hi - lo, dmin, dmax, must_include=mt, default_start=mt - pre,
                default_len=min(dmax, max(dmin, pre + 8.0)),
                start_limits=(max(0.0, mt - dmax + 2.5), max(0.0, mt - 1.5)))
            a, b = lo + off, lo + off + length
            reason = why
        if out and min(b, out[-1]["end"]) - max(a, out[-1]["start"]) > 0.5 * min(b - a, out[-1]["duration"]):
            prev = out[-1]
            lo, hi = min(prev["start"], a), max(prev["end"], b)
            if hi - lo <= max(dmax * 1.25, prev["duration"]):     # one clip that holds both moments
                prev["start"], prev["end"], prev["duration"] = round(lo, 2), round(hi, 2), round(hi - lo, 2)
                prev["title"] = prev["title"] if not m.get("note") else f"{prev['title']} / {m['note']}"[:80]
                continue
            a = max(a, prev["end"] - 2.0)                            # too long together: next clip, little overlap
            b = max(b, a + dmin)
        title = m.get("note") or "Your moment"
        out.append({
            "start": round(a, 2), "end": round(b, 2), "duration": round(b - a, 2),
            "score": 100.0, "title": title[:80], "source": "user_moment",
            "user_note": m.get("note") or "", "moment_how": m.get("how") or "",
            "transcript": " ".join(str(w.get("word", "")) for w in words if a <= float(w.get("start", 0)) < b)[:200],
            "hook_reason": f"your moment ({m.get('how') or 'picked by you'})" + (f"; {reason}" if reason and reason != "your range" else ""),
        })
    return out
