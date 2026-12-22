"""
Sound library: background music in 7 styles and 20+ kinds of sound effects, synthesized once
on this PC (no downloads, no copyright issues) and cached under storage/assets/library/v<N>/.

Your own files join the pool:
  storage/assets/music/<style>/*.mp3|wav|...   e.g. music/hype/my_beat.mp3
  storage/assets/music/*.mp3                    used for every style
  storage/assets/sfx/<kind>/*.wav|mp3           e.g. sfx/impact/boom.wav
Real effects downloaded by pipeline/openverse_sfx.py (CC0) join it from storage/assets/sfx_openverse/<kind>/.
Styles: hype, gaming, suspense, chill, funny, epic, edm. Kinds: see SFX_KINDS.

plan_clip_audio() picks a style and places effects for one clip from its words, energy and scene.
"""

import hashlib
import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from core.config import STORAGE_DIR

logger = logging.getLogger("autoshorts.sound_library")

SR = 48000
LIB_VERSION = 2   # 2: + vice_city, west_coast
ASSETS = STORAGE_DIR / "assets"
LIB_DIR = ASSETS / "library" / f"v{LIB_VERSION}"
USER_MUSIC = ASSETS / "music"
USER_SFX = ASSETS / "sfx"
OPENVERSE_SFX = ASSETS / "sfx_openverse"
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"}

MOODS = {
    "hype": "Hype trap beat",
    "gaming": "Gaming chiptune",
    "suspense": "Suspense",
    "chill": "Lo-fi chill",
    "funny": "Funny bounce",
    "epic": "Epic cinematic",
    "edm": "EDM pulse",
    # Open-world crime game vibes (original music in the genre, not any game's soundtrack)
    "vice_city": "Vice City nights (80s synthwave)",
    "west_coast": "West Coast cruise (G-funk)",
    # Calm background beds: steady and soft, "just there" under the talking.
    "calm": "Calm piano",
    "peaceful": "Peaceful ambient",
    "satisfying": "Satisfying marimba",
    "dreamy": "Dreamy pads",
    "acoustic": "Acoustic guitar",
    "piano": "Soft solo piano",
}
CALM_MOODS = ("chill", "calm", "peaceful", "satisfying", "dreamy", "acoustic", "piano")
BUILTIN_SFX = [
    "whoosh", "swoosh", "riser", "impact", "bass_drop", "thud", "pop", "click", "ding", "sparkle",
    "coin", "level_up", "glitch", "zap", "record_scratch", "shutter", "heartbeat", "drum_roll",
    "cymbal", "airhorn", "boing", "error", "tick",
]
# Recorded effects. A kind is offered only once it has a file (yours or from openverse_sfx.py).
RECORDED_SFX = [
    "cash_register", "explosion", "punch", "crowd_cheer", "laugh_track", "sad_trombone", "siren", "tire_screech",
    "car_crash", "glass_break", "gunshot", "crickets", "applause", "gasp", "car_horn", "engine_rev", "slap",
    "notification", "typing", "thunder", "alarm", "door_slam",
]


def _user_files(folder: Path) -> List[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS) if folder.is_dir() else []


SFX_KINDS = BUILTIN_SFX + [k for k in RECORDED_SFX if _user_files(USER_SFX / k) or _user_files(OPENVERSE_SFX / k)]
# Mix level of each kind under speech (0..1).
SFX_VOLUME = {
    "whoosh": 0.55, "swoosh": 0.5, "riser": 0.45, "impact": 0.7, "bass_drop": 0.6, "thud": 0.75, "pop": 0.6,
    "click": 0.5, "ding": 0.45, "sparkle": 0.45, "coin": 0.45, "level_up": 0.45, "glitch": 0.5, "zap": 0.45,
    "record_scratch": 0.6, "shutter": 0.55, "heartbeat": 0.7, "drum_roll": 0.45, "cymbal": 0.4, "airhorn": 0.45,
    "boing": 0.55, "error": 0.45, "tick": 0.5,
    "cash_register": 0.5, "explosion": 0.55, "punch": 0.6, "crowd_cheer": 0.35, "laugh_track": 0.35,
    "sad_trombone": 0.45, "siren": 0.3, "tire_screech": 0.4, "car_crash": 0.5, "glass_break": 0.45, "gunshot": 0.5,
    "crickets": 0.4, "applause": 0.35, "gasp": 0.45, "car_horn": 0.4, "engine_rev": 0.4, "slap": 0.6,
    "notification": 0.45, "typing": 0.45, "thunder": 0.45, "alarm": 0.35, "door_slam": 0.55,
}

_lock = threading.Lock()
_ready = {"done": False}


# ------------------------------------------------------------------------------------------------
# DSP helpers
# ------------------------------------------------------------------------------------------------
def _t(sec: float) -> np.ndarray:
    return np.arange(int(sec * SR)) / SR


def _sos(kind: str, f, order: int = 2):
    from scipy.signal import butter
    return butter(order, f, btype=kind, fs=SR, output="sos")


def _filt(x: np.ndarray, kind: str, f, order: int = 2) -> np.ndarray:
    from scipy.signal import sosfilt
    return sosfilt(_sos(kind, f, order), x)


def _sweep_bp(x: np.ndarray, f0: float, f1: float, q: float = 1.5, block: int = 480) -> np.ndarray:
    """Band-pass whose centre glides from f0 to f1 (exponentially)."""
    from scipy.signal import sosfilt
    out = np.zeros_like(x)
    n = len(x)
    zi = None
    for i in range(0, n, block):
        frac = i / max(1, n - 1)
        fc = f0 * (f1 / f0) ** frac
        lo, hi = max(30.0, fc / (1 + 1 / q)), min(SR / 2 - 100, fc * (1 + 1 / q))
        sos = _sos("bandpass", [lo, hi])
        if zi is None or zi.shape[0] != sos.shape[0]:
            zi = np.zeros((sos.shape[0], 2))
        out[i:i + block], zi = sosfilt(sos, x[i:i + block], zi=zi)
    return out


def _env(n: int, a: float, d: float, s: float, r: float, sus_time: float) -> np.ndarray:
    """ADSR envelope of n samples (times in seconds)."""
    e = np.zeros(n)
    ia, id_, it = int(a * SR), int(d * SR), int(sus_time * SR)
    seg = [np.linspace(0, 1, max(1, ia), endpoint=False), np.linspace(1, s, max(1, id_), endpoint=False)]
    head = np.concatenate(seg)
    e[:min(n, len(head))] = head[:n]
    if n > len(head):
        k = min(n, it) - len(head)
        if k > 0:
            e[len(head):len(head) + k] = s
        start = len(head) + max(0, k)
        rel = n - start
        if rel > 0:
            e[start:] = s * np.exp(-np.arange(rel) / max(1, r * SR) * 5)
    return e


def _reverb(x: np.ndarray, seconds: float = 1.2, mix: float = 0.25, seed: int = 0) -> np.ndarray:
    from scipy.signal import fftconvolve
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    ir = rng.standard_normal(n) * np.exp(-np.arange(n) / (seconds * SR / 6))
    ir = _filt(ir, "lowpass", 6000)
    ir /= np.sqrt(np.sum(ir ** 2)) + 1e-9
    wet = fftconvolve(x, ir)[: len(x)]
    return (1 - mix) * x + mix * wet


def _saw(f, t, voices: int = 1, detune: float = 0.0) -> np.ndarray:
    out = np.zeros_like(t)
    for v in range(voices):
        dv = (v - (voices - 1) / 2) * detune
        ph = (f * (1 + dv) * t) % 1.0
        out += 2 * ph - 1
    return out / voices


def _square(f, t, duty: float = 0.5) -> np.ndarray:
    return np.where((f * t) % 1.0 < duty, 1.0, -1.0)


def _tri(f, t) -> np.ndarray:
    return 2 * np.abs(2 * ((f * t) % 1.0) - 1) - 1


def _midi(n: float) -> float:
    return 440.0 * 2 ** ((n - 69) / 12)


def _place(buf: np.ndarray, sig: np.ndarray, at: float, gain: float = 1.0) -> None:
    i = int(at * SR)
    if i >= len(buf):
        return
    k = min(len(sig), len(buf) - i)
    buf[i:i + k] += gain * sig[:k]


def _norm(x: np.ndarray, peak: float = 0.89) -> np.ndarray:
    m = np.max(np.abs(x)) + 1e-9
    return x * (peak / m)


def _write(path: Path, mono_or_lr) -> None:
    from scipy.io import wavfile
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(mono_or_lr, tuple):
        st = np.stack(mono_or_lr, axis=1)
    else:
        st = np.stack([mono_or_lr, mono_or_lr], axis=1)
    st = np.clip(st, -1, 1)
    tmp = path.with_suffix(".tmp.wav")
    wavfile.write(tmp, SR, (st * 32767).astype(np.int16))
    tmp.replace(path)


# ------------------------------------------------------------------------------------------------
# Drums & instruments
# ------------------------------------------------------------------------------------------------
def kick(punch: float = 1.0, dur: float = 0.45) -> np.ndarray:
    t = _t(dur)
    f = 45 + 110 * np.exp(-t * 28)
    ph = 2 * np.pi * np.cumsum(f) / SR
    body = np.sin(ph) * np.exp(-t * 7)
    click = np.random.default_rng(1).standard_normal(len(t)) * np.exp(-t * 300) * 0.3
    return np.tanh((body + click) * 1.6 * punch)


def sub808(note: float, dur: float = 0.9, glide_from: Optional[float] = None) -> np.ndarray:
    t = _t(dur)
    f1 = _midi(note)
    f0 = _midi(glide_from) if glide_from is not None else f1
    f = f1 + (f0 - f1) * np.exp(-t * 18)
    ph = 2 * np.pi * np.cumsum(f) / SR
    return np.tanh(2.2 * np.sin(ph) * np.exp(-t * 2.2)) * 0.8


def snare(seed: int = 2, dur: float = 0.3) -> np.ndarray:
    t = _t(dur)
    n = np.random.default_rng(seed).standard_normal(len(t))
    noise = _filt(n, "bandpass", [1200, 7000]) * np.exp(-t * 18)
    tone = np.sin(2 * np.pi * 185 * t) * np.exp(-t * 25) * 0.6
    return np.tanh((noise * 1.6 + tone) * 1.2)


def clap(seed: int = 3) -> np.ndarray:
    t = _t(0.35)
    n = np.random.default_rng(seed).standard_normal(len(t))
    env = np.zeros(len(t))
    for k, off in enumerate((0.0, 0.011, 0.022)):
        i = int(off * SR)
        env[i:] += np.exp(-np.arange(len(t) - i) / SR * (60 if k < 2 else 14))
    return _filt(n, "bandpass", [900, 3500]) * env * 1.4


def hat(open_: bool = False, seed: int = 4) -> np.ndarray:
    t = _t(0.35 if open_ else 0.06)
    n = np.random.default_rng(seed).standard_normal(len(t))
    return _filt(n, "highpass", 7000) * np.exp(-t * (9 if open_ else 70)) * 0.6


def taiko(seed: int = 5) -> np.ndarray:
    t = _t(1.4)
    f = 62 + 40 * np.exp(-t * 12)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 3.2)
    skin = _filt(np.random.default_rng(seed).standard_normal(len(t)), "lowpass", 900) * np.exp(-t * 14) * 0.5
    return np.tanh((body + skin) * 1.8)


def pluck(note: float, dur: float = 0.5, bright: float = 1.0) -> np.ndarray:
    t = _t(dur)
    f = _midi(note)
    out = np.zeros_like(t)
    for k in range(1, 12):
        if f * k > 12000:
            break
        out += np.sin(2 * np.pi * f * k * t) / k * np.exp(-t * (4 + k * 2.2 / bright))
    return out * 0.6


def keys(note: float, dur: float) -> np.ndarray:
    """Soft electric-piano tone (FM bell over a sine body)."""
    t = _t(dur + 0.6)
    f = _midi(note)
    mod = 1.3 * np.exp(-t * 3) * np.sin(2 * np.pi * f * t)
    tone = np.sin(2 * np.pi * f * t + mod) * 0.7 + 0.25 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * 2)
    return tone * _env(len(t), 0.005, 0.4, 0.55, 0.5, dur) * (0.9 + 0.1 * np.sin(2 * np.pi * 4.5 * t))


def pad(notes: Sequence[float], dur: float, cutoff: float = 2200) -> np.ndarray:
    t = _t(dur)
    out = np.zeros_like(t)
    for n in notes:
        out += _saw(_midi(n), t, voices=3, detune=0.006)
    out = _filt(out / max(1, len(notes)), "lowpass", cutoff)
    return out * _env(len(t), min(0.4, dur / 3), 0.3, 0.85, 0.4, dur * 0.8)


def chip(note: float, dur: float, duty: float = 0.25) -> np.ndarray:
    t = _t(dur)
    return _square(_midi(note), t, duty) * _env(len(t), 0.002, 0.05, 0.6, 0.05, dur * 0.8) * 0.35


def bassline(note: float, dur: float, kind: str = "saw") -> np.ndarray:
    t = _t(dur)
    f = _midi(note)
    w = _saw(f, t) if kind == "saw" else _tri(f, t) if kind == "tri" else np.sin(2 * np.pi * f * t)
    w = _filt(w, "lowpass", 700 if kind == "saw" else 2000)
    return w * _env(len(t), 0.005, 0.1, 0.8, 0.08, dur * 0.85) * 0.7


# ------------------------------------------------------------------------------------------------
# Music
# ------------------------------------------------------------------------------------------------
MINOR = [0, 2, 3, 5, 7, 8, 10]
MAJOR = [0, 2, 4, 5, 7, 9, 11]


def _chord(root: int, scale: Sequence[int], degree: int, size: int = 3) -> List[int]:
    return [root + scale[(degree + 2 * k) % 7] + 12 * ((degree + 2 * k) // 7) for k in range(size)]


def _track(bpm: float, bars: int = 16) -> Tuple[np.ndarray, float]:
    beat = 60.0 / bpm
    return np.zeros(int(bars * 4 * beat * SR) + SR), beat


def _master(x: np.ndarray, beat: float, bars: int, verb: float = 0.18, seed: int = 0) -> Tuple[np.ndarray, np.ndarray]:
    x = x[: int(bars * 4 * beat * SR)]
    x = _filt(x, "highpass", 30)
    x = _reverb(x, 1.0, verb, seed)
    x = np.tanh(_norm(x, 0.95) * 1.3)
    left = x
    right = np.roll(x, int(0.011 * SR)) * 0.92 + x * 0.08  # small Haas widening
    return _norm(left, 0.8), _norm(right, 0.8)


def music_hype(v: int):
    rng = np.random.default_rng(10 + v)
    root = [41, 44][v % 2]  # F / Ab minor
    buf, beat = _track(140)
    lead_buf = np.zeros_like(buf)
    prog = [0, 5, 3, 4] if v == 0 else [0, 3, 5, 4]
    for bar in range(16):
        b0 = bar * 4 * beat
        deg = prog[(bar // 2) % 4]
        # half-time trap: kick on 1 and the "and" of 2/3, clap on 3
        for k in (0, 1.5, 2.75) if bar % 2 == 0 else (0, 2.5):
            _place(buf, kick(1.1), b0 + k * beat, 0.9)
        _place(buf, clap(), b0 + 2 * beat, 0.7)
        # hi-hats in 8ths with 32nd rolls at the end of every 2nd bar
        for s in range(8):
            _place(buf, hat(seed=s), b0 + s * beat / 2, 0.35)
        if bar % 2 == 1:
            for s in range(8):
                _place(buf, hat(seed=20 + s), b0 + 3 * beat + s * beat / 8, 0.25)
        _place(buf, sub808(root + MINOR[deg] - 12, 1.6 * beat * 2, glide_from=root + MINOR[deg] - 7 if bar % 4 == 3 else None),
               b0, 0.85)
        # dark bell melody
        for s in range(4):
            if rng.random() < 0.7:
                n = root + 24 + MINOR[(deg + rng.integers(0, 5)) % 7]
                _place(lead_buf, pluck(n, beat * 0.9, 1.6), b0 + s * beat + (beat / 2 if rng.random() < 0.3 else 0), 0.35)
    buf += _reverb(lead_buf, 1.6, 0.35, 11)
    return _master(buf, beat, 16, 0.1, 12)


def music_gaming(v: int):
    rng = np.random.default_rng(20 + v)
    root = [57, 52][v % 2]
    scale = MAJOR if v == 0 else MINOR
    buf, beat = _track(150)
    prog = [0, 5, 3, 4]
    for bar in range(16):
        b0 = bar * 4 * beat
        chord = _chord(root, scale, prog[(bar // 2) % 4])
        for s in range(16):  # 16th-note arpeggio
            n = chord[s % 3] + (12 if (s // 3) % 2 else 0)
            _place(buf, chip(n, beat / 4, 0.25 if v == 0 else 0.125), b0 + s * beat / 4, 0.55)
        for s in range(8):
            _place(buf, _tri(_midi(chord[0] - 24), _t(beat / 2)) * np.exp(-_t(beat / 2) * 6) * 0.5, b0 + s * beat / 2, 0.8)
        for k in range(4):
            _place(buf, kick(0.8, 0.2), b0 + k * beat, 0.6 if k % 2 == 0 else 0.0)
            _place(buf, hat(seed=k), b0 + k * beat + beat / 2, 0.4)
        _place(buf, snare(seed=bar)[: int(0.12 * SR)], b0 + beat, 0.5)
        _place(buf, snare(seed=bar + 50)[: int(0.12 * SR)], b0 + 3 * beat, 0.5)
        if bar % 4 == 3 and rng.random() < 0.8:
            for s in range(4):
                _place(buf, chip(chord[2] + 12 + s * 2, beat / 4, 0.5), b0 + 3 * beat + s * beat / 4, 0.4)
    buf = _filt(buf, "lowpass", 5200, 4)  # square waves are harsh up top; keep it bright but soft
    return _master(buf, beat, 16, 0.12, 21)


def music_suspense(v: int):
    rng = np.random.default_rng(30 + v)
    root = [38, 40][v % 2]
    buf, beat = _track(90)
    t_all = _t(len(buf) / SR)
    drone = (np.sin(2 * np.pi * _midi(root - 12) * t_all) * 0.5 + _saw(_midi(root), t_all, 3, 0.004) * 0.25)
    drone = _filt(drone, "lowpass", 500) * (0.75 + 0.25 * np.sin(2 * np.pi * 0.1 * t_all))
    buf += drone * 0.6
    for bar in range(16):
        b0 = bar * 4 * beat
        for k in range(4):  # heartbeat-like low pulse
            _place(buf, kick(0.6, 0.3), b0 + k * beat, 0.45 if k % 2 == 0 else 0.25)
        for s in range(8):  # ticking
            _place(buf, _filt(np.random.default_rng(s).standard_normal(int(0.01 * SR)), "highpass", 4000) * 0.4,
                   b0 + s * beat / 2, 0.5)
        if bar % 4 == 0:
            n = root + 12 + [0, 1, 6][int(rng.integers(0, 3))]  # minor 2nd / tritone tension
            _place(buf, pad([n, n + 1 if v else n + 6], 4 * beat * 2, 1200), b0, 0.4)
    # slow rise over the loop
    rise = np.linspace(0.75, 1.0, len(buf))
    return _master(buf * rise, beat, 16, 0.3, 31)


def music_chill(v: int):
    rng = np.random.default_rng(40 + v)
    root = [50, 53][v % 2]  # D / F
    buf, beat = _track(80)
    prog = [1, 4, 0, 5] if v == 0 else [0, 5, 3, 4]
    for bar in range(16):
        b0 = bar * 4 * beat
        chord = _chord(root, MAJOR, prog[bar % 4], 4)  # 7th chords
        for n in chord:
            _place(buf, keys(n, 3.6 * beat), b0 + rng.uniform(0, 0.02), 0.22)
        _place(buf, bassline(chord[0] - 12, 2 * beat, "sine"), b0, 0.5)
        _place(buf, bassline(chord[0] - 12, 1.5 * beat, "sine"), b0 + 2.5 * beat, 0.4)
        # lazy boom-bap with swing
        _place(buf, _filt(kick(0.7), "lowpass", 2500), b0, 0.75)
        _place(buf, _filt(kick(0.6), "lowpass", 2500), b0 + 2.55 * beat, 0.55)
        _place(buf, _filt(snare(seed=bar), "lowpass", 4500), b0 + beat, 0.4)
        _place(buf, _filt(snare(seed=bar + 9), "lowpass", 4500), b0 + 3 * beat, 0.4)
        for s in range(8):
            sw = 0.06 * beat if s % 2 else 0
            _place(buf, hat(seed=s), b0 + s * beat / 2 + sw, 0.18)
    # vinyl crackle
    crackle = (np.random.default_rng(41).random(len(buf)) > 0.9993) * np.random.default_rng(42).standard_normal(len(buf))
    buf += _filt(crackle, "highpass", 1500) * 0.25 + _filt(np.random.default_rng(43).standard_normal(len(buf)), "bandpass", [800, 4000]) * 0.006
    buf = _filt(buf, "lowpass", 7000)
    return _master(buf, beat, 16, 0.22, 44)


def music_funny(v: int):
    rng = np.random.default_rng(50 + v)
    root = [60, 62][v % 2]
    buf, beat = _track(118)
    prog = [0, 3, 4, 0] if v == 0 else [0, 5, 3, 4]
    for bar in range(16):
        b0 = bar * 4 * beat
        chord = _chord(root, MAJOR, prog[bar % 4])
        # oom-pah bass
        for k in range(4):
            n = chord[0] - 24 if k % 2 == 0 else chord[2] - 24
            _place(buf, bassline(n, beat * 0.45, "tri"), b0 + k * beat, 0.7)
            if k % 2 == 1:
                for cn in chord:
                    _place(buf, pluck(cn, beat * 0.3, 2.0), b0 + k * beat, 0.18)
        # bouncy staccato melody with grace notes
        for s in range(8):
            if rng.random() < 0.65:
                n = root + 12 + MAJOR[int(rng.integers(0, 7))]
                if rng.random() < 0.25:
                    _place(buf, pluck(n - 1, beat * 0.08, 3), b0 + s * beat / 2 - 0.03, 0.25)
                _place(buf, pluck(n, beat * 0.35, 3.0), b0 + s * beat / 2, 0.4)
        _place(buf, kick(0.6, 0.2), b0, 0.4)
        _place(buf, snare(seed=bar)[: int(0.08 * SR)], b0 + 2 * beat, 0.3)
        if bar % 4 == 3:  # slide whistle-ish glide
            t = _t(beat)
            f = _midi(root + 12) * 2 ** (np.linspace(0, 1, len(t)))
            _place(buf, np.sin(2 * np.pi * np.cumsum(f) / SR) * np.hanning(len(t)) * 0.25, b0 + 3 * beat, 0.6)
    return _master(buf, beat, 16, 0.12, 51)


def music_epic(v: int):
    root = [38, 43][v % 2]
    buf, beat = _track(92)
    prog = [0, 5, 2, 6] if v == 0 else [0, 3, 5, 4]
    strings = np.zeros_like(buf)
    for bar in range(16):
        b0 = bar * 4 * beat
        chord = _chord(root + 12, MINOR, prog[(bar // 2) % 4])
        if bar % 2 == 0:
            _place(strings, pad(chord + [chord[0] + 12], 8 * beat, 1800 + 120 * bar), b0, 0.5)
        hits = (0, 1.5, 2, 3, 3.5) if bar >= 4 else (0, 2)
        for k in hits:
            _place(buf, taiko(seed=int(k * 10) + bar), b0 + k * beat, 0.7 if k in (0, 2) else 0.45)
        _place(buf, bassline(chord[0] - 24, 4 * beat, "saw"), b0, 0.45)
        if bar >= 8:
            for s in range(8):  # driving 8th ostinato
                _place(buf, pluck(chord[s % 3] + 12, beat / 2, 1.2), b0 + s * beat / 2, 0.2)
        if bar % 4 == 3:
            _place(buf, hat(True, seed=bar) * 1.5, b0 + 3.5 * beat, 0.5)
    buf += _reverb(strings, 2.2, 0.4, 61)
    return _master(buf, beat, 16, 0.25, 62)


def music_edm(v: int):
    rng = np.random.default_rng(70 + v)
    root = [45, 48][v % 2]
    buf, beat = _track(124)
    side = np.ones(len(buf))
    prog = [0, 5, 3, 4]
    synth = np.zeros_like(buf)
    for bar in range(16):
        b0 = bar * 4 * beat
        chord = _chord(root + 12, MINOR, prog[bar % 4])
        for k in range(4):
            _place(buf, kick(1.2), b0 + k * beat, 0.9)
            i = int((b0 + k * beat) * SR)
            dip = 1 - 0.7 * np.exp(-np.arange(int(beat * SR)) / (0.12 * SR))
            side[i:i + len(dip)] = dip[: max(0, min(len(dip), len(side) - i))]
            _place(buf, hat(True, seed=k), b0 + k * beat + beat / 2, 0.3)
        _place(buf, clap(seed=bar), b0 + beat, 0.5)
        _place(buf, clap(seed=bar + 5), b0 + 3 * beat, 0.5)
        _place(synth, pad(chord, 4 * beat, 3000), b0, 0.5)
        for s in range(8):  # off-beat plucks
            if s % 2 == 1 or rng.random() < 0.3:
                _place(synth, pluck(chord[s % 3] + 12, beat / 2, 2.0), b0 + s * beat / 2, 0.35)
        for k in range(4):
            _place(buf, bassline(chord[0] - 24, beat / 2, "saw"), b0 + k * beat + beat / 2, 0.55)
    buf += _reverb(synth, 1.4, 0.3, 71) * side
    return _master(buf, beat, 16, 0.12, 72)


# ------------------------------------------------------------------------------------------------
# Calm background styles: steady, soft, never in the way of the talking
# ------------------------------------------------------------------------------------------------
PENTA = [0, 2, 4, 7, 9]


def piano(note: float, dur: float, vel: float = 0.8) -> np.ndarray:
    """Soft piano: slightly stretched partials, higher ones fade faster, a little hammer noise."""
    t = _t(dur + 1.2)
    f = _midi(note)
    out = np.zeros_like(t)
    for k in range(1, 9):
        fk = f * k * (1 + 0.0004 * k * k)
        if fk > 9000:
            break
        out += np.sin(2 * np.pi * fk * t) * (0.6 / k ** 1.1) * np.exp(-t * (0.9 + 0.55 * k) * (1 + note / 120))
    hammer = _filt(np.random.default_rng(int(note)).standard_normal(len(t)), "bandpass", [800, 3000]) * np.exp(-t * 90) * 0.05
    env = np.ones_like(t)
    rel = int(dur * SR)
    if rel < len(t):
        env[rel:] = np.exp(-np.arange(len(t) - rel) / (0.25 * SR))
    return (out + hammer) * env * vel * (1 - np.exp(-t * 400))


def marimba(note: float, dur: float = 0.6) -> np.ndarray:
    t = _t(dur)
    f = _midi(note)
    return (np.sin(2 * np.pi * f * t) * np.exp(-t * 6) + 0.3 * np.sin(2 * np.pi * f * 3.9 * t) * np.exp(-t * 22)
            + 0.08 * np.sin(2 * np.pi * f * 9.2 * t) * np.exp(-t * 40)) * (1 - np.exp(-t * 600))


def bell(note: float, dur: float = 2.5) -> np.ndarray:
    t = _t(dur)
    f = _midi(note)
    return sum(np.sin(2 * np.pi * f * r * t) * a * np.exp(-t * d) for r, a, d in ((1, 1, 1.4), (2.0, 0.35, 2.5), (3.01, 0.15, 4))) * 0.5


def shaker(seed: int = 0) -> np.ndarray:
    t = _t(0.08)
    return _filt(np.random.default_rng(seed).standard_normal(len(t)), "bandpass", [5000, 11000]) * np.exp(-t * 60) * 0.25


def strum(notes: Sequence[float], dur: float, down: bool = True, spread: float = 0.018) -> np.ndarray:
    order = list(notes) if down else list(notes)[::-1]
    out = np.zeros(int((dur + spread * len(order) + 0.1) * SR))
    for i, n in enumerate(order):
        _place(out, pluck(n, dur, 1.3) * (0.9 - 0.05 * i), i * spread)
    return out


def _master_soft(x: np.ndarray, beat: float, bars: int, verb: float = 0.3, seed: int = 0,
                 target_db: float = -17.0, lowpass: float = 7000) -> Tuple[np.ndarray, np.ndarray]:
    """Background master: soft highs, wide gentle reverb, then levelled to a steady loudness so the
    track is 'just there' - never louder or quieter than the other styles' beds."""
    x = x[: int(bars * 4 * beat * SR)]
    x = _filt(_filt(x, "highpass", 40), "lowpass", lowpass)
    x = _reverb(x, 2.4, verb, seed)
    # slow automatic levelling (2 s windows) evens out swells and gaps
    win = int(2 * SR)
    c = np.concatenate([[0.0], np.cumsum(x ** 2)])          # running sum: O(n) moving average
    lo = np.clip(np.arange(len(x)) - win // 2, 0, len(x))
    hi = np.clip(np.arange(len(x)) + win // 2, 0, len(x))
    env = np.sqrt((c[hi] - c[lo]) / np.maximum(hi - lo, 1)) + 1e-4
    x = x * np.clip((10 ** (target_db / 20)) / env, 0.5, 2.5)
    x = np.tanh(x * 1.1) / 1.1
    rms = np.sqrt(np.mean(x ** 2)) + 1e-9
    x = x * (10 ** (target_db / 20) / rms)
    x = np.clip(x, -0.9, 0.9)
    right = np.roll(x, int(0.013 * SR)) * 0.9 + x * 0.1
    return x, right


def music_calm(v: int):
    root = [60, 57][v % 2]
    buf, beat = _track(70)
    prog = [0, 5, 3, 4] if v == 0 else [3, 0, 5, 4]
    padbuf = np.zeros_like(buf)
    for bar in range(16):
        b0 = bar * 4 * beat
        chord = _chord(root, MAJOR, prog[bar % 4], 4)
        _place(padbuf, pad([c - 12 for c in chord[:3]], 4 * beat, 1100), b0, 0.35)
        for s in range(8):  # slow broken chords
            n = chord[[0, 2, 1, 3, 2, 1, 3, 2][s]]
            _place(buf, piano(n, beat * 0.9, 0.45 if s % 2 else 0.55), b0 + s * beat / 2, 0.6)
        _place(buf, np.sin(2 * np.pi * _midi(chord[0] - 24) * _t(4 * beat)) * _env(int(4 * beat * SR), 0.2, 0.5, 0.6, 0.8, 3.2 * beat), b0, 0.35)
        if bar % 2 == 1:  # brushed soft backbeat
            _place(buf, _filt(snare(seed=bar), "lowpass", 2500) * 0.25, b0 + 3 * beat, 0.5)
    buf += _reverb(padbuf, 2.5, 0.5, 81)
    return _master_soft(buf, beat, 16, 0.3, 82)


def music_peaceful(v: int):
    rng = np.random.default_rng(90 + v)
    root = [62, 64][v % 2]
    buf, beat = _track(60)
    prog = [0, 3, 5, 4] if v == 0 else [0, 5, 3, 0]
    for bar in range(0, 16, 2):
        b0 = bar * 4 * beat
        chord = _chord(root - 12, MAJOR, prog[(bar // 2) % 4], 4)
        _place(buf, pad(chord, 8 * beat + 1.0, 1300), b0, 0.5)
    for k in range(int(16 * 4 / 1.5)):  # sparse bells on a pentatonic scale
        if rng.random() < 0.55:
            n = root + 12 + PENTA[int(rng.integers(0, 5))] + (12 if rng.random() < 0.2 else 0)
            _place(buf, bell(n, 3.0), k * 1.5 * beat + rng.uniform(0, 0.2), 0.22)
    t_all = _t(len(buf) / SR)
    breeze = _filt(rng.standard_normal(len(buf)), "bandpass", [300, 1800]) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.07 * t_all)) * 0.02
    buf += breeze
    return _master_soft(_reverb(buf, 3.0, 0.4, 91), beat, 16, 0.25, 92, lowpass=6000)


def music_satisfying(v: int):
    rng = np.random.default_rng(100 + v)
    root = [65, 62][v % 2]
    buf, beat = _track(96)
    pattern = [0, 2, 4, 2, 3, 4, 2, 1] if v == 0 else [0, 4, 2, 4, 1, 4, 3, 2]
    prog = [0, 3, 4, 0] if v == 0 else [0, 5, 3, 4]
    for bar in range(16):
        b0 = bar * 4 * beat
        deg = prog[bar % 4]
        for s in range(8):
            n = root + PENTA[(pattern[s] + deg) % 5] + (12 if (pattern[s] + deg) >= 5 else 0)
            _place(buf, marimba(n, 0.55), b0 + s * beat / 2, 0.5 if s % 2 == 0 else 0.38)
        for k in (0, 2):
            _place(buf, _filt(kick(0.6, 0.25), "lowpass", 900), b0 + k * beat, 0.5)
        for s in range(16):
            _place(buf, shaker(seed=s + bar), b0 + s * beat / 4, 0.5 if s % 2 else 0.25)
        _place(buf, np.sin(2 * np.pi * _midi(root - 24 + MAJOR[deg % 7]) * _t(2 * beat)) * np.exp(-_t(2 * beat) * 1.5), b0, 0.45)
        _place(buf, np.sin(2 * np.pi * _midi(root - 24 + MAJOR[deg % 7]) * _t(2 * beat)) * np.exp(-_t(2 * beat) * 1.5), b0 + 2 * beat, 0.35)
        if bar % 4 == 3 and rng.random() < 0.7:
            _place(buf, bell(root + 24, 1.5), b0 + 3.5 * beat, 0.15)
    return _master_soft(buf, beat, 16, 0.2, 101, lowpass=8000)


def music_dreamy(v: int):
    root = [57, 59][v % 2]
    buf, beat = _track(75)
    prog = [0, 5, 3, 6] if v == 0 else [0, 3, 4, 5]
    arp = np.zeros_like(buf)
    for bar in range(16):
        b0 = bar * 4 * beat
        chord = _chord(root, MAJOR, prog[bar % 4], 4)
        _place(buf, pad([c - 12 for c in chord], 4 * beat + 0.5, 900 + 400 * np.sin(bar / 3)), b0, 0.5)
        for s in range(16):
            _place(arp, pluck(chord[s % 4] + 12, beat / 2, 0.8), b0 + s * beat / 4, 0.18)
        _place(buf, _filt(kick(0.5, 0.3), "lowpass", 600), b0, 0.4)
    # dotted-eighth echo makes the arpeggio shimmer
    d = int(0.75 * beat * SR)
    echo = arp.copy()
    for k in range(1, 4):
        echo[d * k:] += arp[: len(arp) - d * k] * (0.45 ** k)
    buf += _reverb(echo, 2.5, 0.45, 111)
    return _master_soft(buf, beat, 16, 0.35, 112, lowpass=6500)


def music_acoustic(v: int):
    root = [55, 52][v % 2]  # G / E
    buf, beat = _track(92)
    prog = [0, 4, 5, 3] if v == 0 else [0, 3, 0, 4]
    rhythm = [(0, True, 0.9), (1, True, 0.6), (1.5, False, 0.45), (2.5, False, 0.5), (3, True, 0.6), (3.5, False, 0.45)]
    for bar in range(16):
        b0 = bar * 4 * beat
        chord = _chord(root - 12, MAJOR, prog[bar % 4], 3)
        voicing = [chord[0], chord[1], chord[2], chord[0] + 12, chord[1] + 12, chord[2] + 12]
        for at, down, vel in rhythm:
            _place(buf, strum(voicing, beat * 0.9, down), b0 + at * beat, 0.32 * vel)
        _place(buf, bassline(chord[0] - 12, 1.5 * beat, "sine"), b0, 0.45)
        _place(buf, bassline(chord[2] - 12, 1.5 * beat, "sine"), b0 + 2 * beat, 0.4)
        for s in range(8):
            _place(buf, shaker(seed=s), b0 + s * beat / 2, 0.35 if s % 2 else 0.2)
    return _master_soft(buf, beat, 16, 0.22, 121, lowpass=7500)


def music_piano(v: int):
    rng = np.random.default_rng(130 + v)
    root = [60, 62][v % 2]
    buf, beat = _track(66)
    prog = [0, 4, 5, 3] if v == 0 else [0, 5, 1, 4]
    for bar in range(16):
        b0 = bar * 4 * beat
        chord = _chord(root - 12, MAJOR, prog[bar % 4], 3)
        for s, idx in enumerate([0, 2, 1, 2]):  # left hand: gentle broken chord
            _place(buf, piano(chord[idx] - (12 if s == 0 else 0), beat * 1.6, 0.4), b0 + s * beat, 0.6)
        # right hand: a simple melody that leans on chord tones
        steps = [0, 1.5, 2, 3] if bar % 2 == 0 else [0, 2, 3.5]
        for st in steps:
            n = (chord[int(rng.integers(0, 3))] + 12) if rng.random() < 0.7 else root + MAJOR[int(rng.integers(0, 7))]
            _place(buf, piano(n + 12, beat * 1.2, 0.5), b0 + st * beat, 0.55)
    return _master_soft(buf, beat, 16, 0.35, 131, lowpass=7000)


# ------------------------------------------------------------------------------------------------
# Open-world crime game vibes: original tracks in the genres those games' radios are known for
# (80s Miami synthwave, 90s West Coast G-funk). Not any game's actual music.
# ------------------------------------------------------------------------------------------------
def gated_snare(seed: int = 9) -> np.ndarray:
    """80s gated-reverb snare: a big burst of room cut off sharply."""
    dry = snare(seed, 0.25)
    room = _reverb(np.concatenate([dry, np.zeros(int(0.25 * SR))]), 0.9, 1.0, seed)[: int(0.32 * SR)]
    gate = np.ones(len(room))
    gate[int(0.26 * SR):] = np.linspace(1, 0, len(room) - int(0.26 * SR))
    return np.tanh((np.pad(dry, (0, len(room) - len(dry))) + 0.9 * room) * gate * 1.3)


def whistle(notes: Sequence[Tuple[float, float, float]], total: float) -> np.ndarray:
    """G-funk 'whine' lead: a high sine gliding between notes, with vibrato."""
    n = int(total * SR)
    f = np.zeros(n)
    amp = np.zeros(n)
    prev = None
    for note, at, dur in notes:
        a, b = int(at * SR), min(n, int((at + dur) * SR))
        if b <= a:
            continue
        target = _midi(note)
        start = prev if prev is not None else target
        k = np.arange(b - a) / SR
        f[a:b] = target + (start - target) * np.exp(-k * 9)          # portamento
        amp[a:b] = _env(b - a, 0.06, 0.1, 0.9, 0.12, dur * 0.85)[: b - a]
        prev = target
    f = np.where(f > 0, f, 440.0)
    vib = 1 + 0.012 * np.sin(2 * np.pi * 5.5 * np.arange(n) / SR)
    ph = 2 * np.pi * np.cumsum(f * vib) / SR
    tone = np.sin(ph) + 0.12 * np.sin(2 * ph)
    return tone * amp * 0.35


def music_vice_city(v: int):
    """Neon Miami night drive: gated drums, an eighth-note octave bass, wide saw pads and a lead."""
    rng = np.random.default_rng(140 + v)
    root = [45, 43][v % 2]                        # A minor / G minor
    buf, beat = _track([104, 98][v % 2])
    synth = np.zeros_like(buf)
    prog = [0, 5, 2, 6]                           # i - VI - III - VII: the 80s ride
    for bar in range(16):
        b0 = bar * 4 * beat
        chord = _chord(root + 12, MINOR, prog[bar % 4], 4)
        for k in range(4):
            _place(buf, kick(1.0), b0 + k * beat, 0.8 if k in (0, 2) else 0.45)
            for h in range(2):
                _place(buf, hat(False, seed=k * 2 + h), b0 + k * beat + h * beat / 2, 0.22 if h else 0.14)
        _place(buf, gated_snare(bar), b0 + beat, 0.6)
        _place(buf, gated_snare(bar + 3), b0 + 3 * beat, 0.6)
        for e in range(8):                        # driving octave bass
            note = chord[0] - 24 + (12 if e % 2 else 0)
            _place(buf, bassline(note, beat / 2 * 0.9, "saw"), b0 + e * beat / 2, 0.5)
        _place(synth, pad(chord, 4 * beat, 2600), b0, 0.42)
        if bar >= 4:                              # shimmering arpeggio lead after the intro
            for s16 in range(16):
                if s16 % 2 == 0 or rng.random() < 0.35:
                    n_ = chord[(s16 // 2) % 4] + 12
                    _place(synth, pluck(n_, beat / 3, 2.4), b0 + s16 * beat / 4, 0.16)
    buf += _reverb(synth, 2.2, 0.38, 141)       # big 80s space on the synths
    return _master(buf, beat, 16, 0.16, 142)


def music_west_coast(v: int):
    """Laid-back G-funk cruise: swung drums, a gliding sub bass, Rhodes chords and a whistle lead."""
    rng = np.random.default_rng(150 + v)
    root = [41, 43][v % 2]                        # F minor / G minor
    buf, beat = _track([92, 88][v % 2])
    swing = beat / 2 * 0.16
    prog = [0, 3, 0, 4]                           # i - iv - i - v
    lead: List[Tuple[float, float, float]] = []
    for bar in range(16):
        b0 = bar * 4 * beat
        chord = _chord(root + 24, MINOR, prog[bar % 4], 4)
        for when, g in ((0, 0.85), (1.5, 0.5), (2.5, 0.7)):
            _place(buf, kick(0.9), b0 + when * beat, g)
        _place(buf, clap(seed=bar), b0 + beat, 0.5)
        _place(buf, snare(bar, 0.2), b0 + beat, 0.35)
        _place(buf, clap(seed=bar + 7), b0 + 3 * beat, 0.5)
        _place(buf, snare(bar + 1, 0.2), b0 + 3 * beat, 0.35)
        for e in range(8):
            off = swing if e % 2 else 0.0
            _place(buf, hat(e == 7 and bar % 2 == 1, seed=e), b0 + e * beat / 2 + off, 0.2 if e % 2 else 0.12)
        prev = None
        for at, iv, d in ((0, 0, 1.5), (1.5, 7, 0.5), (2.0, 0, 1.0), (3.0, 12, 0.5), (3.5, 10, 0.5)):
            note = root - 12 + MINOR[prog[bar % 4]] + iv
            _place(buf, sub808(note, d * beat, glide_from=prev), b0 + at * beat, 0.55)
            prev = note
        for at in (0.5, 2.5):                     # lazy off-beat Rhodes stabs
            for n_ in chord:
                _place(buf, keys(n_, beat * 0.9), b0 + at * beat + swing, 0.11)
        if bar >= 4 and bar % 2 == 0:             # whistle phrase every other bar
            phrase = [root + 36 + MINOR[i] for i in (0, 2, 4, 3, 2, 0)]
            for i, n_ in enumerate(phrase[: 3 + int(rng.random() * 3)]):
                lead.append((n_, b0 + i * beat * 0.75, beat * 0.7))
    buf += _reverb(whistle(lead, len(buf) / SR), 1.2, 0.3, 151) * 0.8
    return _master(buf, beat, 16, 0.12, 152)


MUSIC_BUILDERS = {
    "hype": music_hype, "gaming": music_gaming, "suspense": music_suspense, "chill": music_chill,
    "funny": music_funny, "epic": music_epic, "edm": music_edm,
    "calm": music_calm, "peaceful": music_peaceful, "satisfying": music_satisfying, "dreamy": music_dreamy,
    "acoustic": music_acoustic, "piano": music_piano,
    "vice_city": music_vice_city, "west_coast": music_west_coast,
}
VARIANTS = 2


# ------------------------------------------------------------------------------------------------
# Sound effects
# ------------------------------------------------------------------------------------------------
def sfx(kind: str, v: int) -> np.ndarray:
    rng = np.random.default_rng(int(hashlib.md5(f"{kind}:{v}".encode()).hexdigest()[:8], 16))
    noise = lambda sec: rng.standard_normal(int(sec * SR))  # noqa: E731
    if kind in ("whoosh", "swoosh"):
        d = (0.75 if kind == "whoosh" else 0.35) * (1 + 0.2 * v)
        x = _sweep_bp(noise(d), 300 if v % 2 == 0 else 2500, 3500 if v % 2 == 0 else 400, q=1.2)
        e = np.sin(np.pi * np.linspace(0, 1, len(x))) ** (1.5 if kind == "whoosh" else 3)
        return _reverb(x * e, 0.5, 0.2)
    if kind == "riser":
        d = 1.6 + 0.4 * v
        t = _t(d)
        x = _sweep_bp(noise(d), 300, 7000, q=2.0) * np.linspace(0.05, 1, len(t)) ** 2
        tone = _saw(220 * 2 ** (np.linspace(0, 2 if v == 0 else 1.5, len(t))), t) * 0.15
        return _reverb(x + _filt(tone, "lowpass", 5000) * np.linspace(0, 1, len(t)), 0.8, 0.25)
    if kind == "impact":
        t = _t(2.0)
        boom = np.sin(2 * np.pi * np.cumsum(38 + 90 * np.exp(-t * 9)) / SR) * np.exp(-t * (2.0 + v))
        crack = _filt(noise(2.0), "lowpass", 3000 + 2000 * v) * np.exp(-t * 14)
        return _reverb(np.tanh((boom * 1.4 + crack * 0.8) * 1.6), 1.8, 0.35)
    if kind == "bass_drop":
        t = _t(1.8)
        f = 110 * 2 ** (-np.linspace(0, 2.2 + 0.4 * v, len(t)))
        return np.tanh(2.5 * np.sin(2 * np.pi * np.cumsum(f) / SR)) * np.exp(-t * 1.2) * 0.9
    if kind == "thud":  # the classic deep "boom" for funny/awkward moments
        t = _t(2.2)
        f = 55 + 25 * np.exp(-t * 6) - 4 * v
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 1.6)
        x = np.tanh(3 * x) + _filt(noise(2.2), "lowpass", 400) * np.exp(-t * 20) * 0.6
        return _reverb(x, 2.5, 0.45)
    if kind == "pop":
        t = _t(0.15)
        f = 1400 - 900 * t / 0.15 + 300 * v
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 45) + np.sin(2 * np.pi * 130 * t) * np.exp(-t * 30) * 0.5
    if kind == "click":
        t = _t(0.05)
        return _filt(noise(0.05), "bandpass", [2000 + 1500 * v, 6000 + 1500 * v]) * np.exp(-t * 180)
    if kind == "ding":
        t = _t(1.6)
        f = [1318.5, 1568.0, 1046.5][v % 3]
        x = sum(np.sin(2 * np.pi * f * r * t) * a * np.exp(-t * dcy) for r, a, dcy in ((1, 1, 2.5), (2.76, 0.4, 5), (5.4, 0.2, 8)))
        return _reverb(x * 0.6, 1.2, 0.3)
    if kind == "sparkle":
        out = np.zeros(int(1.2 * SR))
        base = [76, 79, 83, 86, 88, 91]
        for i, n in enumerate(base if v == 0 else base[::-1]):
            _place(out, np.sin(2 * np.pi * _midi(n) * _t(0.4)) * np.exp(-_t(0.4) * 10), i * 0.05, 0.4)
        return _reverb(out, 1.0, 0.4)
    if kind == "coin":
        out = np.zeros(int(0.6 * SR))
        a, b = (83, 88) if v == 0 else (79, 86)
        _place(out, _square(_midi(a), _t(0.07), 0.5) * 0.3, 0)
        _place(out, _square(_midi(b), _t(0.45), 0.5) * 0.3 * np.exp(-_t(0.45) * 6), 0.07)
        return out
    if kind == "level_up":
        out = np.zeros(int(1.0 * SR))
        for i, n in enumerate([60, 64, 67, 72, 76, 79] if v == 0 else [62, 66, 69, 74, 78, 81]):
            _place(out, _square(_midi(n), _t(0.09), 0.25) * 0.25, i * 0.08)
        _place(out, _square(_midi(84 if v == 0 else 86), _t(0.4), 0.25) * 0.25 * np.exp(-_t(0.4) * 4), 0.5)
        return out
    if kind == "glitch":
        out = np.zeros(int(0.5 * SR))
        for i in range(10 + 4 * v):
            seg = int(rng.uniform(0.01, 0.04) * SR)
            at = rng.uniform(0, 0.45)
            sig = _square(rng.uniform(100, 2000), _t(seg / SR), rng.uniform(0.1, 0.5)) if rng.random() < 0.5 \
                else _filt(noise(seg / SR), "highpass", 2000)
            _place(out, sig * 0.4, at)
        return out
    if kind == "zap":
        t = _t(0.35)
        f = 2500 * np.exp(-t * (12 + 4 * v)) + 150
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 8) * 0.8
    if kind == "record_scratch":
        t = _t(0.6)
        speed = np.sin(2 * np.pi * (3 + v) * t) * np.exp(-t * 2)
        src = _filt(noise(0.6), "bandpass", [300, 3000])
        idx = np.clip(np.cumsum(np.abs(speed)) * 3, 0, len(src) - 1).astype(int)
        return src[idx] * np.abs(speed) * 1.5
    if kind == "shutter":
        out = np.zeros(int(0.3 * SR))
        _place(out, _filt(noise(0.03), "bandpass", [1500, 8000]) * np.exp(-_t(0.03) * 120), 0)
        _place(out, _filt(noise(0.05), "bandpass", [1000, 6000]) * np.exp(-_t(0.05) * 80) * 0.8, 0.09 + 0.03 * v)
        return out
    if kind == "heartbeat":
        out = np.zeros(int(1.6 * SR))
        for beat_at in (0.0, 0.8):
            for k, off in enumerate((0.0, 0.18)):
                _place(out, kick(0.8 - 0.2 * k, 0.25) * (1 - 0.3 * k), beat_at + off)
        return _filt(out, "lowpass", 300 + 100 * v) * 1.6
    if kind == "drum_roll":
        d = 1.4 + 0.4 * v
        out = np.zeros(int((d + 0.5) * SR))
        n = int(d / 0.045)
        for i in range(n):
            _place(out, snare(seed=i)[: int(0.08 * SR)] * (0.2 + 0.8 * i / n), i * 0.045)
        _place(out, hat(True) * 2, d, 0.8)
        return out
    if kind == "cymbal":
        t = _t(2.5)
        x = _filt(noise(2.5), "highpass", 4000 + 1500 * v) * np.exp(-t * 2.2)
        return _reverb(x * 0.8, 1.5, 0.3)
    if kind == "airhorn":
        t = _t(0.9 + 0.3 * v)
        f = 466 if v == 0 else 415
        x = (_saw(f, t, 3, 0.01) + 0.6 * _saw(f * 1.5, t, 3, 0.01))
        x = _filt(x, "lowpass", 3500) * _env(len(t), 0.02, 0.1, 0.9, 0.15, len(t) / SR * 0.85)
        x = x * (1 + 0.08 * np.sin(2 * np.pi * 7 * t))
        return np.tanh(x * 1.5) * 0.7
    if kind == "boing":
        t = _t(0.7)
        f = 180 + 220 * np.abs(np.sin(2 * np.pi * (5 + v) * t)) * np.exp(-t * 3)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 4.5)
    if kind == "error":
        out = np.zeros(int(0.7 * SR))
        for i in range(2 if v == 0 else 3):
            _place(out, _filt(_square(110 + 30 * v, _t(0.16), 0.5), "lowpass", 1800) * 0.5, i * 0.2)
        return out
    if kind == "tick":
        out = np.zeros(int(1.2 * SR))
        for i in range(4):
            f = 2400 if i % 2 == 0 else 1800 + 200 * v
            _place(out, np.sin(2 * np.pi * f * _t(0.03)) * np.exp(-_t(0.03) * 150), i * 0.3)
        return out
    raise ValueError(kind)


SFX_VARIANTS = {k: (3 if k in ("whoosh", "swoosh", "impact", "pop", "click") else 2) for k in BUILTIN_SFX}


# ------------------------------------------------------------------------------------------------
# Library on disk
# ------------------------------------------------------------------------------------------------
def music_path(mood: str, v: int) -> Path:
    return LIB_DIR / "music" / f"{mood}_{v + 1}.wav"


def sfx_path(kind: str, v: int) -> Path:
    return LIB_DIR / "sfx" / f"{kind}_{v + 1}.wav"


def ensure_library() -> None:
    """Synthesizes any missing library file (first run takes ~1-2 minutes, then it is cached)."""
    if _ready["done"]:
        return
    with _lock:
        if _ready["done"]:
            return
        made = 0
        for kind in BUILTIN_SFX:
            for v in range(SFX_VARIANTS[kind]):
                p = sfx_path(kind, v)
                if not p.exists():
                    x = sfx(kind, v)
                    _write(p, _norm(x, 0.9))
                    made += 1
        for mood, build in MUSIC_BUILDERS.items():
            for v in range(VARIANTS):
                p = music_path(mood, v)
                if not p.exists():
                    _write(p, build(v))
                    made += 1
        if made:
            logger.info(f"[Sound] Built {made} music / sound effect file(s) in {LIB_DIR}")
        _ready["done"] = True


def music_pool(mood: str) -> List[Path]:
    """Your tracks for that style (music/<style>/), tracks in music/ itself, then the built-in ones."""
    own = _user_files(USER_MUSIC / mood) + [p for p in _user_files(USER_MUSIC) if not p.name.startswith("_autoshorts")]
    return own + [music_path(mood, v) for v in range(VARIANTS)]


def sfx_pool(kind: str) -> List[Path]:
    """Your files, the built-in ones, then downloads (last, so saved Studio variants keep their sound)."""
    built_in = [sfx_path(kind, v) for v in range(SFX_VARIANTS.get(kind, 0))]
    return _user_files(USER_SFX / kind) + built_in + _user_files(OPENVERSE_SFX / kind)


def library_summary() -> Dict[str, Any]:
    return {
        "music": {m: {"label": MOODS[m], "tracks": len(music_pool(m))} for m in MOODS},
        "sfx": {k: len(sfx_pool(k)) for k in SFX_KINDS},
        "folder_music": str(USER_MUSIC),
        "folder_sfx": str(USER_SFX),
    }


# ------------------------------------------------------------------------------------------------
# Per-clip choice
# ------------------------------------------------------------------------------------------------
FUNNY = {"lol", "lmao", "lmfao", "haha", "hahaha", "bruh", "funny", "joke", "dumb", "stupid", "ridiculous", "hilarious",
         "silly", "weird", "goofy", "clown", "💀", "😂", "omegalul", "kekw"}
SUSPENSE = {"wait", "what", "how", "why", "secret", "nobody", "never", "watch", "look", "listen", "suddenly", "behind",
            "scary", "creepy", "hide", "quiet", "shh"}
HEARTFELT = {"love", "miss", "sad", "cry", "crying", "thank", "thanks", "proud", "family", "sorry", "heart", "dream",
             "grateful", "appreciate", "beautiful", "home", "memories"}
RELAX = {"relax", "relaxing", "calm", "breathe", "peace", "peaceful", "quiet", "sleep", "slow", "gentle", "soft", "nature",
         "rain", "ocean", "cozy", "vibe", "vibes"}
TRIUMPH = {"finally", "won", "win", "champion", "victory", "history", "legend", "legendary", "record", "first", "made"}
EMOTIONAL = HEARTFELT | TRIUMPH
# Effects that suit each music style for "hype" moments.
MOOD_ACCENTS = {
    "hype": ["airhorn", "bass_drop", "impact"],
    "gaming": ["coin", "level_up", "zap", "glitch"],
    "suspense": ["heartbeat", "tick", "impact"],
    "chill": ["ding", "sparkle", "pop"],
    "funny": ["boing", "thud", "record_scratch"],
    "epic": ["impact", "cymbal", "riser"],
    "edm": ["bass_drop", "zap", "riser"],
    "vice_city": ["whoosh", "impact", "riser"],
    "west_coast": ["record_scratch", "thud", "airhorn"],
    "calm": ["ding", "sparkle"],
    "peaceful": ["sparkle", "ding"],
    "satisfying": ["pop", "click", "ding"],
    "dreamy": ["sparkle", "ding"],
    "acoustic": ["pop", "ding"],
    "piano": ["ding", "sparkle"],
}
# Added to the style's accents when those recordings are there.
RECORDED_ACCENTS = {
    "hype": ["crowd_cheer", "explosion"], "gaming": ["cash_register", "punch"], "funny": ["laugh_track", "slap"],
    "epic": ["explosion", "applause"], "suspense": ["thunder"], "vice_city": ["siren", "cash_register"],
    "west_coast": ["cash_register", "car_horn"],
}
_recent: Dict[str, List[str]] = {}


@dataclass
class AudioPlan:
    mood: Optional[str] = None
    music: Optional[Path] = None
    sfx: List[Tuple[float, Path, float, str]] = field(default_factory=list)   # (time, file, volume, kind)
    reason: str = ""


def _w(word: Dict[str, Any]) -> str:
    return re.sub(r"[^\w💀😂']", "", str(word.get("word", "")).lower())


def choose_mood(words: Sequence[Dict[str, Any]], duration: float, hl: Dict[str, Any], scene: Optional[str],
                peaks: Sequence[float], job_id: str, seed: str, ranked: bool = False) -> Tuple[str, str]:
    from pipeline.live_spike_detector import HYPE_WORDS
    from pipeline.post_writer import _detect_game
    toks = [_w(x) for x in words]
    try:
        from core.clip_library import job_label
        label = job_label(job_id) or ""
    except Exception:
        label = ""
    gta = _detect_game(str(hl.get("title") or ""), label, " ".join(str(x.get("word", "")) for x in words)) == "GTA"
    if scene is None and _detect_game(str(hl.get("title") or ""), " ".join(str(x.get("word", "")) for x in words)):
        scene = "gameplay"   # a game is named in the title or the talk
    dur = max(1.0, duration)
    n = max(1, len(toks))
    hype = sum(t in HYPE_WORDS for t in toks) + sum(str(x.get("word", "")).endswith("!") for x in words) * 0.5
    funny = sum(t in FUNNY for t in toks)
    susp = sum(t in SUSPENSE for t in toks) + sum("?" in str(x.get("word", "")) for x in words)
    emo = sum(t in TRIUMPH for t in toks)       # big wins -> epic
    heart = sum(t in HEARTFELT for t in toks)   # warm / soft -> piano, calm, dreamy
    relax = sum(t in RELAX for t in toks)       # unwinding -> peaceful, satisfying
    wps = len(toks) / dur
    peak_d = len(peaks) / dur * 10
    chat = hl.get("source") == "chat_reaction"
    s = {
        "hype": 2.2 * hype / n * 10 + (1.2 if chat else 0) + 0.15 * peak_d + (0.45 if scene == "gameplay" else 0),
        "gaming": (0.75 if scene == "gameplay" else 0) + 0.5 * hype / n * 10,
        "edm": (0.6 if scene == "gameplay" else 0.2) + 0.2 * peak_d + (0.3 if wps < 1.0 else 0),
        "funny": 3.0 * funny / n * 10 + (0.4 if funny >= 2 else 0),
        "suspense": 1.6 * susp / n * 10 * min(1.0, susp / 2) + (0.2 if 1.0 < wps < 2.6 and susp else 0),
        "chill": (0.9 if wps < 1.6 and hype == 0 else 0.2) + (0.6 if scene in ("chatting", "video_call") else 0),
        "epic": 2.5 * emo / n * 10 + 0.1 * peak_d,
        # GTA (named in the talk, the title or the stream's name): its night-drive / cruise vibe
        "vice_city": (2.6 if gta else 0.0) + 0.2 * hype / n * 10 + 0.1 * peak_d,
        "west_coast": (2.4 if gta else 0.0) + (0.25 if wps < 2.2 else 0) + 0.8 * funny / n * 10,
    }
    calm = (0.85 if wps < 1.8 and hype == 0 and not chat else 0.0) + (0.5 if scene in ("chatting", "video_call") else 0)         - 0.05 * peak_d
    s.update({
        "calm": calm * 0.95 + 0.6 * heart / n * 10,
        "peaceful": calm * 0.85 + (0.3 if wps < 0.8 else 0) + 1.6 * relax / n * 10,
        "satisfying": (0.75 if wps < 1.2 and hype == 0 and not chat else 0.1) + (0.25 if scene in ("video", "gameplay") else 0)
        + 0.6 * relax / n * 10,
        "dreamy": calm * 0.8 + 0.8 * heart / n * 10,
        "acoustic": calm * 0.85 + (0.25 if scene == "chatting" else 0),
        "piano": calm * 0.8 + 1.4 * heart / n * 10,
    })
    if gta:   # a GTA clip always gets one of the GTA-vibe styles (the user's choice for GTA streams)
        top = max(s.values())
        s["vice_city"], s["west_coast"] = top + 0.6, top + 0.5
    last = _recent.get(job_id, [])[-2:]
    for m in last:
        s[m] -= 0.35   # vary the soundtrack across a batch / live session
    jitter = int(hashlib.md5(seed.encode()).hexdigest()[:6], 16) / 0xFFFFFF
    for i, m in enumerate(s):
        s[m] += 0.08 * ((jitter * (i + 3)) % 1.0)
    mood = max(s, key=s.get)
    whys = {
        "hype": "chat went wild" if chat else "lots of hype words and loud moments",
        "gaming": "gameplay on screen",
        "edm": "fast action with little talking",
        "funny": "funny reactions",
        "suspense": "questions and build-up",
        "chill": "calm talking",
        "epic": "a big emotional moment",
        "calm": "calm talking",
        "peaceful": "a slow, quiet moment",
        "satisfying": "a steady, relaxed moment",
        "dreamy": "a soft, feel-good moment",
        "acoustic": "easy-going chat",
        "piano": "a heartfelt moment",
        "vice_city": "GTA: neon night-drive vibe",
        "west_coast": "GTA: laid-back cruise vibe",
    }
    if ranked:   # every style, best fit first (for the clip editor's suggestions)
        return [(m, whys[m]) for m in sorted(s, key=s.get, reverse=True)]
    _recent.setdefault(job_id, []).append(mood)
    return mood, whys[mood]


def plan_clip_audio(*, job_id: str, clip_key: str, duration: float, words: Sequence[Dict[str, Any]],
                    hl: Dict[str, Any], scene: Optional[str], peaks: Sequence[float], cut_points: Sequence[float],
                    music: bool, sfx_on: bool, mood_choice: str = "auto", sfx_level: str = "normal",
                    explicit_music: Optional[str] = None, loudest: Optional[float] = None) -> AudioPlan:
    """Music style + sound effect placements for one clip."""
    from pipeline.live_spike_detector import HYPE_WORDS
    ensure_library()
    plan = AudioPlan()
    dur = max(1.0, float(duration))
    pick = lambda pool, k: pool[int(hashlib.md5(f"{clip_key}:{k}".encode()).hexdigest()[:8], 16) % len(pool)]  # noqa: E731

    if mood_choice in MOODS:
        mood, why = mood_choice, "your pick"
    else:
        mood, why = choose_mood(words, dur, hl, scene, peaks, job_id, clip_key)
    plan.mood = mood
    parts = []
    if music:
        if explicit_music and Path(explicit_music).is_file():
            plan.music = Path(explicit_music)
            parts.append(f"music: {plan.music.stem}")
        else:
            plan.music = pick(music_pool(mood), "music")
            parts.append(f"music: {MOODS[mood]} ({why})")

    if sfx_on:
        cap = {"light": 4, "normal": 8, "lots": 14}.get(sfx_level, 8)
        cap = min(cap, max(3, int(dur / (4.0 if sfx_level == "light" else 2.5 if sfx_level == "normal" else 1.6))))
        ev: List[Tuple[float, str]] = [(0.0, pick(["whoosh", "swoosh"], "open"))]
        for i, t in enumerate(cut_points):
            if 0.3 < t < dur - 0.3:
                ev.append((t, ["swoosh", "pop", "whoosh", "click"][i % 4]))
        accents = MOOD_ACCENTS[mood] + [k for k in RECORDED_ACCENTS.get(mood, []) if k in SFX_KINDS]
        funny_kinds = ["thud", "boing", "record_scratch"] + [k for k in ("sad_trombone", "crickets") if k in SFX_KINDS]
        last_acc = -9.0
        for x in words:
            tok, t = _w(x), float(x.get("start", 0))
            if t - last_acc < 3.0 or t < 0.8 or t > dur - 0.8:
                continue
            if tok in FUNNY:
                ev.append((t + 0.1, pick(funny_kinds, f"funny{t}")))
                last_acc = t
            elif tok in HYPE_WORDS and sfx_level != "light":
                ev.append((t, pick(accents, f"acc{t}")))
                last_acc = t
        if loudest is not None and mood in ("hype", "epic", "edm", "gaming", "suspense"):
            p = float(loudest)
            if 2.5 < p < dur - 0.5 and all(abs(p - t) > 1.2 for t, _ in ev):
                ev.append((max(0.2, p - 1.6), "riser"))   # builds up into the loudest moment
                ev.append((p, "impact" if mood != "gaming" else "zap"))
        ev.sort()
        kept: List[Tuple[float, str]] = []
        for t, k in ev:
            if all(abs(t - t2) > 0.6 for t2, _ in kept):
                kept.append((t, k))
        kept = kept[:1] + sorted(kept[1:], key=lambda e: (e[1] in ("pop", "click", "swoosh"), e[0]))[: cap - 1]
        kept.sort()
        for t, k in kept:
            plan.sfx.append((round(t, 2), pick(sfx_pool(k), f"{k}{t}"), SFX_VOLUME.get(k, 0.5), k))
        names = {}
        for _, _, _, k in plan.sfx:
            names[k] = names.get(k, 0) + 1
        parts.append("sound effects: " + ", ".join(f"{k.replace('_', ' ')}" + (f" x{c}" if c > 1 else "") for k, c in names.items()))
    plan.reason = "; ".join(parts)
    return plan
