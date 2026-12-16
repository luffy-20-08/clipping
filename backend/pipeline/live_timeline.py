"""
Timeline of a live session's recording (Live Streams page, components/LiveTimeline.tsx).

Every live session records the whole stream. The timeline shows it with thumbnails and the clips
already made, plays any part of it, and makes a clip of any range the user picks (with the
layout and caption style they choose), while the stream is still live or after it ended.

Sources: a running session reads its 10 s recorder segments (live_session.RECORDERS); a finished
one reads full_recording.mp4 in its Clips folder. Times are seconds from the start of the
recording.
"""

import asyncio
import hashlib
import logging
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.config import EDIT_PAD_SEC, STORAGE_DIR

logger = logging.getLogger("autoshorts.live_timeline")

CACHE_DIR = STORAGE_DIR / "timeline_cache"
MAX_PREVIEW_SEC = 180.0
MAX_MANUAL_SEC = 180.0
MIN_MANUAL_SEC = 3.0

# job_id -> clips picked by hand: {id, start, end, template, subtitle_style, status, stage, clip_id, error}
MANUAL: Dict[str, List[Dict[str, Any]]] = {}
_TASKS: Dict[str, asyncio.Task] = {}


class TimelineError(Exception):
    pass


# ------------------------------------------------------------------------------------------------
# Source of a session: running recorder or the saved full recording
# ------------------------------------------------------------------------------------------------
def _recorder(job_id: str):
    from pipeline.live_session import RECORDERS
    return RECORDERS.get(job_id)


def _recording(job_id: str) -> Optional[Path]:
    from core.clip_library import session_recording
    return session_recording(job_id)


def _probe(path: Path) -> float:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                             capture_output=True, text=True, timeout=20).stdout.strip()
        return float(out or 0)
    except Exception:
        return 0.0


def _cache(job_id: str) -> Path:
    d = CACHE_DIR / "".join(c if c.isalnum() or c in "-_" else "_" for c in job_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _source(job_id: str) -> Dict[str, Any]:
    rec = _recorder(job_id)
    if rec is not None:
        rec0 = rec.first_recorded_ts()
        if rec0 is not None:
            return {"kind": "live", "rec": rec, "rec0": rec0, "duration": max(0.0, rec.recorded_until() - rec0)}
    path = _recording(job_id)
    if path:
        return {"kind": "file", "path": path, "duration": _probe(path)}
    raise TimelineError("This session has no recording to show (it was deleted, or the stream has not started yet).")


def _concat_input(rec, a_ts: float, b_ts: float, list_file: Path) -> Optional[float]:
    """Writes an FFmpeg concat list of the segments covering [a_ts, b_ts]; returns the offset into it."""
    segs = [s for s in rec.segments() if s[2] > a_ts and s[1] < b_ts]
    if not segs:
        return None
    list_file.write_text("".join(f"file '{p.as_posix()}'\n" for p, _, _ in segs), encoding="utf-8")
    return max(0.0, a_ts - segs[0][1])


# ------------------------------------------------------------------------------------------------
# Timeline data, thumbnails, preview
# ------------------------------------------------------------------------------------------------
def timeline(job_id: str, clips: List[Dict[str, Any]]) -> Dict[str, Any]:
    src = _source(job_id)
    marks = []
    for c in clips:
        w = c.get("stream_window")
        if w and len(w) == 2:
            marks.append({"id": c.get("id"), "start": float(w[0]), "end": float(w[1]),
                          "title": c.get("title") or "", "source": c.get("source") or "",
                          "duration": c.get("duration")})
    return {
        "job_id": job_id, "live": src["kind"] == "live", "duration": round(src["duration"], 2),
        "started_at": src.get("rec0"), "clips": marks,
        "manual": [{k: v for k, v in r.items() if k != "task"} for r in MANUAL.get(job_id, [])][-20:],
        "pad_sec": EDIT_PAD_SEC,
    }


def frame(job_id: str, t: float, width: int = 240) -> Path:
    """A small JPEG of the recording at t seconds (cached per second)."""
    src = _source(job_id)
    t = max(0.0, min(float(t), max(0.0, src["duration"] - 0.5)))
    sec = int(t)
    out = _cache(job_id) / f"f{width}_{sec}.jpg"
    if out.exists() and out.stat().st_size > 0:
        return out
    tmp = out.with_suffix(".part.jpg")
    if src["kind"] == "live":
        rec = src["rec"]
        a = src["rec0"] + sec
        seg = next((s for s in rec.segments() if s[1] <= a < s[2]), None)
        if not seg:
            raise TimelineError("That part is not recorded yet")
        inp, off = str(seg[0]), max(0.0, a - seg[1])
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", inp, "-ss", f"{off:.2f}"]
    else:
        cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{sec:.2f}", "-i", str(src["path"])]
    cmd += ["-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "5", str(tmp)]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0 or not tmp.exists():
        raise TimelineError(f"Could not read a frame at {sec} s: {res.stderr.strip()[-200:]}")
    tmp.replace(out)
    return out


def preview(job_id: str, start: float, end: float) -> Path:
    """A small, quick MP4 of [start, end] of the recording, to watch the picked range."""
    src = _source(job_id)
    start = max(0.0, float(start))
    end = min(float(end), src["duration"])
    if end - start < 0.5:
        raise TimelineError("Pick a longer part of the stream")
    end = min(end, start + MAX_PREVIEW_SEC)
    key = hashlib.sha1(f"{start:.1f}-{end:.1f}".encode()).hexdigest()[:12]
    out = _cache(job_id) / f"p_{key}.mp4"
    if out.exists() and out.stat().st_size > 10_000:
        return out
    tmp = out.with_suffix(".part.mp4")
    list_file = out.with_suffix(".txt")
    if src["kind"] == "live":
        off = _concat_input(src["rec"], src["rec0"] + start, src["rec0"] + end, list_file)
        if off is None:
            raise TimelineError("That part is not recorded yet")
        inp = ["-f", "concat", "-safe", "0", "-i", str(list_file), "-ss", f"{off:.3f}"]
    else:
        inp = ["-ss", f"{start:.3f}", "-i", str(src["path"])]
    cmd = ["ffmpeg", "-y", "-v", "error", *inp, "-t", f"{end - start:.3f}", "-vf", "scale=-2:480",
           "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-c:a", "aac", "-b:a", "96k",
           "-movflags", "+faststart", str(tmp)]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    finally:
        list_file.unlink(missing_ok=True)
    if res.returncode != 0 or not tmp.exists():
        raise TimelineError(f"Could not make the preview: {res.stderr.strip()[-200:]}")
    tmp.replace(out)
    return out


def cleanup(job_id: str) -> None:
    shutil.rmtree(_cache(job_id), ignore_errors=True)


# ------------------------------------------------------------------------------------------------
# A clip of a range the user picked
# ------------------------------------------------------------------------------------------------
def _hms(sec: float) -> str:
    sec = int(max(0, sec))
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def request_clip(job_id: str, start: float, end: float, template: Optional[str],
                 subtitle_style: Optional[str], title: Optional[str] = None) -> Dict[str, Any]:
    src = _source(job_id)
    start, end = max(0.0, float(start)), float(end)
    if end - start < MIN_MANUAL_SEC:
        raise TimelineError(f"Pick at least {MIN_MANUAL_SEC:g} seconds")
    if end - start > MAX_MANUAL_SEC:
        raise TimelineError(f"A clip can be at most {MAX_MANUAL_SEC / 60:g} minutes; pick a shorter part")
    if end > src["duration"] + 1.0:
        raise TimelineError("That part is not recorded yet")
    req = {"id": uuid.uuid4().hex[:10], "start": round(start, 2), "end": round(end, 2),
           "template": template or None, "subtitle_style": subtitle_style or None, "title": (title or "")[:60],
           "status": "waiting", "stage": "Waiting to start", "clip_id": None, "error": None,
           "created_at": time.time()}
    MANUAL.setdefault(job_id, []).append(req)
    task = asyncio.get_running_loop().create_task(_make_clip(job_id, req))
    _TASKS[req["id"]] = task
    task.add_done_callback(lambda _t: _TASKS.pop(req["id"], None))
    return req


async def wait_for_manual_clips(job_id: str) -> None:
    """The live session waits for clips still being cut from its segments before merging them."""
    pending = [_TASKS[r["id"]] for r in MANUAL.get(job_id, []) if r["id"] in _TASKS]
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


async def _make_clip(job_id: str, req: Dict[str, Any]) -> None:
    import main as app_main
    from core.config import CAPTION_LANGUAGE, OUTPUT_DIR
    from core.job_manager import job_manager
    from pipeline.audio_extractor import extract_audio
    loop = asyncio.get_running_loop()
    work = OUTPUT_DIR / f"manual_{req['id']}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        req.update(status="working", stage="Cutting your part of the stream...")
        src = _source(job_id)
        live = src["kind"] == "live"
        # A little extra before and after, so the trim handles can still make it longer.
        a = max(0.0, req["start"] - EDIT_PAD_SEC)
        b = req["end"] + EDIT_PAD_SEC
        cut = work / "src.mp4"
        if live:
            rec = src["rec"]
            # wait (a while) until the end padding is recorded
            for _ in range(30):
                if rec.recorded_until() - src["rec0"] >= b or rec.ended.is_set():
                    break
                await asyncio.sleep(1.0)
            b = min(b, rec.recorded_until() - src["rec0"])
            await loop.run_in_executor(None, lambda: rec.cut(src["rec0"] + a, src["rec0"] + b, cut))
        else:
            b = min(b, src["duration"])
            await loop.run_in_executor(None, lambda: app_main._cut_segment(str(src["path"]), a, b - a, cut))
        pad = req["start"] - a
        dur = min(req["end"], b) - req["start"]
        req["stage"] = "Writing the captions..."
        wav = work / "src.wav"
        await loop.run_in_executor(None, lambda: extract_audio(str(cut), str(wav)))
        from pipeline.whisper_client import LocalTranscriber
        tr = await loop.run_in_executor(None, lambda: LocalTranscriber(model_size="small").transcribe(
            str(wav), caption_language=CAPTION_LANGUAGE))
        words = [{**w, "start": round(float(w["start"]) - pad, 2), "end": round(float(w["end"]) - pad, 2)}
                 for w in tr.get("words", []) if pad - 0.05 <= float(w.get("start", 0)) <= pad + dur]
        job = job_manager.get_job(job_id)
        status = "live_recording" if live else (getattr(job, "status", None) or "completed")
        c_num = 900 + len(MANUAL.get(job_id, []))
        stream_at = _hms(req["start"])
        req["stage"] = "Making the clip..."
        template = req["template"] or "auto"
        style = req["subtitle_style"] or "auto"
        rk: Dict[str, Any] = {"hook_teaser": False}
        if template == "reel":
            rk["reel_format"] = True
            template = "auto"
        clip = await app_main.render_highlight_clip(
            job_id=job_id, job_dir=work, c_num=c_num, clip_label=f"(your pick at {stream_at})",
            video_to_render=str(cut), render_start=pad, clip_dur=dur, source_h=0,
            words_for_clip=words, audio_path=str(wav),
            hl={"title": req["title"] or f"Your pick at {stream_at}", "score": 9.0,
                "transcript": " ".join(w.get("word", "") for w in words)[:200], "source": "manual"},
            template=template if template != "auto" else "auto",
            subtitle_style=style if style != "auto" else "hormozi",
            template_pool=["auto"] if template == "auto" else None,
            style_pool=["auto"] if style == "auto" else None,
            text_color=None, highlight_color=None, enable_face_tracking=True, remove_silence=False,
            enable_progress_bar=False, hook_title=None, cta_text=None, pip_corner="bottom_right",
            facecam_ratio=0.4, progress=50.0, render_progress=50.0, render_kwargs=rk, status=status,
        )
        clip["stream_time"] = stream_at
        clip["stream_window"] = [req["start"], req["end"]]
        clip["manual"] = True
        from core.clip_library import update_meta
        await loop.run_in_executor(None, lambda: update_meta(clip["id"], {
            "stream_time": stream_at, "stream_window": clip["stream_window"], "manual": True}))
        from pipeline.live_session import CLIP_SINKS
        sink = CLIP_SINKS.get(job_id)
        if sink:
            sink(clip)
        req.update(status="done", stage="Ready", clip_id=clip["id"])
        logger.info(f"[Timeline] Clip of {req['start']:.0f}-{req['end']:.0f} s of {job_id[:8]} ready")
    except Exception as e:
        from pipeline.downloader import extract_clean_error
        msg = extract_clean_error(e) if not isinstance(e, TimelineError) else str(e)
        logger.exception(f"[Timeline] Clip of {req['start']:.0f}-{req['end']:.0f} s failed")
        req.update(status="failed", stage="Could not make the clip", error=msg[:300])
    finally:
        shutil.rmtree(work, ignore_errors=True)
