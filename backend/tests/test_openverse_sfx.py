"""Openverse sound effects: licence filter, search limit, saved searches, conversion, use in clips.

Fake API answers, temporary storage, real FFmpeg; makes no network calls.
Run: .\\backend\\venv\\Scripts\\python.exe backend\\tests\\test_openverse_sfx.py
"""
import importlib
import io
import json
import os
import sys
import tempfile
import urllib.error
import wave
from pathlib import Path

import numpy as np

tmp = Path(tempfile.mkdtemp(prefix="openverse_"))
os.environ["BACKEND_BASE_DIR"] = str(tmp / "backend")
os.environ["CLIPS_DIR"] = str(tmp / "Clips")
os.environ.pop("OPENVERSE_CLIENT_ID", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pipeline.openverse_sfx as ov  # noqa: E402
import pipeline.sound_library as sl  # noqa: E402


def wav(seconds, level=0.2, lead=0.5):
    """A quiet tone after `lead` seconds of silence."""
    t = np.arange(int(seconds * 44100)) / 44100
    x = np.concatenate([np.zeros(int(lead * 44100)), level * np.sin(2 * np.pi * 440 * t)])
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setparams((1, 2, 44100, 0, "NONE", ""))
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    return b.getvalue()


def hit(i, title="Punch", **kw):
    return {"id": f"id{i}", "title": title, "creator": f"c{i}", "license": "cc0", "url": f"https://x.test/{i}",
            "duration": 1000, "mature": False, "source": "freesound", "foreign_landing_url": "https://x.test/p", **kw}


RESULTS = [hit(1, license="by"), hit(2, title="Piano"), hit(3, duration=60000), hit(4), hit(5, creator="c4"),
           hit(6), hit(7), hit(8), hit(9, mature=True)]
calls = {"search": 0}
limited = {"on": False}


def fake_open(url, data=None, token=None, limit=0):
    if "/audio/?" in url:
        calls["search"] += 1
        assert "license=cc0" in url
        if limited["on"]:
            raise urllib.error.HTTPError(url, 429, "slow down", {"Retry-After": "7200"}, None)
        return json.dumps({"results": RESULTS}).encode()
    if url.endswith("/6"):
        return b"not audio"
    if url.endswith("/7"):
        return wav(1, level=0.0)   # silent
    return wav(4)


ov._open = fake_open

assert [r["id"] for r in ov.choose("punch", RESULTS)] == ["id4", "id6", "id7", "id8", "id5"]
print("ok  only CC0, fitting title and length; different creators first")

assert ov.main(["punch"]) == 0
files = sorted(p.name for p in (ov.SFX_DIR / "punch").iterdir())
assert files == ["id4.wav", "id5.wav", "id8.wav"], files
assert set(json.loads(ov.CREDITS.read_text(encoding="utf-8"))) == {f"punch/{f}" for f in files}
print("ok  downloads 3, skips broken and silent files, keeps credits")

with wave.open(str(ov.SFX_DIR / "punch" / "id4.wav")) as w:
    assert (w.getframerate(), w.getnchannels()) == (48000, 2)
    x = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, 2)[:, 0] / 32768
assert len(x) / 48000 <= 1.51
assert 0.8 < np.abs(x).max() < 0.93
assert np.abs(x[:480]).max() > 0.1, "leading silence must be gone"
assert np.abs(x[-48:]).max() < 0.05, "must fade out"
print("ok  trimmed, levelled, faded, 48 kHz stereo")

n = calls["search"]
(ov.SFX_DIR / "punch" / "id5.wav").unlink()
limited["on"] = True
assert ov.main(["punch", "siren", "slap"]) == 1
assert calls["search"] == n + 1, "saved search reused; stops at the first 429 without retrying"
assert (ov.SFX_DIR / "punch" / "id5.wav").exists()
print("ok  stops at the search limit, and still uses saved searches")

importlib.reload(sl)
assert "punch" in sl.SFX_KINDS and "siren" not in sl.SFX_KINDS
assert len(sl.sfx_pool("punch")) == 3 and len(sl.sfx_pool("whoosh")) == 3
assert set(ov.KINDS) == set(sl.RECORDED_SFX) | (set(ov.KINDS) & set(sl.BUILTIN_SFX))
assert all(k in sl.SFX_VOLUME for k in sl.RECORDED_SFX + sl.BUILTIN_SFX)
assert all(k in sl.RECORDED_SFX for v in sl.RECORDED_ACCENTS.values() for k in v)
labels = (Path(__file__).resolve().parents[2] / "frontend/src/components/StudioEditor.tsx").read_text(encoding="utf-8")
assert all(f"{k}: '" in labels for k in sl.RECORDED_SFX)
print("ok  only kinds with a file are offered; volumes and labels exist")

sl.ensure_library = lambda: None
used = set()
for i in range(30):
    plan = sl.plan_clip_audio(job_id="j", clip_key=f"k{i}", duration=20, words=[{"word": "insane", "start": 5.0, "end": 5.3}],
                              hl={}, scene=None, peaks=[], cut_points=[], music=False, sfx_on=True, mood_choice="gaming")
    used |= {k for _, _, _, k in plan.sfx}
assert "punch" in used and "cash_register" not in used, used
from pipeline.studio import resolve_sounds  # noqa: E402
assert len(resolve_sounds([{"kind": "punch", "at": 1}, {"kind": "siren", "at": 2}], 10)) == 1
print("ok  Auto and Studio use them")
print("ALL PASSED")
