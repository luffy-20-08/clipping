"""
Hook in the first second: a 1.2 s teaser of the clip's biggest moment is put in front of it.

Live and chat clips start several seconds before the moment (so viewers see the lead-up), which
means the payoff is not in the first second, where short-form viewers decide to keep watching.
The teaser shows the payoff first (a "cold open"), then the clip plays from its lead-up as before.
Only clips with a clear loud peak get one, and none when the peak is already at the start.
"""

import logging
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np

from pipeline.moment_finder import HOP, _smooth, loudness_db

logger = logging.getLogger("autoshorts.teaser")

TEASER_SEC = 1.2
MIN_LIFT_DB = 6.0        # the peak must stand out from the clip's normal level
SKIP_IF_PEAK_BEFORE = 2.0  # the payoff is already in the opening seconds


def find_peak(path: Path) -> Optional[float]:
    """Start (seconds) of the clip's loudest burst, or None when nothing stands out."""
    db = loudness_db(str(path))
    if len(db) < int(6 / HOP):
        return None
    s = _smooth(db, 1.0)
    base = float(np.median(s))
    edge = int(1.0 / HOP)                     # ignore the very last second (fade / cut)
    i = int(np.argmax(s[: len(s) - edge]))
    if s[i] < base + MIN_LIFT_DB:
        return None
    while i > 0 and s[i - 1] > base + MIN_LIFT_DB / 2:   # back to where the burst begins
        i -= 1
    return i * HOP


def add_teaser(clip: Path) -> Optional[Dict[str, Any]]:
    """Rewrites `clip` with a teaser of its peak in front. Returns {"teaser_sec", "from"} or None."""
    from pipeline.video_processor import get_best_video_encoder
    peak = find_peak(clip)
    if peak is None or peak < SKIP_IF_PEAK_BEFORE:
        return None
    a = max(0.0, peak - 0.25)
    b = a + TEASER_SEC
    graph = (
        f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[tv];"
        f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,afade=t=out:st={TEASER_SEC - 0.12:.2f}:d=0.12[ta];"
        "[0:v]setpts=PTS-STARTPTS[mv];[0:a]asetpts=PTS-STARTPTS[ma];"
        "[tv][ta][mv][ma]concat=n=2:v=1:a=1[v][au]"
    )
    tmp = clip.with_name(clip.stem + "_teaser.mp4")
    codec, enc_args = get_best_video_encoder()

    def run(vargs):
        return subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-filter_complex", graph,
                               "-map", "[v]", "-map", "[au]", *vargs, "-pix_fmt", "yuv420p",
                               "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(tmp)],
                              capture_output=True, text=True, timeout=600)

    res = run(["-c:v", codec, *enc_args])
    if res.returncode != 0 and codec != "libx264":
        res = run(["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"])
    if res.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 50_000:
        logger.warning(f"Teaser for {clip.name} skipped: {res.stderr.strip()[-200:]}")
        tmp.unlink(missing_ok=True)
        return None
    tmp.replace(clip)
    return {"teaser_sec": TEASER_SEC, "from": round(peak, 1)}
