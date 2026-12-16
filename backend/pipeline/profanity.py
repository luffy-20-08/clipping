"""
Profanity detection for the "Profanity Censor" option: subtitles show masked words (f***) and the
audio gets a bleep over each detected word (see video_processor's audio graph).

Covers common English swearing plus common Hindi/Hinglish abuse written in Latin script.
Matching is on whole words after lowercasing and stripping punctuation and repeated letters,
so "FUCKKK!!" and "Shit," are caught but "class" or "assume" are not.
"""

import re
from typing import Any, Dict, List, Tuple

_PROFANE_STEMS = {
    # English
    "fuck", "fucking", "fucked", "fucker", "fuckin", "motherfucker", "mf", "mfer",
    "shit", "shitty", "bullshit", "bitch", "bitches", "asshole", "ass", "dick", "dickhead",
    "cunt", "bastard", "pussy", "slut", "whore", "wtf", "stfu", "damn", "goddamn", "crap",
    "piss", "pissed", "cock", "prick", "twat", "wanker", "bollocks", "nigga", "nigger", "retard",
    "faggot", "fag",
    # Hindi / Hinglish (Latin script)
    "bc", "mc", "bsdk", "bhosdike", "bhosdi", "bhosda", "bhosdiwale", "chutiya", "chutiye",
    "chut", "madarchod", "maderchod", "behenchod", "bhenchod", "benchod", "gandu", "gaand",
    "gand", "lund", "lauda", "lavda", "loda", "randi", "harami", "haramkhor", "kutta", "kutte",
    "kamina", "kamine", "saala", "saale", "tatti", "jhatu", "chod", "chodu",
}


def _norm(token: str) -> str:
    t = re.sub(r"[^a-z]", "", token.lower())
    return re.sub(r"(.)\1{2,}", r"\1", t)  # "fuckkk" -> "fuck", keeps "ass"


def is_profane(token: str) -> bool:
    t = _norm(token)
    if not t:
        return False
    if t in _PROFANE_STEMS:
        return True
    # collapse doubled letters too ("shitt" -> "shit") but only for longer words
    t2 = re.sub(r"(.)\1+", r"\1", t)
    return len(t2) >= 4 and t2 in _PROFANE_STEMS


def mask(token: str) -> str:
    """'Fucking,' -> 'F******,' (keeps first letter and surrounding punctuation)."""
    m = re.match(r"^(\W*)(\w)(\w*)(\W*)$", token)
    if not m:
        return "*" * len(token)
    pre, first, rest, post = m.groups()
    return f"{pre}{first}{'*' * len(rest)}{post}"


def profane_intervals(words: List[Dict[str, Any]], pad: float = 0.05) -> List[Tuple[float, float]]:
    """(start, end) seconds of every profane word, for audio bleeping."""
    out = []
    for w in words:
        if is_profane(str(w.get("word", ""))):
            s = max(0.0, float(w.get("start", 0.0)) - pad)
            e = float(w.get("end", s)) + pad
            if e > s:
                out.append((round(s, 3), round(e, 3)))
    return out
