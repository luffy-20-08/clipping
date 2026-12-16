"""
Audio options for rendered shorts, built as an FFmpeg audio filter graph from [0:a] to [outa]:

- Profanity Censor: speech muted over each profane word with a 1 kHz bleep in its place.
- Background Music: a music bed under the clip, auto-ducked (sidechain compressed) whenever
  someone speaks. Uses bg_music_path if given, else a random file from storage/assets/music/
  (drop your own .mp3/.wav/.m4a/.ogg there), else a soft synthesized pad.
- Cut Sound FX: a whoosh at the start of the clip and a pop at every silence-trim jump cut.

Music/SFX files are pulled in with the amovie source filter, so the FFmpeg command keeps a
single -i input.
"""

import logging
import random
import subprocess
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from core.config import STORAGE_DIR

logger = logging.getLogger("autoshorts.audio_fx")

ASSETS = STORAGE_DIR / "assets"
MUSIC_DIR = ASSETS / "music"
SFX_DIR = ASSETS / "sfx"
MUSIC_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"}
FMT = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"


def _esc(path: Path) -> str:
    p = path.resolve().as_posix()
    return p.replace(":", r"\:").replace("'", r"\'")


def _synth(out: Path, lavfi: str, seconds: float) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    if not out.exists():
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", lavfi, "-t", f"{seconds}",
             "-ar", "48000", "-ac", "2", str(out)],
            check=True, timeout=60,
        )
        logger.info(f"Generated audio asset {out.name}")
    return out


def whoosh_file() -> Path:
    # Pink noise swelling in and out through a band-pass: a soft "whoosh".
    return _synth(SFX_DIR / "whoosh.wav",
                  "anoisesrc=d=0.7:c=pink:a=0.9,highpass=f=400,lowpass=f=4000,"
                  "afade=t=in:d=0.35,afade=t=out:st=0.35:d=0.35,volume=1.4", 0.7)


def pop_file() -> Path:
    # Short pitched click with a low thump: a "pop" on jump cuts.
    return _synth(SFX_DIR / "pop.wav",
                  "aevalsrc='0.8*sin(2*PI*(900-3000*t)*t)*exp(-38*t)+0.6*sin(2*PI*120*t)*exp(-25*t)':d=0.18", 0.18)


def synth_music_file() -> Path:
    # 32 s soft pad: root + fifth + octave over a C-Am-F-G loop, gentle tremolo, low-passed.
    root = "if(lt(mod(t\\,8)\\,2)\\,130.81\\,if(lt(mod(t\\,8)\\,4)\\,110\\,if(lt(mod(t\\,8)\\,6)\\,87.31\\,98)))"
    expr = (f"(0.30*sin(2*PI*{root}*t)+0.20*sin(2*PI*{root}*1.5*t)+0.15*sin(2*PI*{root}*2*t)"
            f"+0.08*sin(2*PI*{root}*3*t))*(0.85+0.15*sin(2*PI*0.25*t))")
    return _synth(MUSIC_DIR / "_autoshorts_pad.wav",
                  f"aevalsrc='{expr}':d=32:s=48000,lowpass=f=1800,afade=t=in:d=0.5,afade=t=out:st=31.5:d=0.5", 32)


def pick_music(explicit: Optional[str] = None) -> Path:
    if explicit and Path(explicit).is_file():
        return Path(explicit)
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    user_tracks = [p for p in MUSIC_DIR.iterdir() if p.suffix.lower() in MUSIC_EXTS and not p.name.startswith("_autoshorts")]
    if user_tracks:
        return random.choice(user_tracks)
    return synth_music_file()


def build_audio_graph(
    duration: float,
    bg_music: bool = False,
    bg_music_path: Optional[str] = None,
    sfx_cuts: bool = False,
    cut_points: Sequence[float] = (),
    profanity_intervals: Sequence[Tuple[float, float]] = (),
    music_file: Optional[str] = None,
    sfx_events: Optional[Sequence[Tuple[float, str, float]]] = None,
    music_volume: float = 0.25,
) -> Optional[str]:
    """
    Returns a filter graph from [0:a] to [outa], or None when no audio option is active.
    music_file / sfx_events come from sound_library.plan_clip_audio (a track that suits the clip
    and effects placed on its moments); without them the old pad + whoosh/pop are used.
    """
    if not (bg_music or sfx_cuts or profanity_intervals):
        return None
    dur = max(0.5, float(duration))
    steps: List[str] = [f"[0:a]{FMT}[a0]"]
    cur = "[a0]"

    if profanity_intervals:
        cond = "+".join(f"between(t\\,{s:.3f}\\,{e:.3f})" for s, e in profanity_intervals)
        steps.append(f"{cur}volume=volume=0:enable='{cond}'[a_mute]")
        steps.append(f"sine=frequency=1000:sample_rate=48000:duration={dur:.3f},{FMT},volume=0.35,"
                     f"volume=volume=0:enable='not({cond})'[a_bleep]")
        steps.append("[a_mute][a_bleep]amix=inputs=2:duration=first:normalize=0[a_cen]")
        cur = "[a_cen]"

    if bg_music:
        music = Path(music_file) if music_file and Path(music_file).is_file() else pick_music(bg_music_path)
        fade_out = max(0.0, dur - 1.5)
        steps.append(
            f"amovie=filename='{_esc(music)}':loop=0,{FMT},atrim=0:{dur:.3f},asetpts=PTS-STARTPTS,"
            f"volume={max(0.0, min(1.0, float(music_volume))):.3f},afade=t=in:d=1,afade=t=out:st={fade_out:.3f}:d=1.5[a_mus]"
        )
        steps.append(f"{cur}asplit=2[a_sp][a_sc]")
        steps.append("[a_mus][a_sc]sidechaincompress=threshold=0.02:ratio=12:attack=15:release=400[a_duck]")
        steps.append("[a_sp][a_duck]amix=inputs=2:duration=first:normalize=0[a_mix]")
        cur = "[a_mix]"
        logger.info(f"Background music: {music.name} (ducked under speech)")

    if sfx_cuts:
        if sfx_events:
            hits = [(float(t), Path(f), float(v)) for t, f, v in sfx_events if 0 <= float(t) < dur - 0.1 and Path(f).is_file()][:32]
        else:
            hits = [(0.0, whoosh_file(), 0.7)] + [(t, pop_file(), 0.8) for t in list(cut_points)[:12] if 0.2 < t < dur - 0.2]
        labels = []
        for i, (t, f, vol) in enumerate(hits):
            ms = int(t * 1000)
            steps.append(f"amovie=filename='{_esc(f)}',{FMT},volume={vol},adelay={ms}:all=1[a_fx{i}]")
            labels.append(f"[a_fx{i}]")
        steps.append(f"{cur}{''.join(labels)}amix=inputs={len(labels) + 1}:duration=first:normalize=0[a_sfx]")
        cur = "[a_sfx]"
        logger.info(f"Sound FX: {len(hits)} effect(s) placed")

    steps.append(f"{cur}alimiter=limit=0.89:level=0[outa]")
    return ";".join(steps)
