"""
Thumbnail Maker: turns any uploaded clip into click-worthy thumbnails plus title, caption and
hashtag suggestions.

Steps: transcribe the clip (faster-whisper), rank frames (sharpness, a visible face, loud
moments), write the copy (Gemini with the user's key, a local Ollama model, or the offline
writer in post_writer), then render three thumbnail designs with FFmpeg:
  - band:    the frame with a dark band and big yellow/white words (the library's look)
  - headline: words across the top over a darkened strip
  - sticker: punch-in on the face, words on bright colour blocks
Vertical sources get 1080x1920 thumbnails (Shorts/TikTok/Reels); landscape sources 1280x720.
"""

import json
import logging
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.config import STORAGE_DIR

logger = logging.getLogger("autoshorts.thumbnail_studio")

STUDIO_DIR = STORAGE_DIR / "thumbnails"
STYLES = ("band", "headline", "sticker")
STYLE_LABELS = {"band": "Bold band", "headline": "Headline", "sticker": "Sticker pop"}

_packs: Dict[str, Dict[str, Any]] = {}
_lock = threading.Lock()


KEEP_DAYS = 7          # thumbnail sets (and their copy of the clip) are deleted after this
_last_cleanup = {"at": 0.0}


def cleanup_old_packs(max_age_days: float = KEEP_DAYS) -> int:
    """
    Deletes thumbnail sets whose folder was last touched more than max_age_days ago, plus
    leftover uploads that never became a set. Runs at startup and at most hourly on new sets.
    Library clips are never touched: only storage/thumbnails and thumbsrc_* uploads.
    """
    import shutil
    from core.config import UPLOADS_DIR
    _last_cleanup["at"] = time.time()
    cutoff = time.time() - max_age_days * 86400
    removed = 0
    if STUDIO_DIR.exists():
        for d in STUDIO_DIR.iterdir():
            if not d.is_dir() or not re.fullmatch(r"[0-9a-f]{12}", d.name):
                continue
            newest = max([f.stat().st_mtime for f in d.iterdir()] + [d.stat().st_mtime])
            if newest < cutoff:
                with _lock:
                    if _packs.get(d.name, {}).get("status") == "working":
                        continue
                    _packs.pop(d.name, None)
                shutil.rmtree(d, ignore_errors=True)
                removed += 1
    for f in UPLOADS_DIR.glob("thumbsrc_*"):
        if f.stat().st_mtime < time.time() - 86400:
            f.unlink(missing_ok=True)
    if removed:
        logger.info(f"[Thumbnails] Deleted {removed} thumbnail set(s) older than {max_age_days:g} days")
    return removed


# ------------------------------------------------------------------------------------------------
# Jobs
# ------------------------------------------------------------------------------------------------
def get_pack(pack_id: str) -> Optional[Dict[str, Any]]:
    with _lock:
        p = _packs.get(pack_id)
        return json.loads(json.dumps(p)) if p else None


def _update(pack_id: str, **kw: Any) -> None:
    with _lock:
        _packs[pack_id].update(kw)


def start_pack(video: Path, source_name: str, context: str = "", provider: Optional[str] = None,
               api_key: Optional[str] = None, delete_source: bool = False) -> str:
    """Starts making a thumbnail pack in a background thread; poll get_pack(pack_id)."""
    if time.time() - _last_cleanup["at"] > 3600:
        threading.Thread(target=cleanup_old_packs, name="thumbs-cleanup", daemon=True).start()
    pack_id = uuid.uuid4().hex[:12]
    out_dir = STUDIO_DIR / pack_id
    out_dir.mkdir(parents=True, exist_ok=True)
    with _lock:
        _packs[pack_id] = {
            "pack_id": pack_id, "status": "working", "progress": 2, "stage": "Getting your clip ready...",
            "source_name": source_name, "context": context, "orientation": None,
            "thumbnails": [], "titles": [], "description": "", "hashtags": [], "thumbnail_texts": [],
            "transcript": "", "writer": "", "error": None, "created_at": time.time(),
        }
    args = (pack_id, Path(video), out_dir, context, provider, api_key, delete_source)
    threading.Thread(target=_run, args=args, name=f"thumbs-{pack_id}", daemon=True).start()
    return pack_id


def _run(pack_id: str, video: Path, out_dir: Path, context: str, provider: Optional[str],
         api_key: Optional[str], delete_source: bool) -> None:
    try:
        from pipeline.video_processor import get_video_dimensions
        w, h, duration = get_video_dimensions(str(video))
        if not w or not h:
            raise RuntimeError("This file has no readable video. Try an MP4, MOV, MKV or WEBM clip.")
        duration = duration or 30.0
        vertical = h > w
        size = (1080, 1920) if vertical else (1280, 720)
        _update(pack_id, orientation="vertical" if vertical else "landscape", duration=round(duration, 1),
                progress=10, stage="Listening to the clip...")

        words = _transcribe(video, duration)
        transcript = " ".join(str(x.get("word", "")).strip() for x in words).strip()
        _update(pack_id, transcript=transcript[:600], progress=45, stage="Finding the most eye-catching frames...")

        times = _rank_frames(video, duration, k=3)
        _update(pack_id, progress=60, stage="Writing titles and a caption...")

        copy = _write_copy(words, transcript, context, provider, api_key)
        _update(pack_id, titles=copy["titles"], description=copy["description"], hashtags=copy["hashtags"],
                thumbnail_texts=copy["thumbnail_texts"], writer=copy["writer"], progress=72,
                stage="Designing thumbnails...")

        thumbs = []
        for i, style in enumerate(STYLES):
            text = copy["thumbnail_texts"][i % len(copy["thumbnail_texts"])]
            t = times[i % len(times)]
            name = f"{style}_1.jpg"
            render_thumbnail(video, out_dir / name, text, t, size, style, hide_captions=vertical and bool(words))
            thumbs.append({"name": name, "style": style, "label": STYLE_LABELS[style], "text": text,
                           "time": round(t, 2), "width": size[0], "height": size[1], "version": 1})
            _update(pack_id, thumbnails=list(thumbs), progress=72 + 9 * (i + 1))
        _update(pack_id, status="done", progress=100, stage="Your thumbnails are ready",
                hide_captions=vertical and bool(words))
        # Keep the source next to the pack so a thumbnail can be redone with new text later.
        src_copy = out_dir / ("source" + video.suffix.lower())
        if delete_source:
            video.replace(src_copy)
        else:
            import shutil
            shutil.copy2(video, src_copy)
        _update(pack_id, source_path=str(src_copy))
    except Exception as e:
        logger.exception(f"[Thumbnails] pack {pack_id} failed")
        _update(pack_id, status="failed", error=str(e)[:300], stage="Could not make thumbnails")
        if delete_source:
            Path(video).unlink(missing_ok=True)


def rerender(pack_id: str, name: str, text: str, style: Optional[str] = None,
             time_sec: Optional[float] = None) -> Dict[str, Any]:
    """Redraws one thumbnail with new words (and optionally another style or frame)."""
    pack = get_pack(pack_id)
    if not pack or pack.get("status") != "done":
        raise ValueError("This thumbnail set is not ready.")
    item = next((t for t in pack["thumbnails"] if t["name"] == name), None)
    if not item:
        raise ValueError("Thumbnail not found.")
    src = Path(pack.get("source_path") or "")
    if not src.exists():
        raise ValueError("The uploaded clip is gone; upload it again to redo thumbnails.")
    style = style if style in STYLES else item["style"]
    t = float(time_sec) if time_sec is not None else float(item["time"])
    text = re.sub(r"\s+", " ", text).strip()[:40] or item["text"]
    version = int(item.get("version", 1)) + 1
    new_name = f"{style}_{version}.jpg"
    render_thumbnail(src, STUDIO_DIR / pack_id / new_name, text, t, (item["width"], item["height"]), style,
                     hide_captions=bool(pack.get("hide_captions")))
    new_item = {**item, "name": new_name, "style": style, "label": STYLE_LABELS[style], "text": text,
                "time": round(t, 2), "version": version}
    with _lock:
        thumbs = _packs[pack_id]["thumbnails"]
        _packs[pack_id]["thumbnails"] = [new_item if x["name"] == name else x for x in thumbs]
    return new_item


def thumbnail_path(pack_id: str, name: str) -> Optional[Path]:
    if not re.fullmatch(r"[0-9a-f]{12}", pack_id) or not re.fullmatch(r"[a-z]+_\d+\.jpg", name):
        return None
    p = STUDIO_DIR / pack_id / name
    return p if p.exists() else None


# ------------------------------------------------------------------------------------------------
# Transcript, frames, copy
# ------------------------------------------------------------------------------------------------
def _transcribe(video: Path, duration: float) -> List[Dict[str, Any]]:
    import tempfile
    from pipeline.audio_extractor import extract_audio
    from pipeline.whisper_client import LocalTranscriber
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "a.wav"
        try:
            extract_audio(str(video), str(wav))
        except Exception as e:  # silent clip / no audio track: thumbnails still work
            logger.info(f"[Thumbnails] no usable audio ({e}); writing copy without a transcript")
            return []
        try:
            return LocalTranscriber(model_size="small").transcribe(str(wav)).get("words", [])
        except Exception as e:
            logger.warning(f"[Thumbnails] transcription failed: {e}")
            return []


def _grab(video: Path, t: float, width: int = 640):
    """One frame at t as a small BGR image. FFmpeg seeks by keyframe and decodes on the GPU when
    it can, so 4K / AV1 sources stay fast (OpenCV seeking decodes them on the CPU, ~6 s a frame)."""
    import numpy as np
    from pipeline.video_processor import get_video_dimensions
    w, h, _ = get_video_dimensions(str(video))
    if not w or not h:
        return None
    height = max(2, int(round(width * h / w / 2)) * 2)
    for hw in (["-hwaccel", "auto"], []):
        res = subprocess.run(["ffmpeg", "-v", "error", *hw, "-ss", f"{max(0.0, t):.2f}", "-i", str(video),
                              "-frames:v", "1", "-vf", f"scale={width}:{height}", "-f", "rawvideo",
                              "-pix_fmt", "bgr24", "-"], capture_output=True, timeout=60)
        if res.returncode == 0 and len(res.stdout) == width * height * 3:
            return np.frombuffer(res.stdout, np.uint8).reshape(height, width, 3)
    return None


def _rank_frames(video: Path, duration: float, k: int = 3) -> List[float]:
    """The k best distinct moments: sharp, a visible face, loud, well exposed."""
    import cv2
    from pipeline.face_tracker import face_tracker
    from pipeline.template_registry import audio_peaks

    lo, hi = min(1.0, duration * 0.1), max(duration - 1.0, duration * 0.9)
    peaks = [p for p in audio_peaks(str(video), 0.0, duration, max_peaks=6) if lo <= p <= hi]
    cands = [(t, True) for t in peaks] + [(lo + (hi - lo) * f, False) for f in (0.05, 0.2, 0.35, 0.5, 0.65, 0.8, 0.95)]
    scored: List[Tuple[float, float]] = []
    for t, is_peak in cands:
        fr = _grab(video, t)
        if fr is None:
            continue
        small = cv2.resize(fr, (320, int(320 * fr.shape[0] / max(fr.shape[1], 1))))
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        sharp = min(cv2.Laplacian(gray, cv2.CV_64F).var(), 800) / 800
        face = face_tracker.detect_face_in_frame(fr)
        face_s = 0.0 if not face else 0.5 + min(face[2] * face[3] * 6, 0.4)  # bigger faces read better
        colour = min(cv2.cvtColor(small, cv2.COLOR_BGR2HSV)[:, :, 1].mean() / 160, 1.0) * 0.2
        s = sharp + face_s + colour + (0.3 if is_peak else 0) - abs(gray.mean() - 125) / 400
        scored.append((s, t))
    picked: List[float] = []
    for _, t in sorted(scored, reverse=True):
        if all(abs(t - p) >= max(1.5, duration * 0.08) for p in picked):
            picked.append(t)
        if len(picked) == k:
            break
    return picked or [duration / 2]


def _local_copy(words: Sequence[Dict[str, Any]], context: str) -> Dict[str, Any]:
    from pipeline.live_spike_detector import HYPE_WORDS
    from pipeline.post_writer import PUNCHY, _clean_quote, _detect_game, _hook_score, _sentences, local_post
    from pipeline.profanity import is_profane

    base = local_post(words, {"source": "upload", "title": context}, context)
    sents = _sentences(words)
    full = " ".join(sents)
    game = _detect_game(context, full)
    in_game = f" in {game}" if game else ""
    short = sorted([s for s in sents if 3 <= len(s.split()) <= 10], key=_hook_score, reverse=True)
    quotes = [_clean_quote(s, 9) for s in short[:2]]
    titles = [base["title"]]
    if quotes:
        titles.append(f"Bro really said \"{quotes[0]}\" 💀")
    if len(quotes) > 1:
        titles.append(f"\"{quotes[1]}\" 😳")
    if game:
        titles.append(f"This {game} moment went completely wrong 💀")
    titles += [f"Nobody expected this{in_game}... 😳", f"The ending is insane{in_game} 🤯", "Watch till the end 👀",
               f"I can't believe this happened{in_game} 😱"]
    titles = [t for t in dict.fromkeys(titles) if len(t) <= 80][:5]

    hype = [w.strip(".,!?").upper() for w in full.split()
            if w.lower().strip(".,!?") in HYPE_WORDS and len(w.strip(".,!?")) > 2 and not is_profane(w)]
    texts = [base["thumbnail_text"]] + [f"{h}!" for h in hype[:2]] + list(PUNCHY)
    if quotes:
        q_words = quotes[0].strip("\"'.").split()
        if 1 <= len(q_words) <= 3:
            texts.insert(1, " ".join(q_words).upper())
    texts = [t for t in dict.fromkeys(x.strip() for x in texts) if 1 <= len(t) <= 22][:3]
    return {"titles": titles, "description": base["description"], "hashtags": base["hashtags"],
            "thumbnail_texts": texts, "writer": "built-in writer"}


def _ai_copy(transcript: str, context: str, provider: Optional[str], api_key: Optional[str]) -> Optional[Dict[str, Any]]:
    import httpx
    from core.config import GEMINI_MODEL
    from pipeline.post_writer import _ollama_up
    prompt = (
        "You are a viral short-form video editor. Write click-worthy copy for this clip.\n"
        f"What the creator says it is about: {context or 'not given'}\n"
        f"Transcript: \"{transcript[:1800] or '(no speech)'}\"\n\n"
        "Return ONLY JSON with keys:\n"
        "titles: array of 5 different titles (max 70 chars each, curiosity/suspense, 1 emoji each, honest - no fake claims),\n"
        "thumbnail_texts: array of 3 different thumbnail overlays (2-4 ALL CAPS words, punchy, no emoji),\n"
        "description: a caption of 2-3 short lines that teases the payoff and ends with a call to action,\n"
        "hashtags: array of 6-10 hashtags starting with #, including #shorts."
    )
    try:
        if provider == "gemini" and api_key:
            r = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json={"contents": [{"parts": [{"text": prompt}]}],
                      "generationConfig": {"temperature": 0.9, "responseMimeType": "application/json"}},
                timeout=40)
            r.raise_for_status()
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            writer = f"Gemini ({GEMINI_MODEL})"
        elif _ollama_up():
            tags = httpx.get("http://localhost:11434/api/tags", timeout=2).json().get("models", [])
            model = next((m["name"] for m in tags if "llama" in m["name"] or "mistral" in m["name"]), tags[0]["name"])
            r = httpx.post("http://localhost:11434/api/generate",
                           json={"model": model, "prompt": prompt, "format": "json", "stream": False}, timeout=90)
            r.raise_for_status()
            text = r.json().get("response", "")
            writer = f"Ollama ({model})"
        else:
            return None
        data = json.loads(text)
        titles = [str(t).strip()[:90] for t in data.get("titles") or [] if str(t).strip()]
        texts = [re.sub(r"[^\w !?'.-]", "", str(t)).upper().strip()[:22] for t in data.get("thumbnail_texts") or []]
        texts = [t for t in texts if t]
        if len(titles) < 2 or not texts:
            return None
        tags = [t if str(t).startswith("#") else f"#{t}" for t in data.get("hashtags") or []][:12]
        return {"titles": titles[:5], "thumbnail_texts": texts[:3], "description": str(data.get("description") or ""),
                "hashtags": tags, "writer": writer}
    except Exception as e:
        logger.info(f"[Thumbnails] AI writer unavailable ({type(e).__name__}: {e}); using the built-in writer")
        return None


def _write_copy(words, transcript: str, context: str, provider: Optional[str], api_key: Optional[str]) -> Dict[str, Any]:
    local = _local_copy(words, context)
    ai = _ai_copy(transcript, context, provider, api_key) if (transcript or context) else None
    if not ai:
        return local
    ai["description"] = ai["description"] or local["description"]
    ai["hashtags"] = ai["hashtags"] or local["hashtags"]
    if len(ai["thumbnail_texts"]) < 3:
        ai["thumbnail_texts"] += [t for t in local["thumbnail_texts"] if t not in ai["thumbnail_texts"]]
    return ai


# ------------------------------------------------------------------------------------------------
# Rendering
# ------------------------------------------------------------------------------------------------
def _face_crop(video: Path, t: float, W: int, H: int, zoom: float) -> str:
    """crop expression that punches in by `zoom` around the face at time t (centre if none)."""
    from pipeline.face_tracker import face_tracker
    fr = _grab(video, t)
    cx, cy = 0.5, 0.42
    if fr is not None:
        face = face_tracker.detect_face_in_frame(fr)
        if face:
            cx, cy = face[0], face[1]
    cw, ch = f"iw/{zoom}", f"ih/{zoom}"
    return (f"crop={cw}:{ch}:x='max(0,min(iw-{cw},iw*{cx:.3f}-{cw}/2))':"
            f"y='max(0,min(ih-{ch},ih*{cy:.3f}-{ch}*0.42))',")


def render_thumbnail(video: Path, out_jpg: Path, text: str, t: float, size: Tuple[int, int], style: str,
                     hide_captions: bool = False) -> Path:
    from pipeline.template_registry import drawtext_text, get_system_fontfile
    W, H = size
    font = get_system_fontfile("Impact")
    fp = f"fontfile='{font}':" if font else ""
    words = text.upper().split() or ["WATCH", "THIS"]
    joined = " ".join(words)
    max_line = 12 if W < H else 14
    lines = [joined] if len(joined) <= max_line else [" ".join(words[: (len(words) + 1) // 2]), " ".join(words[(len(words) + 1) // 2:])]
    lines = [ln for ln in lines if ln][:2]
    longest = max(len(ln) for ln in lines)
    unit = W / 1080 if W < H else H / 720
    size_px = int((170 if longest <= 8 else 140 if longest <= 12 else 110) * unit) if W < H else \
        int((150 if longest <= 8 else 120 if longest <= 12 else 96) * unit)
    gap = int(28 * unit)
    block = len(lines) * size_px + (len(lines) - 1) * gap
    grade = "eq=saturation=1.45:contrast=1.15:brightness=0.03,unsharp=5:5:0.8"
    fill = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
    draws: List[str] = []

    def text_line(i: int, line: str, y: str, color: str, extra: str = "") -> str:
        return (f"drawtext={fp}expansion=none:{drawtext_text(line)}:fontsize={size_px}:fontcolor={color}:"
                f"borderw={max(6, int(14 * unit))}:bordercolor=black:shadowx={int(8 * unit)}:shadowy={int(8 * unit)}:"
                f"shadowcolor=black@0.6:x=(w-text_w)/2:y={y}{extra}")

    if style == "band":
        top = int(H * (0.70 if W < H else 0.62)) - block // 2
        draws.append(f"drawbox=x=0:y={top - int(60 * unit)}:w=iw:h={block + int(120 * unit)}:color=black@0.82:t=fill")
        for i, ln in enumerate(lines):
            draws.append(text_line(i, ln, str(top + i * (size_px + gap)), "0xFFE600" if i == 0 else "white"))
        image = fill + grade + ",vignette=PI/5"
    elif style == "headline":
        top = int(H * 0.07)
        draws.append(f"drawbox=x=0:y=0:w=iw:h={top + block + int(90 * unit)}:color=black@0.55:t=fill")
        for i, ln in enumerate(lines):
            draws.append(text_line(i, ln, str(top + i * (size_px + gap)), "white" if i == 0 else "0x5CE1FF"))
        image = fill + grade
    else:  # sticker: punch in on the face, words on bright colour blocks near the bottom
        top = int(H * (0.74 if W < H else 0.64)) - block // 2
        colors = ["0xFF2E88@0.95", "0xFFD400@0.95"]
        fonts = ["white", "black"]
        for i, ln in enumerate(lines):
            pad = int(22 * unit)
            draws.append(
                f"drawtext={fp}expansion=none:{drawtext_text(ln)}:fontsize={size_px}:fontcolor={fonts[i % 2]}:"
                f"box=1:boxcolor={colors[i % 2]}:boxborderw={pad}:x=(w-text_w)/2:y={top + i * (size_px + gap + pad)}")
        image = _face_crop(video, t, W, H, 1.18) + fill + "eq=saturation=1.6:contrast=1.2:brightness=0.04,unsharp=5:5:1.0"
    words_chain = ",".join(draws)
    args = ["-vf", f"{image},{words_chain}"]
    if hide_captions and style != "band":
        # Shorts usually carry burned-in captions around 62-80 % height: frost that strip so the
        # clip's own subtitles do not fight the thumbnail words (the band style covers it anyway).
        y0, hh = int(H * 0.62), int(H * 0.18)
        args = ["-filter_complex",
                f"[0:v]{image},split[a][b];[b]crop={W}:{hh}:0:{y0},boxblur=24:3,eq=brightness=-0.12[s];"
                f"[a][s]overlay=0:{y0},{words_chain}[o]", "-map", "[o]"]
    res = subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                          *args, "-q:v", "2", str(out_jpg)], capture_output=True, text=True, timeout=90)
    if res.returncode != 0 or not out_jpg.exists():
        raise RuntimeError(f"thumbnail render failed: {res.stderr[-300:]}")
    return out_jpg
