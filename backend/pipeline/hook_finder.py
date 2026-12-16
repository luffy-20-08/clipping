"""
Hook-first clip start.

A short lives or dies in its first 3 seconds. Given the words of a stretch of video that is
longer than the clip, picks where the clip should START so that it opens on the strongest
hook line (a hook phrase, a question, a shout, a direct "you"/"wait"/"bro"), at the start of a
sentence rather than mid-word, and never on dead air or filler.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from core.config import HOOK_PAYOFF_KEYWORDS
from pipeline.highlight_detector import VIRAL_HOOKS_HIGH, VIRAL_HOOKS_MEDIUM

HOOK_WINDOW_SEC = 4.0      # the opening that has to grab the viewer
# Direct openers that make people stop scrolling.
OPENERS = ("wait", "bro", "yo", "no way", "listen", "look", "watch", "guys", "okay so", "dude", "what",
           "why", "how", "who", "you", "stop", "hold on", "oh my", "nah", "bruh", "chat")
FILLER_START = ("um", "uh", "ah", "er", "hmm", "and", "but", "so", "like", "or", "because", "then", "the")


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9' ]", "", str(t).lower()).strip()


def sentence_starts(words: List[Dict[str, Any]]) -> List[int]:
    """Indexes of words that begin a sentence (after . ! ? or a pause of 0.6 s+)."""
    out = []
    for i, w in enumerate(words):
        if i == 0:
            out.append(i)
            continue
        prev = words[i - 1]
        gap = float(w.get("start", 0)) - float(prev.get("end", 0))
        if str(prev.get("word", "")).strip().endswith((".", "!", "?")) or gap >= 0.6:
            out.append(i)
    return out


def hook_score(words: List[Dict[str, Any]], i: int) -> Tuple[float, str]:
    """How strong a hook the words starting at index i make in their first HOOK_WINDOW_SEC seconds."""
    t0 = float(words[i].get("start", 0))
    opening = [w for w in words[i:] if float(w.get("start", 0)) < t0 + HOOK_WINDOW_SEC]
    raw = " ".join(str(w.get("word", "")).strip() for w in opening)
    text = " " + _norm(raw) + " "
    first = _norm(words[i].get("word", ""))
    score, why = 0.0, ""

    for h in VIRAL_HOOKS_HIGH:
        if f" {h} " in text:
            score += 1.0
            why = why or f"'{h}'"
    for h in list(VIRAL_HOOKS_MEDIUM) + list(HOOK_PAYOFF_KEYWORDS):
        if f" {h} " in text:
            score += 0.35
            why = why or f"'{h}'"
    if any(text.startswith(f" {o} ") for o in OPENERS):
        score += 0.6
        why = why or "direct opener"
    if "?" in raw:
        score += 0.5
        why = why or "question"
    if "!" in raw:
        score += 0.35
        why = why or "exclamation"
    letters = [c for c in raw if c.isalpha()]
    if len(letters) >= 6 and sum(c.isupper() for c in letters) / len(letters) > 0.6:
        score += 0.4      # shouting
    # Talking right away keeps people; a slow trickle of words does not.
    score += min(0.5, len(opening) / (HOOK_WINDOW_SEC * 3.0) * 0.5)
    if first in FILLER_START:
        score -= 0.5
    return score, why


def best_window(
    words: List[Dict[str, Any]],
    span: float,
    min_len: float,
    max_len: float,
    must_include: Optional[float] = None,
    prefer_late: bool = False,
    default_start: Optional[float] = None,
    default_len: Optional[float] = None,
    start_limits: Optional[Tuple[float, float]] = None,
) -> Tuple[float, float, str]:
    """
    Picks the clip inside [0, span]: (start offset, length, reason).
    - Start: the strongest hook line (see hook_score), at a sentence start.
    - Length: anywhere in [min_len, max_len], ending where a line finishes (punctuation or a
      pause) and the talking is densest, so a short moment gives a short clip and a story that
      needs time gets it.
    must_include: a moment (e.g. the chat reaction) that stays in, at least 2 s before the end.
    With no hook: prefer_late starts as late as allowed (ends on the reaction), else default_start.
    start_limits: (earliest, latest) allowed start offset.
    """
    span = max(0.0, span)
    max_len = max(1.0, min(max_len, span))
    min_len = max(1.0, min(min_len, max_len))
    max_off = max(0.0, span - min_len)
    lo = 0.0
    if must_include is not None:
        lo = max(0.0, min(max_off, must_include + 2.0 - max_len))
        max_off = max(lo, min(max_off, must_include - 1.0))
    if start_limits:
        lo = max(lo, start_limits[0])
        max_off = max(lo, min(max_off, start_limits[1]))
    fallback = max(lo, span - max_len) if prefer_late else lo
    if default_start is not None:
        fallback = default_start
    fallback = min(max_off, max(lo, fallback))

    start, reason = fallback, ""
    if words and max_off - lo >= 0.5:
        best: Optional[Tuple[float, float, str]] = None
        for i in sentence_starts(words):
            off = max(0.0, float(words[i].get("start", 0)) - 0.25)   # a breath before the first word
            if off < lo - 0.01 or off > max_off + 0.01:
                continue
            sc, why = hook_score(words, i)
            if best is None or sc > best[0] + 1e-6:
                best = (sc, off, why)
        if best is not None and best[0] >= 0.6:   # otherwise nothing hooks: keep the default placement
            start = best[1]
            line = " ".join(str(w.get("word", "")).strip() for w in words if start <= float(w.get("start", 0)) < start + 2.5)
            reason = f"opens on a hook ({best[2] or 'strong line'}): \"{line[:50]}\""
    length = _best_length(words, start, span, min_len, max_len, must_include, default_len)
    return round(start, 2), round(length, 2), reason


def _best_length(words, start, span, min_len, max_len, must_include, default_len) -> float:
    room = span - start
    hi = min(max_len, room)
    lo = min(min_len, hi)
    if must_include is not None:
        lo = min(hi, max(lo, must_include + 2.0 - start))
    default = min(hi, max(lo, default_len if default_len else hi))
    inside = [w for w in words if start <= float(w.get("start", 0)) < start + hi]
    if lo >= hi - 0.5 or not inside:
        return default
    best: Optional[Tuple[float, float]] = None
    for j, w in enumerate(inside):
        end = float(w.get("end", 0)) + 0.4          # do not clip the last word
        length = end - start
        if length < lo - 0.01 or length > hi + 0.01:
            continue
        nxt = next((x for x in words if float(x.get("start", 0)) >= float(w.get("end", 0)) - 0.01 and x is not w), None)
        # Silence until the next word (or until the end of the recording) is a natural ending.
        gap = (float(nxt.get("start", 0)) if nxt else start + room) - float(w.get("end", 0))
        text = str(w.get("word", "")).strip()
        clean = text.endswith((".", "!", "?")) or gap >= 0.7
        if not clean:
            continue
        talk = sum(float(x.get("end", 0)) - float(x.get("start", 0)) for x in inside[: j + 1])
        # Dense talk, a clean pause after, a punchline; every extra second must earn its place.
        score = (talk / max(length, 1.0) + 0.4 * (gap >= 0.7) + 0.25 * text.endswith(("!", "?"))
                 - 0.01 * (length - lo))
        if best is None or score > best[0] + 1e-6:
            best = (score, length)
    return min(hi, max(lo, best[1])) if best else default


def best_start(words, span, length, must_include=None, prefer_late=False, default=None) -> Tuple[float, str]:
    """Fixed-length form of best_window: (start offset, reason)."""
    off, _, why = best_window(words, span, length, length, must_include, prefer_late, default, length)
    return off, why


def shift_words(words: List[Dict[str, Any]], shift: float, length: float) -> List[Dict[str, Any]]:
    """Words of the clip [shift, shift+length], re-timed to start at 0."""
    out = []
    for w in words:
        s, e = float(w.get("start", 0)) - shift, float(w.get("end", 0)) - shift
        if e > 0.05 and s < length - 0.05:
            out.append({**w, "start": round(max(0.0, s), 2), "end": round(min(length, e), 2)})
    return out
