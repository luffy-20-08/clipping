"""
Studio editor layers (components/StudioEditor.tsx), rendered on top of a normal clip render.

The Studio opens a clip with its layers apart: the video (trimmed inside its padded edit source),
captions (editable words), texts, pictures, music and sound effects. render_highlight_clip
renders the clip as usual, then:
  - resolve_sounds turns the Studio's sound effects into audio-graph events (pipeline/audio_fx.py),
  - apply_overlays draws texts (PIL PNGs, colour emoji work) and pictures at their times and places,
  - prep_crop (called before the render) cuts the user's own 9:16 crop box out of the source.

Layer positions are fractions of the 1080x1920 frame (x, y = centre), times are seconds of the
finished clip (0 = trim start). Text size is in pixels at 1080 wide.
"""

import logging
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.config import STORAGE_DIR

logger = logging.getLogger("autoshorts.studio")

W, H = 1080, 1920
ASSETS_DIR = STORAGE_DIR / "uploads" / "studio"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
WINDOWS_FONTS = Path("C:/Windows/Fonts")


def assets_dir() -> Path:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    return ASSETS_DIR


def save_asset(data: bytes, filename: str) -> str:
    """Stores an uploaded picture; returns its asset name."""
    ext = Path(filename or "").suffix.lower()
    if ext not in IMAGE_EXTS:
        raise ValueError(f"Pictures must be one of {', '.join(sorted(IMAGE_EXTS))} (got '{ext or 'no extension'}')")
    name = f"{uuid.uuid4().hex[:12]}{ext}"
    (assets_dir() / name).write_bytes(data)
    return name


def asset_path(name: str) -> Optional[Path]:
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.[a-z]{3,4}", name or ""):
        return None
    p = assets_dir() / name
    return p if p.is_file() else None


def fonts() -> List[Dict[str, str]]:
    """Fonts the Studio offers for texts: the caption fonts shipped with the app, plus Impact."""
    from pipeline.fonts import APP_FONTS_DIR
    out = [{"id": "impact", "label": "Impact", "file": ""}] if (WINDOWS_FONTS / "impact.ttf").exists() else []
    for f in sorted(Path(APP_FONTS_DIR).glob("*.ttf")):
        out.append({"id": f.name, "label": re.sub(r"-\d+$", "", f.stem).replace("_", " "), "file": f.name})
    return out


def _font_path(font_id: str) -> str:
    from pipeline.fonts import APP_FONTS_DIR
    if font_id and font_id != "impact":
        p = Path(APP_FONTS_DIR) / Path(font_id).name
        if p.is_file():
            return str(p)
    for p in (WINDOWS_FONTS / "impact.ttf", Path(APP_FONTS_DIR) / "Montserrat-900.ttf"):
        if p.is_file():
            return str(p)
    return "arialbd.ttf"


def _is_emoji(ch: str) -> bool:
    return ord(ch) >= 0x2190 and not ch.isalnum()


def _color(value: Any, default: str) -> str:
    v = str(value or "").strip()
    return v if re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", v) else default


def text_png(layer: Dict[str, Any], out_png: Path) -> Optional[Path]:
    """Draws one text layer as a transparent PNG (wrapped, outlined, optional box behind it)."""
    from PIL import Image, ImageDraw, ImageFont
    text = str(layer.get("text") or "").strip()
    if not text:
        return None
    size = int(max(16, min(240, float(layer.get("size") or 72))))
    max_w = int(W * max(0.2, min(1.0, float(layer.get("width") or 0.85))))
    try:
        font = ImageFont.truetype(_font_path(str(layer.get("font") or "")), size)
    except OSError:
        font = ImageFont.load_default()
    try:
        emoji = ImageFont.truetype(str(WINDOWS_FONTS / "seguiemj.ttf"), size)
    except OSError:
        emoji = font
    outline = int(max(0, min(30, float(layer.get("outline") if layer.get("outline") is not None else size / 12))))
    fill = _color(layer.get("color"), "#FFFFFF")
    stroke = _color(layer.get("outline_color"), "#000000")
    bg = layer.get("bg")
    bg = _color(bg, "") if bg else ""
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))

    def width(s: str) -> float:
        return sum(probe.textlength(ch, font=emoji if _is_emoji(ch) else font) for ch in s) + 2 * outline

    lines: List[str] = []
    for para in text.splitlines() or [text]:
        cur = ""
        for w in para.split():
            trial = f"{cur} {w}".strip()
            if cur and width(trial) > max_w:
                lines.append(cur)
                cur = w
            else:
                cur = trial
        lines.append(cur)
    lines = [l for l in lines if l][:8]
    line_h = int(size * 1.2)
    pad = int(size * 0.35) if bg else 0
    img_w = int(min(W, max(width(l) for l in lines) + 2 * pad + 4))
    img_h = line_h * len(lines) + 2 * outline + 2 * pad + int(size * 0.15)
    img = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if bg:
        d.rounded_rectangle([0, 0, img_w - 1, img_h - 1], radius=int(size * 0.3), fill=bg)
    align = str(layer.get("align") or "center")
    for i, line in enumerate(lines):
        lw = width(line)
        x = pad + outline + ({"left": 0, "right": img_w - 2 * pad - lw}.get(align, (img_w - 2 * pad - lw) / 2))
        y = pad + outline + i * line_h
        run = ""
        for ch in line + "\0":
            if ch == "\0" or _is_emoji(ch):
                if run:
                    d.text((x, y), run, font=font, fill=fill, stroke_width=outline, stroke_fill=stroke)
                    x += d.textlength(run, font=font)
                    run = ""
                if ch != "\0":
                    try:
                        d.text((x, y + size * 0.06), ch, font=emoji, embedded_color=True)
                    except Exception:
                        d.text((x, y), ch, font=emoji, fill=fill)
                    x += d.textlength(ch, font=emoji)
            else:
                run += ch
    img.save(out_png)
    return out_png


def _span(layer: Dict[str, Any], dur: float) -> Optional[Tuple[float, float]]:
    a = max(0.0, float(layer.get("start") or 0.0))
    b = min(dur, float(layer.get("end") if layer.get("end") is not None else dur))
    return (a, b) if b - a >= 0.05 else None


def _anim(layer: Dict[str, Any], a: float) -> str:
    """Optional pop-in: the overlay slides up 40 px over its first 0.25 s."""
    return f"+40*max(0,1-(t-{a:.3f})/0.25)" if layer.get("anim") == "pop" else ""


def apply_overlays(mp4: Path, texts: Sequence[Dict[str, Any]], pictures: Sequence[Dict[str, Any]],
                   dur: float, work_dir: Path) -> bool:
    """Draws the Studio's texts and pictures onto a rendered clip in place. False on failure."""
    from pipeline.video_processor import get_best_video_encoder
    work = Path(work_dir) / f"studio_{uuid.uuid4().hex[:6]}"
    work.mkdir(parents=True, exist_ok=True)
    inputs: List[str] = []
    chain: List[str] = []
    cur = "[0:v]"
    n = 0
    try:
        layers: List[Tuple[str, Dict[str, Any]]] = [("picture", p) for p in pictures] + [("text", t) for t in texts]
        # Lower layers first: the list order is the stacking order the user sees in the Studio.
        layers.sort(key=lambda kv: float(kv[1].get("z") or 0))
        for kind, layer in layers:
            span = _span(layer, dur)
            if not span:
                continue
            if kind == "text":
                png = text_png(layer, work / f"t{n}.png")
                if not png:
                    continue
                src, scale = png, ""
            else:
                src = asset_path(str(layer.get("asset") or ""))
                if not src:
                    logger.warning(f"Studio picture '{layer.get('asset')}' is missing; skipped")
                    continue
                pw = int(W * max(0.05, min(1.0, float(layer.get("w") or 0.4)))) // 2 * 2
                scale = f"scale={pw}:-2,format=rgba,"
            n += 1
            inputs += ["-i", str(src)]
            op = max(0.0, min(1.0, float(layer.get("opacity") if layer.get("opacity") is not None else 1.0)))
            fade = f"colorchannelmixer=aa={op:.2f}," if op < 0.999 else ""
            chain.append(f"[{n}:v]{scale}{fade}format=rgba[ov{n}]")
            a, b = span
            x = f"{float(layer.get('x') if layer.get('x') is not None else 0.5):.4f}*W-w/2"
            y = f"{float(layer.get('y') if layer.get('y') is not None else 0.5):.4f}*H-h/2{_anim(layer, a)}"
            chain.append(f"{cur}[ov{n}]overlay=x='{x}':y='{y}':eof_action=repeat:enable='between(t,{a:.3f},{b:.3f})'[v{n}]")
            cur = f"[v{n}]"
        if not n:
            return True
        codec, enc = get_best_video_encoder()
        out = work / "out.mp4"

        def run(vcodec: List[str]) -> subprocess.CompletedProcess:
            cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(mp4), *inputs,
                   "-filter_complex", ";".join(chain), "-map", cur, "-map", "0:a?", *vcodec,
                   "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(out)]
            return subprocess.run(cmd, capture_output=True, text=True, timeout=600)

        res = run(["-c:v", codec, *enc])
        if res.returncode != 0 and codec != "libx264":
            res = run(["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"])
        if res.returncode != 0 or not out.exists():
            logger.error(f"Studio overlays failed: {res.stderr[-500:]}")
            return False
        shutil.move(str(out), str(mp4))
        logger.info(f"Studio: {n} text / picture layer(s) added")
        return True
    finally:
        shutil.rmtree(work, ignore_errors=True)


def prep_crop(src: str, start: float, dur: float, crop: Dict[str, Any], out: Path) -> Path:
    """Cuts [start, start+dur) of the source with the user's crop box (fractions of the frame)."""
    from pipeline.video_processor import get_best_video_encoder
    x, y = max(0.0, float(crop.get("x") or 0)), max(0.0, float(crop.get("y") or 0))
    w, h = min(1.0 - x, float(crop.get("w") or 1)), min(1.0 - y, float(crop.get("h") or 1))
    vf = f"crop=trunc(iw*{w:.4f}/2)*2:trunc(ih*{h:.4f}/2)*2:trunc(iw*{x:.4f}):trunc(ih*{y:.4f})"
    codec, enc = get_best_video_encoder()

    def run(vcodec: List[str]) -> subprocess.CompletedProcess:
        cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(src),
               "-vf", vf, *vcodec, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(out)]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=600)

    res = run(["-c:v", codec, *enc])
    if res.returncode != 0 and codec != "libx264":
        res = run(["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"])
    if res.returncode != 0:
        raise RuntimeError(f"Crop failed: {res.stderr[-300:]}")
    return out


def resolve_sounds(sounds: Sequence[Dict[str, Any]], dur: float) -> List[Tuple[float, str, float]]:
    """Studio sound effects -> (time, file, volume) events for the audio graph."""
    from pipeline.sound_library import SFX_KINDS, SFX_VOLUME, ensure_library, sfx_pool
    ensure_library()
    out: List[Tuple[float, str, float]] = []
    for s in sounds:
        kind = str(s.get("kind") or "")
        if kind not in SFX_KINDS:
            continue
        t = float(s.get("at") or 0.0)
        if not 0 <= t < dur - 0.05:
            continue
        pool = sfx_pool(kind)
        if not pool:
            continue
        f = pool[int(s.get("variant") or 0) % len(pool)]
        vol = float(s.get("volume") if s.get("volume") is not None else SFX_VOLUME.get(kind, 0.5))
        out.append((round(t, 3), str(f), max(0.0, min(1.5, vol))))
    out.sort()
    return out
