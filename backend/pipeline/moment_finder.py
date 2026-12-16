"""
Finds the moment a chat spike is reacting to.

Chat reacts AFTER the moment: viewers watch a few seconds behind the stream, then need time to
read and type. Measured on a past YouTube stream (T1 TENZ, 2:20-2:30), chat surged 10-13 s after
the loud moment it reacted to, and chat activity lagged the stream's loudness by about 18 s
overall. A clip that starts 5 s before the surge therefore opens after the moment has already
happened. So we look back from the surge for the loud burst (shout, laugh, explosion) and start
the clip a few seconds before THAT.
"""

import logging
import subprocess
from typing import Iterable, List, Optional

import numpy as np

logger = logging.getLogger("autoshorts.moment_finder")

HOP = 0.25          # seconds per loudness value
BURST_DB = 6.0      # a moment is at least this much louder than the surrounding talk
EDGE_DB = 3.0       # the burst starts where loudness first rises this much above normal


def loudness_db(media_path: str, start: float = 0.0, duration: Optional[float] = None) -> np.ndarray:
    """Loudness in dB every HOP seconds (8 kHz mono decode; cheap even for long files)."""
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, start):.3f}"]
    if duration:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += ["-i", str(media_path), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True, timeout=300).stdout
    x = np.frombuffer(raw, np.int16).astype(np.float32)
    n = int(8000 * HOP)
    if len(x) < n:
        return np.zeros(0)
    x = x[: len(x) // n * n].reshape(-1, n)
    return 20.0 * np.log10(np.sqrt((x ** 2).mean(axis=1)) + 1.0)


def _smooth(db: np.ndarray, sec: float = 1.0) -> np.ndarray:
    w = max(1, int(round(sec / HOP)))
    return np.convolve(db, np.ones(w) / w, mode="same") if len(db) else db


def find_moment(db: np.ndarray, search_from: float, search_to: float) -> Optional[float]:
    """
    Start (seconds into `db`) of the loud burst in [search_from, search_to] that chat most likely
    reacted to, or None when nothing there stands out from normal talk. Among bursts within 3 dB
    of the loudest, the LATEST wins: chat reacts to the most recent thing.
    """
    if not len(db):
        return None
    s = _smooth(db)
    a, b = max(0, int(search_from / HOP)), min(len(s), int(search_to / HOP) + 1)
    if b - a < 4:
        return None
    base_lo = max(0, a - int(30 / HOP))
    baseline = float(np.median(s[base_lo:b]))
    span = s[a:b]
    top = float(span.max())
    if top < baseline + BURST_DB:
        return None
    peak = a + int(np.nonzero(span >= top - 3.0)[0][-1])
    i = peak
    while i > base_lo and s[i - 1] > baseline + EDGE_DB:
        i -= 1
    return i * HOP


def chat_lag(chat_times: Iterable[float], db: np.ndarray, t0: float = 0.0, max_lag: int = 30) -> Optional[float]:
    """
    How many seconds chat activity trails the stream's loudness (cross-correlation over 0..max_lag).
    `chat_times` are on the same clock as `db` once `t0` (the time of db[0]) is subtracted.
    None when the match is too weak to trust (short or quiet sections).
    """
    per_sec = max(1, int(1 / HOP))
    n = len(db) // per_sec
    if n < 120:
        return None
    loud = db[: n * per_sec].reshape(n, per_sec).mean(axis=1)
    rate = np.zeros(n)
    for t in chat_times:
        k = int(t - t0)
        if 0 <= k < n:
            rate[k] += 1
    if rate.sum() < 50:
        return None
    sm = lambda v: np.convolve(v, np.ones(3) / 3, mode="same")
    z = lambda v: (v - v.mean()) / (v.std() + 1e-9)
    lz, rz = z(sm(loud)), z(sm(rate))
    corr: List[float] = [float(np.mean(lz[: n - lag] * rz[lag:])) for lag in range(0, max_lag + 1)]
    best = int(np.argmax(corr))
    if corr[best] < 0.1 or corr[best] < corr[0] + 0.03:
        return None
    return float(best)
