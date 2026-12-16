"""
Past live streams (VODs): chat replay and chat spikes.

YouTube keeps the chat of past live streams; yt-dlp downloads it as the "live_chat" subtitle
track (one JSON action per line, each with videoOffsetTimeMsec = seconds into the video).
Twitch and Kick replays are not available through yt-dlp, so those VODs are clipped from
the audio and talk instead (or from a chat log the user uploads).

Spikes are found with the same rules as live clipping (pipeline/live_spike_detector.py),
replayed over the chosen part of the video, so a past stream clips like a live one would have.
"""

import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pipeline.live_chat import ChatMessage

logger = logging.getLogger("autoshorts.vod_chat")


def parse_timestamp(value: Any) -> Optional[float]:
    """'1:02:03', '62:03', '3723', '1h2m3s', 3723 -> seconds. None/'' -> None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return max(0.0, float(value))
    s = str(value).strip().lower()
    if not s:
        return None
    if any(u in s for u in "hms") and not s.replace(".", "").isdigit():
        import re
        total = 0.0
        for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([hms])", s):
            total += float(num) * {"h": 3600, "m": 60, "s": 1}[unit]
        return total
    parts = s.split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        raise ValueError(f"'{value}' is not a time. Use hours:minutes:seconds, e.g. 1:05:30")
    total = 0.0
    for n in nums:
        total = total * 60 + n
    return total


def fetch_youtube_chat_replay(url: str, out_dir: Path, cookies_from_browser: Optional[str] = None,
                              cookies_file: Optional[str] = None) -> List[ChatMessage]:
    """Chat replay of a past YouTube live stream, timed in seconds into the video. [] if none."""
    import yt_dlp
    from pipeline.downloader import configure_cookies
    out_dir.mkdir(parents=True, exist_ok=True)
    opts: Dict[str, Any] = {
        "skip_download": True, "writesubtitles": True, "subtitleslangs": ["live_chat"],
        "outtmpl": str(out_dir / "vod_chat.%(ext)s"), "quiet": True, "no_warnings": True, "noprogress": True,
    }
    configure_cookies(opts, cookies_from_browser, cookies_file)
    t0 = time.time()
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])
    files = sorted(out_dir.glob("vod_chat*.live_chat.json"))
    if not files:
        return []
    msgs: List[ChatMessage] = []
    for line in files[0].read_bytes().splitlines():
        try:
            obj = json.loads(line)
        except Exception:
            continue
        rep = obj.get("replayChatItemAction") or {}
        try:
            offset = int(rep.get("videoOffsetTimeMsec")) / 1000.0
        except (TypeError, ValueError):
            continue
        for act in rep.get("actions") or []:
            r = ((act.get("addChatItemAction") or {}).get("item") or {}).get("liveChatTextMessageRenderer")
            if not r:
                continue
            parts = []
            for run in (r.get("message") or {}).get("runs", []):
                if "text" in run:
                    parts.append(run["text"])
                elif "emoji" in run:
                    em = run["emoji"]
                    eid = em.get("emojiId", "")
                    parts.append(eid if len(eid) <= 8 else ((em.get("shortcuts") or [eid])[0]))
            author = (r.get("authorName") or {}).get("simpleText", "viewer")
            msgs.append(ChatMessage(offset, " ".join(parts), author))
    msgs.sort(key=lambda m: m.ts)
    logger.info(f"[VOD chat] {len(msgs)} replay messages in {time.time() - t0:.0f}s")
    return msgs


def find_vod_spikes(msgs: List[ChatMessage], start: float, end: float, pre_sec: float, post_sec: float,
                    min_len: float, max_len: float) -> List[Dict[str, Any]]:
    """
    Chat spikes inside [start, end] of the video (seconds), with the live rules. Up to 5 minutes
    of chat before `start` is used as the normal pace. Returns highlight dicts whose start/end
    are relative to `start`: 5 s before chat surges until it calms, fitted to min/max length.
    """
    from pipeline.live_spike_detector import STEP_SEC, LiveSpikeDetector
    pool = [m for m in msgs if start - 300 <= m.ts <= end + 30]
    if len(pool) < 30:
        return []
    det = LiveSpikeDetector(clip_pre_sec=pre_sec, clip_post_sec=post_sec, settle_sec=0.0)
    det.started_at = start
    spikes = []
    i, now = 0, max(pool[0].ts, start - 300) + STEP_SEC
    seen: List[ChatMessage] = []
    while now <= end + 20:
        while i < len(pool) and pool[i].ts <= now:
            seen.append(pool[i])
            i += 1
        spikes += det.update(seen, now)
        now += STEP_SEC
    spikes += det.flush()
    out = []
    for s in spikes:
        a, b = s.start_ts, s.end_ts
        if b - a > max_len:
            b = a + max_len
        elif b - a < min_len:
            a = b - min_len
        a, b = max(start, a), min(end, b)
        if b - a < 5:
            continue
        out.append({
            "start": round(a - start, 2), "end": round(b - start, 2), "duration": round(b - a, 2),
            "score": s.score, "title": f"Chat reaction: {s.label}"[:60], "source": "chat_reaction",
            "chat_label": s.label, "chat_reason": s.reason, "transcript": "",
            "stream_time": time.strftime("%H:%M:%S", time.gmtime(s.onset_ts or s.peak_ts)),
            "onset": round((s.onset_ts or s.peak_ts) - start, 2), "peak": round(s.peak_ts - start, 2),
        })
    logger.info(f"[VOD chat] {len(out)} chat spike(s) between {start:.0f}s and {end:.0f}s; "
                f"skipped: {'; '.join(det.rejected[:3]) or 'none'}")
    return out


def start_at_moments(highlights: List[Dict[str, Any]], audio_path: str, pre_sec: float, lookback: float,
                     min_len: float, max_len: float) -> List[Dict[str, Any]]:
    """
    Chat replay times are when messages were sent, after viewers saw the moment (measured 9-14 s
    later). Moves each chat clip to start `pre_sec` before the loud moment chat reacted to; times
    are seconds into `audio_path` (the downloaded part of the stream).
    """
    from pipeline.moment_finder import find_moment, loudness_db
    try:
        db = loudness_db(audio_path)
    except Exception as e:
        logger.warning(f"[VOD chat] Could not read loudness to find the moments: {e}")
        return highlights
    out: List[Dict[str, Any]] = []
    prev_end = 0.0
    for h in sorted(highlights, key=lambda x: x["start"]):
        h = dict(h)
        onset = float(h.get("onset", h["start"] + pre_sec))
        m = find_moment(db, max(0.0, onset - lookback), onset)
        a, b = float(h["start"]), float(h["end"])
        if m is not None:
            h["moment"] = round(m, 2)
            h["moment_reason"] = h["hook_reason"] = f"starts on the moment chat reacted to ({onset - m:.0f} s before chat surged)"
            a = min(a, max(0.0, m - pre_sec))
            if b - a > max_len:
                b = a + max_len
        if b - a < min_len:
            a = max(0.0, b - min_len)
        if a < prev_end:            # never overlap the previous clip
            a = prev_end
            if b - a < min(min_len, 5.0):
                continue
        h["start"], h["end"], h["duration"] = round(a, 2), round(b, 2), round(b - a, 2)
        out.append(h)
        prev_end = b
    logger.info(f"[VOD chat] Moments found for {sum(1 for h in out if 'moment' in h)} of {len(out)} chat clip(s)")
    return out
