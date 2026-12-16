"""
Who is speaking, for clips with several people on camera, so each speaker's captions get their own
colour (and their cam panel a border in the same colour).

Visual speaker detection: the person talking is the one whose mouth moves. For every cam the
mouth region (lower part of their face box) is sampled at ~10 fps and its frame-to-frame change is
measured, normalised by that cam's own typical level (cams differ in noise, size and lighting).
Each spoken word goes to the cam whose mouth moved most during it (with a margin over the
runner-up); words are then grouped into turns at pauses and each turn takes its majority speaker,
so one sentence does not flicker between colours.
"""

import logging
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

logger = logging.getLogger("autoshorts.speakers")

# Caption colours per speaker, in cam reading order (top-left first). Distinct and readable on video.
SPEAKER_COLORS = ["#FFE600", "#00E5FF", "#FF4FA3", "#7CFF4F", "#FF9F1C", "#B388FF"]
SAMPLE_FPS = 10.0
TURN_PAUSE = 0.6


def _mouth_motion(video_path: str, start: float, duration: float, cams) -> Optional[np.ndarray]:
    """(frames x cams) normalised mouth-motion energy, plus the sample times."""
    import cv2
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return None
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, int(round(fps / SAMPLE_FPS)))
    first, last = int(start * fps), int((start + duration) * fps)
    cap.set(cv2.CAP_PROP_POS_FRAMES, first)
    # Fixed mouth region per cam: lower part of the face box, a little wider than the face.
    # (Tested: tracking the face per frame or subtracting head movement both did worse on a real
    # OME.TV clip - new random-chat partners and animated talkers fooled them.)
    regions = []
    for c in cams:
        fx, fy, fw, fh = c.face
        regions.append((int(fx - 0.1 * fw), int(fy + 0.55 * fh), int(fw * 1.2), int(fh * 0.55)))
    prev, rows, times = None, [], []
    idx = first
    while idx < last:
        ok, fr = cap.read()
        if not ok:
            break
        if (idx - first) % step == 0:
            gray = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
            h, w = gray.shape
            crops = []
            for (x, y, rw, rh) in regions:
                x0, y0 = max(0, x), max(0, y)
                crop = gray[y0:min(h, y + rh), x0:min(w, x + rw)]
                crops.append(cv2.resize(crop, (32, 16)).astype(np.float32) if crop.size else np.zeros((16, 32), np.float32))
            if prev is not None:
                rows.append([float(np.abs(a - b).mean()) for a, b in zip(crops, prev)])
                times.append((idx - first) / fps)
            prev = crops
        idx += 1
    cap.release()
    if len(rows) < 5:
        return None
    m = np.array(rows)
    m = m / (np.median(m, axis=0, keepdims=True) + 1e-3)   # each cam relative to its own normal
    return np.column_stack([np.array(times), m])


def attribute_speakers(video_path: str, start: float, duration: float, cams: Sequence[Any],
                       words: Sequence[Dict[str, Any]]) -> List[Optional[int]]:
    """Speaker index (into cams) for every word, or None when it cannot be told."""
    if len(cams) < 2 or not words:
        return [None] * len(words)
    data = _mouth_motion(video_path, start, duration, cams)
    if data is None:
        return [None] * len(words)
    t, m = data[:, 0], data[:, 1:]

    raw: List[Optional[int]] = []
    for w in words:
        s, e = float(w.get("start", 0)) - 0.1, float(w.get("end", 0)) + 0.1
        sel = (t >= s) & (t <= e)
        if sel.sum() == 0:
            raw.append(None)
            continue
        energy = m[sel].mean(axis=0)
        order = np.argsort(energy)[::-1]
        raw.append(int(order[0]) if energy[order[0]] > 1.15 * max(energy[order[1]], 1e-3) else None)

    # Turns: words separated by short pauses belong to one speaker (majority vote).
    out: List[Optional[int]] = [None] * len(words)
    turn: List[int] = []

    def close(turn_idx: List[int]):
        votes = [raw[i] for i in turn_idx if raw[i] is not None]
        who = max(set(votes), key=votes.count) if votes else None
        for i in turn_idx:
            out[i] = who

    for i, w in enumerate(words):
        if turn and float(w.get("start", 0)) - float(words[turn[-1]].get("end", 0)) > TURN_PAUSE:
            close(turn)
            turn = []
        turn.append(i)
    if turn:
        close(turn)
    # Unknown turns inherit the previous speaker (keeps colours stable).
    last = None
    for i in range(len(out)):
        if out[i] is None:
            out[i] = last
        last = out[i]
    found = sorted({s for s in out if s is not None})
    logger.info(f"Speakers: {len(found)} of {len(cams)} people talk in this clip; "
                f"words per speaker {[sum(1 for s in out if s == k) for k in range(len(cams))]}")
    return out
