"""
Previews for the settings page:
- music_preview(style): a 14 s MP3 of that music style, so you can hear it before choosing.
- caption_preview(style): a 6 s vertical sample clip with captions rendered by the real
  subtitle generator + FFmpeg, so the card shows exactly how that style pops and highlights.
Both are made once and cached in storage/assets/library/v<N>/previews/.
"""

import hashlib
import logging
import re
import subprocess
import threading
from pathlib import Path
from typing import Optional

logger = logging.getLogger("autoshorts.previews")

_locks: dict = {}
_master_lock = threading.Lock()

# Sample line for caption previews: hype words, a question and a payoff so each style's
# karaoke highlight, emoji and colour behaviour all show up.
SAMPLE = ("WAIT what just happened? This is INSANE bro, watch the next word light up "
          "and pop right on time. Nobody saw that coming!")
PREVIEW_SECONDS = 6.5


def _dir() -> Path:
    from pipeline.sound_library import LIB_DIR
    d = LIB_DIR / "previews"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _lock_for(key: str) -> threading.Lock:
    with _master_lock:
        return _locks.setdefault(key, threading.Lock())


def music_preview(style: str) -> Optional[Path]:
    from pipeline.sound_library import MOODS, ensure_library, music_path
    if style not in MOODS:
        return None
    out = _dir() / f"music_{style}.mp3"
    with _lock_for(out.name):
        if out.exists():
            return out
        ensure_library()
        src = music_path(style, 0)
        tmp = out.with_suffix(".tmp.mp3")
        res = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-t", "14", "-af", "afade=t=in:d=0.3,afade=t=out:st=12.5:d=1.5",
             "-c:a", "libmp3lame", "-b:a", "128k", str(tmp)], capture_output=True, text=True, timeout=60)
        if res.returncode != 0:
            logger.warning(f"[Preview] music {style} failed: {res.stderr[-200:]}")
            return None
        tmp.replace(out)
    return out


def _sample_words():
    words, t = [], 0.25
    for raw in SAMPLE.split():
        dur = 0.22 + 0.035 * len(raw.strip(",.?!"))
        words.append({"word": raw, "start": round(t, 2), "end": round(t + dur, 2)})
        t += dur + (0.28 if raw.endswith((".", "?", "!", ",")) else 0.06)
    return words


def caption_preview(style: str, text_color: Optional[str] = None, highlight_color: Optional[str] = None) -> Optional[Path]:
    from pipeline.subtitle_generator import STYLE_ALIASES, STYLE_CONFIGS, generate_ass_subtitles
    style = STYLE_ALIASES.get(style, style)
    if style not in STYLE_CONFIGS:
        return None
    colours = [c for c in (text_color, highlight_color) if c and re.fullmatch(r"#?[0-9A-Fa-f]{6}", c)]
    tag = ("_" + hashlib.md5("|".join(colours).encode()).hexdigest()[:8]) if colours else ""
    out = _dir() / f"captions_{style}{tag}.mp4"
    with _lock_for(out.name):
        if out.exists():
            return out
        ass = out.with_suffix(".ass")
        generate_ass_subtitles(words=_sample_words(), output_ass_path=str(ass), style=style,
                               video_width=1080, video_height=1920,
                               text_color=text_color if colours else None,
                               highlight_color=highlight_color if colours else None)
        # A soft moving backdrop in the app's colours stands in for the video behind the captions.
        bg = (f"gradients=s=540x960:d={PREVIEW_SECONDS}:r=30:speed=0.02:c0=0x1d3b8f:c1=0x0e7490:c2=0x5b1a4a:"
              f"nb_colors=3:seed=7")
        from pipeline.fonts import APP_FONTS_DIR
        import os
        fonts_rel = Path(os.path.relpath(APP_FONTS_DIR, out.parent)).as_posix()
        # FFmpeg runs inside the preview folder so the .ass is a plain relative name: an escaped
        # absolute Windows path ("O\:/...") silently renders no captions at all.
        vf = f"eq=brightness=-0.12:saturation=1.1,noise=alls=5:allf=t,subtitles=filename={ass.name}:fontsdir={fonts_rel}"
        tmp = out.with_suffix(".tmp.mp4")
        res = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", bg, "-vf", vf, "-t", str(PREVIEW_SECONDS),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
             "-an", tmp.name], capture_output=True, text=True, timeout=120, cwd=str(out.parent))
        ass.unlink(missing_ok=True)
        if res.returncode != 0:
            logger.warning(f"[Preview] captions {style} failed: {res.stderr[-300:]}")
            tmp.unlink(missing_ok=True)
            return None
        tmp.replace(out)
    return out


def build_all_previews() -> None:
    """Startup (background): make every music + caption preview so the first click is instant."""
    from pipeline.sound_library import MOODS
    from pipeline.subtitle_generator import STYLE_CONFIGS
    made = 0
    for m in MOODS:
        if music_preview(m):
            made += 1
    for s in STYLE_CONFIGS:
        if caption_preview(s):
            made += 1
    logger.info(f"[Preview] {made} music / caption previews ready")
