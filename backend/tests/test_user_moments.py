"""
Standalone test for pipeline/user_moments.py (run with the venv Python, one file at a time).
Text parsing always runs; the screenshot match needs FFmpeg and a video in storage/uploads
(or pass one as argv[1]). It grabs frames at known times, pastes them into a fake browser
window as JPEG "screenshots" and checks the matcher finds the time again.
"""
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import numpy as np

from pipeline.user_moments import (FrameIndex, find_by_description, moments_to_highlights, parse_moments_text,
                                   parse_time, resolve_moments)

ART = Path(__file__).resolve().parents[1] / "test_artifacts" / "user_moments"
ART.mkdir(parents=True, exist_ok=True)


def test_parse():
    assert parse_time("1:02:30") == 3750
    assert parse_time("12:30") == 750
    assert parse_time("1h2m30s") == 3750
    assert parse_time("45s") == 45
    assert parse_time("abc") is None
    m = parse_moments_text("1:02:30 he crashes the car\n12:00-12:45 the chase\nat 5:30 - funny fail\nthe part where he finds Miami\n-\n")
    assert [x["time"] for x in m] == [3750, 720, 330, None], m
    assert m[1]["end"] == 765 and m[0]["note"] == "he crashes the car" and m[2]["note"] == "funny fail", m
    assert m[3]["note"].startswith("the part where"), m
    words = [{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, w in enumerate(
        ("okay so we drive and " * 20 + "oh my god is that Miami look how big").split())]
    hit = find_by_description("the part where he finds Miami, so big", words)
    assert hit and abs(hit[0] - 52.5) < 1, hit
    hls = moments_to_highlights([{"time": 60.0, "end": None, "note": "x"}, {"time": 61.0, "end": None, "note": "y"},
                                 {"time": 200.0, "end": 230.0, "note": "range"}], words, 300.0, 10, 25)
    assert len(hls) == 2, hls
    a = hls[0]
    assert a["start"] <= 58.5 and a["end"] >= 62.0 and 10 <= a["duration"] <= 25.01, a
    assert hls[1]["start"] == 200.0 and hls[1]["end"] == 230.0
    print("parse / description / highlights: OK")


def fake_screenshot(video: str, t: float, out: Path) -> None:
    frame = ART / "frame.png"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", video, "-frames:v", "1", str(frame)], check=True)
    img = cv2.imread(str(frame))
    img = cv2.resize(img, (1280, int(1280 * img.shape[0] / img.shape[1])))
    canvas = np.full((img.shape[0] + 330, 1920, 3), 245, np.uint8)       # browser page
    cv2.rectangle(canvas, (0, 0), (1920, 80), (60, 60, 60), -1)          # tab bar
    cv2.putText(canvas, "youtube.com/watch?v=xyz", (40, 55), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (230, 230, 230), 2)
    canvas[110:110 + img.shape[0], 60:60 + img.shape[1]] = img
    cv2.rectangle(canvas, (1380, 110), (1880, 900), (200, 200, 200), -1)  # sidebar
    cv2.imwrite(str(out), canvas, [cv2.IMWRITE_JPEG_QUALITY, 70])


def test_match(video: str):
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video],
                               capture_output=True, text=True).stdout.strip())
    t0 = time.time()
    idx = FrameIndex(video)
    print(f"index: {len(idx.frames)} frames of {dur:.0f}s in {time.time() - t0:.1f}s")
    errs = []
    for frac in (0.17, 0.43, 0.71):
        t = round(dur * frac, 1)
        shot = ART / f"shot_{int(t)}.jpg"
        fake_screenshot(video, t, shot)
        t1 = time.time()
        r = idx.locate(cv2.imread(str(shot), cv2.IMREAD_GRAYSCALE))
        print(f"  shot at {t:.1f}s -> {r} ({time.time() - t1:.1f}s)")
        if r["confident"]:
            errs.append(abs(r["time"] - t))          # a confident answer must be right
        h = idx.locate(cv2.imread(str(shot), cv2.IMREAD_GRAYSCALE), near=t + 15)   # rough typed / AI time
        print(f"     with a hint 15 s off -> {h}")
        assert h["confident"] and abs(h["time"] - t) <= 1.0, h
    assert errs and max(errs) <= 1.0, errs
    # whole flow with a hint that is a bit off
    shot = ART / f"shot_{int(dur * 0.43)}.jpg"
    moments, notes = resolve_moments(text="0:05 opening", shots=[{"path": str(shot), "time": dur * 0.43 + 20}],
                                     words=[], video_dur=dur, match_video=lambda: video, ai_provider="none")
    print("  resolve:", moments, notes)
    assert len(moments) == 2 and abs(moments[1]["time"] - round(dur * 0.43, 1)) <= 1.0
    print("screenshot match: OK")


if __name__ == "__main__":
    test_parse()
    vid = sys.argv[1] if len(sys.argv) > 1 else None
    if not vid:
        rec = sorted((Path(__file__).resolve().parents[2] / "Clips").glob("*/full_recording.mp4"), key=lambda p: p.stat().st_size)
        rec = [p for p in rec if p.stat().st_size > 50e6]
        ups = rec[:1] or sorted((Path(__file__).resolve().parents[1] / "storage" / "uploads").glob("*.mp4"), key=lambda p: -p.stat().st_size)
        vid = str(ups[0]) if ups else None
    if vid:
        test_match(vid)
    else:
        print("no video found: screenshot match skipped")
