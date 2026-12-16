"""
Real-time chat spike detection for live clipping.

A "spike" is a moment where chat goes wild compared with that stream's own normal pace.
Rules (tuned from published chat-clipping practice: a rolling baseline, ~3x surges, people
counted once per window, raids / sub trains / bots ignored):

  * surge      - the number of DIFFERENT people chatting in 10 s jumps to >= 3x the stream's
                 normal pace (median of the last 5 minutes). One person spamming counts once.
  * explosion  - chat runs at >= 10 people per second (big chats) and at least 2x normal.
  * spam wave  - many different viewers send the same thing ("W", "KEKW", "😂😂", "bhai OP"):
                 >= 5 viewers and >= 35 % of everyone chatting, while chat is above normal;
                 or a mass wave (half of chat, and at least as many people as normally chat
                 in 6 s) even when chat is not faster than usual.
Bursts less than 15 s apart merge into one clip; the same spam word again within 3 minutes
(a chat campaign like "ps5 ps5") is skipped unless the new wave is clearly bigger.

Ignored: known bots (Nightbot, StreamElements, ...), raid / gifted-sub / follow notices, and
"sustained rises" (chat stays high for over a minute: a raid or a new normal, not a moment).

Timing: chat reacts a few seconds after the moment. Per-second counts locate the spike ONSET
(when chat starts to surge) and when it CALMS again; the clip runs from onset - pre_sec (5 s)
to calm + post_sec. The live session then fits that window to the clip-length setting.
"""

import re
import statistics
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from pipeline.chat_analyzer import HYPE_KEYWORDS
from pipeline.live_chat import ChatMessage

# Extra reaction words common in Hindi/Hinglish and general gaming chat.
EXTRA_HYPE = {
    "op": 1.5, "bhai": 0.8, "bro": 0.6, "pagal": 1.2, "mast": 1.0, "kya": 0.6,
    "gajab": 1.5, "jhakaas": 1.5, "bawal": 1.5, "lit": 1.2, "omg": 1.2, "wow": 1.0,
    "ez": 1.0, "noob": 0.8, "l": 0.8, "ratio": 1.0, "real": 0.6, "massive": 1.0,
    "kekw": 1.5, "lulw": 1.5, "omegalul": 1.5, "pog": 1.5, "pogchamp": 1.5, "poggers": 1.5,
    "monkas": 1.2, "monkaw": 1.2, "pepelaugh": 1.3, "icant": 1.3, "aware": 0.8, "sadge": 0.8,
}
HYPE_WORDS = {**HYPE_KEYWORDS, **EXTRA_HYPE}
HYPE_EMOJI = {
    "😂": 1.5, "🤣": 1.5, "💀": 1.5, "🔥": 1.2, "😭": 1.2, "😱": 1.5, "🤯": 1.5,
    "😳": 1.0, "👏": 0.8, "❤": 0.5, "🥵": 1.0, "😮": 1.0, "🗿": 1.0, "💯": 1.0, "👀": 0.8,
}

WINDOW_SEC = 10.0      # rolling window for rate / spam measurements
STEP_SEC = 2.0         # evaluation granularity
BASELINE_SEC = 300.0   # how much history forms "normal"
MAX_BURST_SEC = 60.0   # hot for longer than this = a raid / new normal, not a moment
MERGE_GAP_SEC = 15.0   # bursts closer than this are one moment -> one clip
REPEAT_SEC = 180.0     # the same spam word again within 3 min is a chat campaign, not a new moment

BOT_NAMES = {
    "nightbot", "streamelements", "streamlabs", "moobot", "fossabot", "wizebot", "botrixoficial",
    "sery_bot", "soundalerts", "pretzelrocks", "commanderroot", "kofistreambot", "own3d",
    "blerp", "lumiastream", "streamstickers", "kickbot", "botisimo",
}
# Platform / bot notices that flood chat without anything happening on stream.
NOTICE = re.compile(
    r"\b(raid(ing|ers?|ed)?|gifted|gift(ed)? (a )?sub|subscribed|resub|thanks? (for|4) (the )?(follow|sub|raid|bits)|"
    r"welcome (to the )?raiders?|just followed|new (follower|member)|became a member|hype train)\b",
    re.I,
)


def _is_emoji(ch: str) -> bool:
    return unicodedata.category(ch) == "So" or ord(ch) >= 0x1F000


def message_key(text: str) -> str:
    """
    Normalises a message so spam variants collapse to one key:
    'LMAO LMAO lmao' -> 'lmao', '😂😂😂😂' -> '😂', 'W W W' -> 'w', 'Wwwww' -> 'w'.
    """
    t = text.lower().strip()
    t = re.sub(r"@\S+", "", t)                       # mentions
    tokens = re.findall(r"[^\W\d_]+|\d+|[^\s\w]", t)  # words, numbers, single symbols/emoji
    tokens = [tok for tok in tokens if tok.strip() and not re.fullmatch(r"[.,!?'\"]", tok)]
    out: List[str] = []
    for tok in tokens:
        tok = re.sub(r"(.)\1{2,}", r"\1", tok)        # 'wwww' -> 'w', 'loool' -> 'lol'
        if not out or out[-1] != tok:
            out.append(tok)
    # whole message is one repeated unit -> that unit
    if out and all(o == out[0] for o in out):
        return out[0]
    return " ".join(out[:6])


def hype_score(text: str) -> float:
    low = text.lower()
    score = 0.0
    for w in re.findall(r"[^\W\d_]+", low):
        w = re.sub(r"(.)\1{2,}", r"\1\1", w)
        score += HYPE_WORDS.get(w, HYPE_WORDS.get(re.sub(r"(.)\1+", r"\1", w), 0.0))
    for ch in low:
        if ch in HYPE_EMOJI:
            score += HYPE_EMOJI[ch]
        elif _is_emoji(ch):
            score += 0.3
    if len(text) > 4 and text.isupper():
        score *= 1.25
    return min(score, 6.0)


def is_noise(m: ChatMessage) -> bool:
    """Bots and raid / sub / follow notices do not count as viewers reacting."""
    author = re.sub(r"[^a-z0-9_]", "", (m.author or "").lower())
    return author in BOT_NAMES or author.endswith("bot") or bool(NOTICE.search(m.text or ""))


@dataclass
class WindowStats:
    end: float
    count: int            # messages (after removing bots / notices)
    authors: int          # different people chatting: the rate that counts
    rate: float           # people per second (each person counted once per window)
    msg_rate: float       # raw messages per second (for display)
    top_key: str
    top_key_authors: int
    hype: float

    @property
    def spam_share(self) -> float:
        return self.top_key_authors / self.authors if self.authors else 0.0

    @property
    def intensity(self) -> float:
        return self.authors * (1.0 + 0.6 * self.spam_share) + 0.5 * self.hype


@dataclass
class Spike:
    peak_ts: float
    start_ts: float       # clip start: onset - pre_sec
    end_ts: float         # clip end: chat calms + post_sec
    score: float          # 0-10 for the UI badge
    label: str            # what chat was spamming
    reason: str           # "chat x4.2 (37 people)" / "'w' spammed by 37 viewers"
    message_count: int
    baseline_rate: float
    peak_rate: float
    onset_ts: float = 0.0     # when chat started to surge
    calm_ts: float = 0.0      # when chat calmed down again
    chatters: int = 0         # different people in the peak window
    kind: str = "chat"        # "chat" spike or "reaction" (the streamer reacting out loud)


@dataclass
class _Burst:
    first: float
    last_hot: float
    peak: WindowStats
    total_msgs: int = 0
    reasons: List[str] = field(default_factory=list)


class LiveSpikeDetector:
    def __init__(
        self,
        rate_multiplier: float = 3.0,
        spam_share: float = 0.35,
        min_messages: int = 6,
        min_authors: int = 5,
        cooldown_sec: float = 20.0,
        clip_pre_sec: float = 5.0,
        clip_post_sec: float = 2.0,
        settle_sec: float = 3.0,
        explosion_rate: float = 10.0,
    ):
        # A moment is only judged settle_sec after it happened, so chat that is delivered late
        # (YouTube batches, Kick polling) still counts. Use the collector's delivery_delay_sec.
        self.settle_sec = settle_sec
        self.rate_multiplier = rate_multiplier
        self.spam_share = spam_share
        self.min_messages = min_messages
        self.min_authors = min_authors
        self.cooldown_sec = cooldown_sec
        self.clip_pre_sec = clip_pre_sec
        self.clip_post_sec = clip_post_sec
        self.explosion_rate = explosion_rate
        self.started_at: Optional[float] = None
        self._evaluated_until: Optional[float] = None
        self._history_start: Optional[float] = None  # earliest moment we have chat history for
        self._history: List[WindowStats] = []
        self._burst: Optional[_Burst] = None
        self._last_end: float = float("-inf")
        self._recent: List[ChatMessage] = []
        self.current_rate = 0.0
        self.current_baseline = 0.0
        self.rejected: List[str] = []   # why bursts were not clipped (for the activity log / tests)
        self._held: Optional[Spike] = None          # finished spike waiting MERGE_GAP_SEC for a follow-up
        self._label_seen: Dict[str, tuple] = {}     # spam word -> (last time, biggest wave)

    # ------------------------------------------------------------------
    def _window(self, msgs: Sequence[ChatMessage], end: float) -> WindowStats:
        start = end - WINDOW_SEC
        win = [m for m in msgs if start <= m.ts < end]
        authors = {m.author for m in win}
        key_authors: Dict[str, set] = {}
        for m in win:
            key_authors.setdefault(message_key(m.text), set()).add(m.author)
        key_authors.pop("", None)
        if key_authors:
            top_key, top_set = max(key_authors.items(), key=lambda kv: len(kv[1]))
        else:
            top_key, top_set = "", set()
        return WindowStats(
            end=end, count=len(win), authors=len(authors), rate=len(authors) / WINDOW_SEC,
            msg_rate=len(win) / WINDOW_SEC, top_key=top_key, top_key_authors=len(top_set),
            hype=sum(hype_score(m.text) for m in win),
        )

    def _baseline(self, now: float) -> float:
        lo = now - BASELINE_SEC
        # History excludes the last 30 s so a burst in progress does not raise its own baseline.
        hist = [w.rate for w in self._history if lo <= w.end < now - WINDOW_SEC * 3]
        if len(hist) < 10:  # warm-up: not enough history yet, use an absolute floor
            return max(0.3, statistics.median(hist) if hist else 0.3)
        return max(0.1, statistics.median(hist))

    def _can_trigger(self, t: float) -> bool:
        """
        Only judge a moment once (a) it lies inside the recording, and (b) there are 60 s of chat
        history to compare against. Without a known normal pace, ordinary chatter, or the burst of
        recent messages YouTube replays on connect, looks like chat exploding.
        """
        in_recording = t - WINDOW_SEC / 2 >= (self.started_at if self.started_at is not None else t)  # 0.0 is a real start (VODs)
        warmed_up = self._history_start is not None and t - self._history_start >= 60.0
        return in_recording and warmed_up

    def _is_hot(self, w: WindowStats, baseline: float) -> Optional[str]:
        if w.count < self.min_messages or w.authors < self.min_authors:
            return None
        ratio = w.rate / baseline if baseline > 0 else 0.0
        if ratio >= self.rate_multiplier:
            return f"chat x{ratio:.1f} ({w.authors} people in 10 s)"
        if w.rate >= self.explosion_rate and ratio >= 2.0:
            return f"chat exploding: {w.rate:.0f} people/s"
        if (w.spam_share >= self.spam_share
                and w.top_key_authors >= self.min_authors and ratio >= 1.4):
            return f"'{w.top_key}' spammed by {w.top_key_authors} viewers"
        if w.spam_share >= 0.5 and w.top_key_authors >= max(10, 0.6 * baseline * WINDOW_SEC):
            return f"'{w.top_key}' spammed by {w.top_key_authors} viewers (mass wave)"
        return None

    # ------------------------------------------------------------------
    def update(self, msgs: Sequence[ChatMessage], now: float) -> List[Spike]:
        """Feed the full message list (sorted or not) and the current time; returns finished spikes."""
        if self.started_at is None:
            self.started_at = now
        horizon = now - self.settle_sec
        recent = [m for m in msgs if m.ts >= horizon - BASELINE_SEC - WINDOW_SEC and not is_noise(m)]
        self._recent = recent
        if self._evaluated_until is None:
            # Wait until the recording start has "settled" (late chat and any backlog the platform
            # replays on connect have arrived), then start from the oldest chat we have so the
            # backlog becomes baseline history instead of looking like a burst.
            if horizon < self.started_at:
                return []
            earliest = min((m.ts for m in recent), default=self.started_at)
            first_end = max(earliest + WINDOW_SEC, horizon - BASELINE_SEC)
            self._evaluated_until = min(first_end, self.started_at) - STEP_SEC
            self._history_start = self._evaluated_until + STEP_SEC
        out: List[Spike] = []
        t = self._evaluated_until + STEP_SEC
        while t <= horizon:
            w = self._window(recent, t)
            base = self._baseline(t)
            self.current_rate, self.current_baseline = w.msg_rate, base
            reason = self._is_hot(w, base) if self._can_trigger(t) else None
            if reason:
                if self._burst is None:
                    self._burst = _Burst(first=t, last_hot=t, peak=w)
                b = self._burst
                b.last_hot = t
                b.total_msgs = max(b.total_msgs, w.count)
                if reason.split(" ")[0] not in [r.split(" ")[0] for r in b.reasons]:
                    b.reasons.append(reason)
                if w.intensity > b.peak.intensity:
                    b.peak = w
                if t - b.first > MAX_BURST_SEC:
                    # Hot for over a minute: a raid, a new game or a bigger audience, not a moment.
                    self.rejected.append(f"sustained rise from {b.first:.0f} (over {MAX_BURST_SEC:.0f} s)")
                    self._burst = None
                    self._last_end = t + 30  # let the baseline catch up before judging again
            elif self._burst is not None and t - self._burst.last_hot >= 4.0:
                spike = self._finish(self._burst, base, recent)
                if spike:
                    out += self._hold(spike)
                self._burst = None
            if self._held is not None and self._burst is None and t - self._held.calm_ts > MERGE_GAP_SEC:
                out.append(self._held)
                self._held = None
            self._history.append(w)
            self._evaluated_until = t
            t += STEP_SEC
        cutoff = now - BASELINE_SEC - 60
        if self._history and self._history[0].end < cutoff:
            self._history = [w for w in self._history if w.end >= cutoff]
        return out

    def flush(self) -> List[Spike]:
        """Call when the stream ends: closes any burst still open and releases a held spike."""
        out: List[Spike] = []
        if self._burst is not None:
            spike = self._finish(self._burst, self.current_baseline or 0.5, self._recent)
            self._burst = None
            if spike:
                out += self._hold(spike)
        if self._held is not None:
            out.append(self._held)
            self._held = None
        return out

    def _hold(self, spike: Spike) -> List[Spike]:
        """Merges a spike into the held one when they are one moment; returns spikes to release."""
        h = self._held
        if h is not None and spike.onset_ts - h.calm_ts <= MERGE_GAP_SEC:
            h.calm_ts = max(h.calm_ts, spike.calm_ts)
            h.end_ts = max(h.end_ts, spike.end_ts)
            if spike.chatters > h.chatters:
                h.peak_ts, h.chatters, h.peak_rate, h.label = spike.peak_ts, spike.chatters, spike.peak_rate, spike.label
            h.score = max(h.score, spike.score)
            if spike.reason not in h.reason:
                h.reason = f"{h.reason}; {spike.reason}"[:160]
            self._last_end = max(self._last_end, h.end_ts)
            return []
        self._held = spike
        return [h] if h is not None else []

    # ------------------------------------------------------------------
    @staticmethod
    def _per_second(msgs: Sequence[ChatMessage], lo: float, hi: float) -> Dict[int, int]:
        """Different people chatting in each second of [lo, hi)."""
        seen: Dict[int, set] = {}
        for m in msgs:
            if lo <= m.ts < hi:
                seen.setdefault(int(m.ts), set()).add(m.author)
        return {s: len(a) for s, a in seen.items()}

    def _onset_and_calm(self, b: _Burst, baseline: float, msgs: Sequence[ChatMessage]):
        """When chat started to surge and when it calmed again, to the second (3 s smoothing)."""
        peak_s = int(b.peak.end - WINDOW_SEC / 2)
        lo = int(b.first - WINDOW_SEC - 6)
        hi = int(b.last_hot + 2)
        per = self._per_second(msgs, lo, hi + 3)
        r3 = lambda s: (per.get(s, 0) + per.get(s - 1, 0) + per.get(s - 2, 0)) / 3.0  # noqa: E731
        thr = max(1.8 * baseline, 0.6)
        # strongest second near the peak window, then walk out while chat stays above thr
        s_peak = max(range(int(b.peak.end - WINDOW_SEC), int(b.peak.end) + 1), key=r3, default=peak_s)
        s = s_peak
        while s - 1 >= lo + 2 and r3(s - 1) >= thr:
            s -= 1
        onset = float(s - 2)
        e = s_peak
        while e + 1 <= hi and r3(e + 1) >= thr:
            e += 1
        calm = float(e + 1)
        return onset, float(s_peak), calm

    def _finish(self, b: _Burst, baseline: float, msgs: Sequence[ChatMessage]) -> Optional[Spike]:
        onset, peak_ts, calm = self._onset_and_calm(b, baseline, msgs)
        if onset < self._last_end:
            self.rejected.append(f"overlaps the previous clip at {onset:.0f}")
            return None  # same moment chat is still reacting to; already clipped
        label = b.peak.top_key if b.peak.top_key_authors >= self.min_authors else "chat hype"
        if label != "chat hype":
            last_t, biggest = self._label_seen.get(label, (float("-inf"), 0))
            if onset - last_t < REPEAT_SEC and b.peak.top_key_authors < 1.5 * biggest:
                self._label_seen[label] = (onset, max(biggest, b.peak.top_key_authors))
                self.rejected.append(f"'{label}' again within {REPEAT_SEC:.0f} s (chat campaign) at {onset:.0f}")
                return None
            self._label_seen[label] = (onset, max(biggest, b.peak.top_key_authors))
        start = onset - self.clip_pre_sec
        end = calm + self.clip_post_sec
        self._last_end = end
        ratio = b.peak.rate / baseline if baseline > 0 else 1.0
        score = round(min(10.0, 4.5 + 0.7 * ratio + 2.5 * b.peak.spam_share), 1)
        return Spike(
            peak_ts=peak_ts, start_ts=start, end_ts=end, score=score, label=label,
            reason="; ".join(b.reasons[:2]), message_count=b.peak.count,
            baseline_rate=round(baseline, 2), peak_rate=round(b.peak.rate, 2),
            onset_ts=onset, calm_ts=calm, chatters=b.peak.authors,
        )
