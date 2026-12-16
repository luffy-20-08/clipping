"""
Streamer reactions: moments where the streamer reacts out loud (shouts, screams, laughs, "OH MY
GOD", "NO WAY", "WHAT") to something new in the game, whether or not chat explodes.

1. Loudness: a burst at least BURST_DB louder than the streamer's normal level (median of the
   last BASELINE_SEC) for at least MIN_BURST_SEC. Cheap; runs on the recorded audio only.
2. Confirmation: the burst is transcribed (a few seconds around it). Game noise (gunfire,
   explosions, music) has no reaction words, so it scores low; a streamer reacting does.
3. The reaction lasts until the loudness settles back to normal and the excited talk stops; the
   clip covers the lead-up before the burst and that whole reaction.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import numpy as np

from pipeline.moment_finder import HOP, _smooth

BASELINE_SEC = 120.0      # the streamer's normal level: median loudness of the last 2 minutes
BURST_DB = 8.0            # a reaction is at least this much louder than normal
MIN_BURST_SEC = 0.75      # ... for at least this long (a single bang is shorter)
SETTLE_DB = 3.0           # the reaction is over once loudness stays within this of normal ...
SETTLE_SEC = 4.0          # ... for this long
MERGE_SEC = 6.0           # a burst starting this soon after the last one ends is the same reaction
MAX_REACTION_SEC = 25.0   # a reaction is the burst and its aftermath, not minutes of loud play

# What streamers shout when something surprises, amazes, scares or cracks them up. Swearing and
# "dude"/"bro" are everyday talk for most streamers, so they barely count on their own.
STRONG_PHRASES = [
    "oh my god", "oh my gosh", "omg", "no way", "what the", "wtf", "holy", "let's go", "lets go",
    "are you serious", "are you kidding", "you're kidding", "oh no", "hell no", "hell yeah", "no no no",
    "what is that", "what was that", "look at this", "look at that", "did you see", "i can't believe",
    "this is insane", "that's insane", "this is crazy", "that's crazy", "insane", "unbelievable",
    "wait what", "wait wait", "oh shit", "sheesh", "clip that", "clip it", "go go go", "nooo", "yesss",
    "wow", "whoa", "woah", "yo what", "bro what", "what happened", "how did", "it's so", "beautiful",
    "first time", "never seen",
    # Hinglish (Indian streamers; captions come out in Latin letters)
    "kya baat hai", "arre bhai", "arey bhai", "oh bhai", "bhai bhai", "ye kya", "kya hai ye", "kya scene hai",
    "maza aa gaya", "mazaa aa gaya", "pagal", "bawaal", "zabardast", "dekho dekho", "abe", "kya mast",
    "kya hua", "mar gaya", "gaya bhai", "nahi nahi", "haan haan",
]
# Discovering something new (a new game, map, feature): "is that Miami?", "look how big it is",
# "the water looks so good", "did I just...". Medium weight: on their own, with a loud voice.
DISCOVERY_PHRASES = [
    "look how", "looks so", "look at the", "is that a", "is that the", "is that", "did i just", "did he just",
    "am i in", "wait am i", "how big", "so good", "so realistic", "realistic", "graphics", "cinematic",
    "the detail", "details", "you can", "they added", "we got a", "we have a", "can i", "first mission", "first ever",
    "it's huge", "is huge", "so big", "beautiful", "gorgeous", "the water", "the map", "never seen",
    "new", "that's sick", "so sick", "so cool", "that's cool", "how do i", "where am i",
]
WEAK_PHRASES = ["dude", "bruh", "shit", "fuck", "damn", "huh", "run", "help", "crazy", "yo", "bro",
                "what", "are you"]
_LAUGH = re.compile(r"\b(ha(ha)+|he(he)+|lol|lmao|laugh\w*)\b", re.I)
_REPEAT = re.compile(r"\b(\w+)([\s,!.]+\1\b){2,}", re.I)      # "no no no", "go go go", "what what what"


@dataclass
class Burst:
    onset: float            # seconds (same clock as the loudness array + t0)
    peak: float
    end: float              # when the reaction settles
    lift_db: float          # how much louder than normal at the peak
    score: float = 0.0
    words: List[Dict[str, Any]] = field(default_factory=list)
    reason: str = ""


def find_bursts(db: np.ndarray, t0: float = 0.0, baseline_db: Optional[float] = None,
                min_start: float = 0.0) -> List[Burst]:
    """Loud bursts in a loudness array (moment_finder.loudness_db) starting at time t0."""
    if not len(db):
        return []
    s = _smooth(db, 0.5)
    n_base = int(BASELINE_SEC / HOP)
    out: List[Burst] = []
    i = max(int(min_start / HOP), 1)
    min_len = int(MIN_BURST_SEC / HOP)
    settle = int(SETTLE_SEC / HOP)
    while i < len(s):
        lo = max(0, i - n_base)
        base = baseline_db if baseline_db is not None else float(np.median(s[lo:i])) if i - lo >= 20 else None
        if base is None or s[i] < base + BURST_DB:
            i += 1
            continue
        j = i
        while j < len(s) and s[j] >= base + BURST_DB - 2.0:
            j += 1
        if j - i < min_len:
            i = j + 1
            continue
        onset = i
        while onset > lo and s[onset - 1] > base + SETTLE_DB:      # where the rise began
            onset -= 1
        peak = i + int(np.argmax(s[i:j]))
        # the reaction is over when loudness stays near normal for SETTLE_SEC
        k, calm = j, 0
        while k < len(s) and calm < settle:
            calm = calm + 1 if s[k] < base + SETTLE_DB else 0
            k += 1
        end = min(k - calm, peak + int(MAX_REACTION_SEC / HOP))
        b = Burst(onset=t0 + onset * HOP, peak=t0 + peak * HOP, end=t0 + end * HOP,
                  lift_db=round(float(s[peak] - base), 1))
        if out and b.onset - out[-1].end < MERGE_SEC and b.peak - out[-1].onset < MAX_REACTION_SEC + 10:
            prev = out[-1]
            prev.end = max(prev.end, b.end)
            if b.lift_db > prev.lift_db:
                prev.peak, prev.lift_db = b.peak, b.lift_db
        else:
            out.append(b)
        i = max(j, int((b.end - t0) / HOP)) + 1
    return out


def score_reaction(burst: Burst, words: List[Dict[str, Any]]) -> Burst:
    """
    Scores a burst from what was said around it (words with absolute start/end). Reaction
    phrases, laughter, repeated words and shouting score; silence under the burst (game noise)
    does not. Also moves the end to when the excited talk stops.
    """
    near = [w for w in words if burst.onset - 2.0 <= float(w["start"]) <= burst.end + 1.0]
    # What is said right at the burst decides; the rest of the reaction is context.
    core = [w for w in near if burst.onset - 3.0 <= float(w["start"]) <= min(burst.end, burst.peak + 8.0)]
    text = " ".join(str(w.get("word", "")) for w in core)
    low = " " + re.sub(r"[^\w' ]+", " ", text.lower()) + " "
    strong = [p for p in STRONG_PHRASES if f" {p} " in low]
    strong = [p for p in strong if not any(p != q and p in q for q in strong)]   # "what" inside "what the"
    found = [p for p in DISCOVERY_PHRASES if f" {p.strip()} " in low and p not in strong]
    found = [p for p in found if not any(p != q and p.strip() in q for q in found + strong)]
    weak = [p for p in WEAK_PHRASES if f" {p} " in low]
    score = 0.0
    reasons = []
    if strong:
        score += min(3.0, 1.3 * len(strong))
        reasons.append("says " + ", ".join(f"'{h}'" for h in strong[:3]))
    if found:
        score += min(2.0, 1.0 * len(found))
        reasons.append("discovering: " + ", ".join(f"'{h.strip()}'" for h in found[:3]))
    if weak:
        score += min(0.6, 0.3 * len(weak))
    if _LAUGH.search(text):
        score += 1.5
        reasons.append("laughing")
    if _REPEAT.search(text):
        score += 1.0
        reasons.append("repeats it")
    bangs = text.count("!") + sum(1 for w in core if str(w.get("word", "")).strip("!?.,").isupper()
                                  and len(str(w.get("word", "")).strip("!?.,")) > 1)
    if bangs:
        score += min(1.5, 0.5 * bangs)
        reasons.append("shouting")
    burst_words = [w for w in core if burst.onset - 0.5 <= float(w["start"]) <= burst.end]
    if not burst_words:
        score -= 2.0                      # loud but nobody talking: game sound, music, a bang
        reasons.append("no talking (game sound?)")
    score += min(2.0, max(0.0, (burst.lift_db - BURST_DB) / 4.0))
    burst.score = round(score, 2)
    burst.reason = "; ".join(reasons) or f"{burst.lift_db:.0f} dB louder than normal"
    burst.words = near
    # the reaction runs until the excited talk stops (a pause of 1.5 s), not just the loudness
    talk_end = burst.end
    after = [w for w in near if float(w["end"]) >= burst.end]
    for a, b in zip(after, after[1:]):
        if float(b["start"]) - float(a["end"]) > 1.5:
            talk_end = max(talk_end, float(a["end"]))
            break
    else:
        if after:
            talk_end = max(talk_end, float(after[-1]["end"]))
    burst.end = min(talk_end, burst.peak + MAX_REACTION_SEC)
    return burst


REACTION_MIN_SCORE = 2.5   # needs real reaction talk (a phrase + shouting, laughter, ...), not just loudness


PICK_GAP_SEC = 60.0   # at most one streamer-reaction clip per minute: the best one


def pick_reactions(bursts: List[Burst], min_score: float = None, gap: float = PICK_GAP_SEC) -> List[Burst]:
    """The strongest reactions, best first, never two within `gap` seconds; returned in time order."""
    min_score = REACTION_MIN_SCORE if min_score is None else min_score
    chosen: List[Burst] = []
    for b in sorted((b for b in bursts if b.score >= min_score), key=lambda b: -b.score):
        if all(abs(b.peak - c.peak) >= gap for c in chosen):
            chosen.append(b)
    return sorted(chosen, key=lambda b: b.onset)


def scan_recording(recorder, scan_from: float, scan_to: float, rec0: float, work_dir, transcribe,
                   handled: List[float], log=None):
    """
    Live: the reactions in [scan_from, scan_to] (wall clock) of a LiveRecorder. Loudness comes from
    the audio only; every loud burst is transcribed (about 30 s around it) and scored. A burst still
    going at scan_to is left for the next scan. Returns (confirmed reactions, next scan_from);
    `handled` (burst onsets already judged) is updated in place.
    """
    from pathlib import Path
    from pipeline.moment_finder import loudness_db
    if scan_to - scan_from < 20:
        return [], scan_from
    work_dir = Path(work_dir)
    wav = work_dir / "reaction_probe.wav"
    t0 = recorder.audio_wav(max(rec0, scan_from - BASELINE_SEC), scan_to, wav)
    if t0 is None:
        return [], scan_from
    try:
        db = loudness_db(str(wav))
    finally:
        wav.unlink(missing_ok=True)
    next_from = scan_to - 15.0
    confirmed: List[Burst] = []
    for b in find_bursts(db, t0, min_start=scan_from - t0):
        if b.end >= scan_to - SETTLE_SEC - 1.0:          # still reacting: judge it next time
            next_from = min(next_from, b.onset - 1.0)
            break
        if any(abs(b.onset - h) < 3.0 for h in handled):
            continue
        handled.append(b.onset)
        del handled[:-50]
        talk = work_dir / "reaction_talk.wav"
        w0 = recorder.audio_wav(b.onset - 6.0, min(scan_to, b.end + 8.0), talk)
        if w0 is None:
            continue
        try:
            words = transcribe(str(talk))
        finally:
            talk.unlink(missing_ok=True)
        words = [{**w, "start": w0 + float(w["start"]), "end": w0 + float(w["end"])} for w in words]
        score_reaction(b, words)
        if log:
            log(b, " ".join(str(w.get("word", "")) for w in b.words if b.onset - 1 <= w["start"] <= b.peak + 5))
        if b.score >= REACTION_MIN_SCORE:
            confirmed.append(b)
    return confirmed, max(scan_from, next_from)
