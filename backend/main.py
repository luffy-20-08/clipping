r"""
Hookline Main FastAPI Application.

Orchestrates the entire video clipping pipeline with:
- 16kHz Audio Extraction
- Local faster-whisper transcription with word timestamps
- Hybrid Highlight Detection (Audio RMS peaks + conversational hooks + local Ollama)
- Chat-Reaction Clipping Engine (Twitch/YouTube VOD chat analysis with T - 25s to T + 5s time shift)
- Dynamic SubStation Alpha (.ass) Subtitle Generator (Hormozi karaoke with {\k} tags & yellow highlight)
- FFmpeg 9:16 Video Rendering (Auto-Crop, Blurred BG, Split Screen)
- Local SaaS Token Tracking System (simulated quota, token consumption, and free refill)
"""

import asyncio
import re
import logging
import os
import sys
import uuid
import traceback
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, Any, Optional, List, Union, Callable, Tuple

# Ensure backend and root paths are in sys.path
CURRENT_DIR = Path(__file__).resolve().parent
ROOT_DIR = CURRENT_DIR.parent
for p in (str(CURRENT_DIR), str(ROOT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi import FastAPI, HTTPException, Request, BackgroundTasks, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from starlette.staticfiles import StaticFiles
import aiofiles

from core.config import (
    BASE_DIR,
    STORAGE_DIR,
    UPLOADS_DIR,
    OUTPUT_DIR,
    AUDIO_DIR,
    CORS_ORIGINS,
    ensure_samples_dirs,
    redact_secrets,
)
from core.hardware import get_system_info
from core.job_manager import job_manager
from core.token_tracker import token_tracker
from api.routes import router as api_router
from api.schemas import ProcessRequest, TokenStatusResponse, UploadResponse

# Pipeline components
from pipeline.audio_extractor import extract_audio, get_media_duration
from pipeline.whisper_client import LocalTranscriber
from pipeline.highlight_detector import find_highlights
from pipeline.chat_analyzer import parse_chat_messages, detect_chat_reaction_spikes
from pipeline.subtitle_generator import generate_ass_subtitles
from pipeline.video_processor import render_short, get_video_dimensions
from pipeline.template_registry import resolve_effective_template
from pipeline.downloader import (
    download_audio_only,
    download_video_section,
    extract_clean_error,
    check_ytdlp_version,
    probe_live_status,
)
from pipeline.live_session import run_live_session

class SecretRedactingFilter(logging.Filter):
    """Scrubs tokens, query secrets, and Bearer/OAuth headers from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            msg = str(record.msg)
        record.msg = redact_secrets(msg)
        record.args = ()
        # Tracebacks are only formatted later, by the handler. Format them here, so a token in an
        # exception's text or URL is scrubbed too (formatters reuse exc_text when it is set).
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact_secrets(record.exc_text)
        return True


def _install_secret_redacting_filter() -> None:
    flt = SecretRedactingFilter()
    for lname in ("", "autoshorts", "httpx", "uvicorn", "uvicorn.access", "uvicorn.error"):
        lg = logging.getLogger(lname)
        if not any(isinstance(f, SecretRedactingFilter) for f in lg.filters):
            lg.addFilter(flt)
        for handler in lg.handlers:
            if not any(isinstance(f, SecretRedactingFilter) for f in handler.filters):
                handler.addFilter(flt)


# Logging configuration
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
_install_secret_redacting_filter()
logger = logging.getLogger("autoshorts.main")

# ==============================================================================
# In-Memory Job Store & Real-Time Event Queues
# ==============================================================================
job_store: Dict[str, Dict[str, Any]] = {}
job_event_listeners: Dict[str, List[asyncio.Queue]] = {}


_CANCELLED: set = set()   # jobs the user cancelled: later updates (from worker threads still finishing) are ignored


def mark_cancelled(job_id: str) -> None:
    update_job_state(job_id, status="cancelled", progress=100.0,
                     stage="Cancelled. Clips finished before that are in your library.", error=None)
    _CANCELLED.add(job_id)


def update_job_state(job_id: str, **kwargs) -> Dict[str, Any]:
    """Updates job_store dictionary and broadcasts update to SSE listeners."""
    if job_id in _CANCELLED:
        return job_store.get(job_id, {})
    if job_id not in job_store:
        init_tokens = token_tracker.get_status().get("tokens_remaining", 50000)
        job_store[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "progress": 0.0,
            "stage": "Initialized",
            "clips": [],
            "tokens_used": 0,
            "tokens_remaining": init_tokens,
            "error": None,
            "error_message": None,
        }

    if "error" in kwargs and "error_message" not in kwargs:
        kwargs["error_message"] = kwargs["error"]
    elif "error_message" in kwargs and "error" not in kwargs:
        kwargs["error"] = kwargs["error_message"]

    job_store[job_id].update(kwargs)
    state = job_store[job_id]

    # Synchronize with job_manager
    try:
        job_manager.sync_update_job(
            job_id=job_id,
            status=state.get("status", "queued"),
            progress=state.get("progress", 0.0),
            stage=state.get("stage", ""),
            clips=state.get("clips", []),
            tokens_used=state.get("tokens_used", 0),
            tokens_remaining=state.get("tokens_remaining", 50000),
            error=state.get("error"),
            error_message=state.get("error_message"),
            live=state.get("live"),
        )
    except Exception as e:
        logger.debug(f"JobManager sync: {e}")

    # Broadcast to SSE listener queues
    listeners = job_event_listeners.get(job_id, [])
    for q in list(listeners):
        try:
            q.put_nowait(dict(state))
        except Exception:
            pass

    return state


class ClipRenderError(RuntimeError):
    """FFmpeg render of one clip failed; message is already cleaned for the UI."""


def _cut_segment(video_path: str, start: float, duration: float, out_path: Path) -> None:
    """Frame-accurate cut of [start, start+duration) into its own file (GPU encode when available)."""
    from pipeline.video_processor import get_best_video_encoder
    import subprocess
    codec, enc_args = get_best_video_encoder()

    def run(video_args: List[str]) -> subprocess.CompletedProcess:
        cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(video_path),
               *video_args, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(out_path)]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=300)

    res = run(["-c:v", codec, *enc_args])
    if res.returncode != 0 and codec != "libx264":
        res = run(["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"])
    if res.returncode != 0:
        raise RuntimeError(f"Segment cut failed: {res.stderr[-300:]}")


def _media_start_offset(path: str) -> float:
    """First timestamp of a media file (0 when unknown). FFmpeg renders from it as 0."""
    import subprocess
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=start_time", "-of", "csv=p=0", str(path)],
                             capture_output=True, text=True, timeout=20).stdout.strip()
        return max(0.0, float(out or 0.0))
    except Exception:
        return 0.0


HOOK_SHIFT_SEC = 10.0  # how far a batch highlight may move to open on its best hook line


def _start_on_hook(hl: Dict[str, Any], all_words: List[Dict[str, Any]], video_dur: float,
                   dmin: float, dmax: float, taken: Optional[List[Tuple[float, float]]] = None) -> None:
    """
    Re-fits a highlight so it opens on its strongest hook line (moving by up to HOOK_SHIFT_SEC)
    and ends where a line finishes, with a length inside [dmin, dmax].
    """
    from pipeline.hook_finder import best_window
    start, dur = float(hl["start"]), float(hl["duration"])
    lo = max(0.0, start - HOOK_SHIFT_SEC)
    hi = start + max(dur, dmax) + HOOK_SHIFT_SEC
    if video_dur:
        hi = min(video_dur, hi)
    words = [{**w, "start": float(w["start"]) - lo, "end": float(w["end"]) - lo}
             for w in all_words if lo <= float(w.get("start", 0)) < hi]
    off, length, why = best_window(words, hi - lo, dmin, dmax, default_start=start - lo,
                                   default_len=min(dmax, max(dmin, dur)),
                                   start_limits=(0.0, start - lo + HOOK_SHIFT_SEC))
    new_start = round(lo + off, 2)
    # Two highlights must not turn into the same clip: keep the original window on overlap.
    for a, b in taken or []:
        if min(b, new_start + length) - max(a, new_start) > 0.4 * length:
            return
    if abs(new_start - start) > 0.3 or abs(length - dur) > 0.3:
        logger.info(f"Highlight {hl.get('clip_index')}: {start:.1f}s/{dur:.0f}s -> {new_start:.1f}s/{length:.0f}s {why}")
        hl["start"], hl["end"], hl["duration"] = new_start, round(new_start + length, 2), round(length, 2)
        hl.pop("words", None)  # re-sliced for the new window
    if why:
        hl["hook_reason"] = why


REEL_PRE_SEC_USER = 4.0   # reel format: build-up before a user's moment


async def _user_moment_clips(job_id: str, job_dir: Path, loop, text: Optional[str], shots_in: Optional[List[Dict[str, Any]]],
                             words: List[Dict[str, Any]], video_dur: float, dmin: float, dmax: float, *,
                             video_path: Optional[str], url: Optional[str], vod_start: Optional[float],
                             vod_end: Optional[float], ai_provider: Optional[str], api_key: Optional[str],
                             cookies_from_browser: Optional[str], cookies_file: Optional[str],
                             pre_sec: float) -> List[Dict[str, Any]]:
    """The user's clip-worthy moments as highlights (pipeline/user_moments.py); [] when none."""
    from core.config import UPLOADS_DIR
    from pipeline.user_moments import download_match_video, moments_to_highlights, resolve_moments
    shots_dir = (UPLOADS_DIR / "moment_shots").resolve()
    shots: List[Dict[str, Any]] = []
    for s in shots_in or []:
        sid = str(s.get("screenshot_id") or s.get("file_id") or "").strip()
        path = next((p for p in shots_dir.glob(f"{sid}.*") if p.is_file()), None) if sid and "/" not in sid and "\\" not in sid else None
        if path is None and s.get("path"):
            cand = Path(str(s["path"])).resolve()
            path = cand if cand.parent == shots_dir and cand.is_file() else None
        shots.append({"path": str(path or ""), "time": s.get("time"), "note": s.get("note")})
    if not (text or "").strip() and not shots:
        return []
    offset = float(vod_start or 0.0)
    update_job_state(job_id, stage="Finding your clip-worthy moments...")

    def match_video() -> Optional[str]:
        if video_path:
            return video_path
        if url:
            update_job_state(job_id, stage="Downloading a small copy of the video to find your screenshots...")
            return download_match_video(url, job_dir / "match", (vod_start, vod_end) if (vod_start or vod_end) else None,
                                        cookies_from_browser, cookies_file, job_id)
        return None

    try:
        moments, notes = await loop.run_in_executor(None, lambda: resolve_moments(
            text=text, shots=shots, words=words, video_dur=video_dur, offset=offset,
            match_video=match_video, match_video_offset=offset if url else 0.0,
            ai_provider=ai_provider, api_key=api_key,
            progress=lambda m: update_job_state(job_id, stage=m)))
    except Exception as e:
        logger.warning(f"[Moments] Could not use the given moments: {e}")
        update_job_state(job_id, stage="Your moments couldn't be read; finding highlights automatically")
        return []
    for n in notes:
        logger.info(f"[Moments] {n}")
    clips = moments_to_highlights(moments, words, video_dur, dmin, dmax, pre_sec=pre_sec)
    msg = f"Your moments: {len(clips)} clip(s)"
    if notes:
        msg += " - " + "; ".join(notes[:3])
    update_job_state(job_id, stage=msg, moment_notes=notes)
    logger.info(f"[Moments] {msg}")
    return clips


GENERIC_TITLES = {"viral highlight", "highlight", "short", ""}


def auto_hook_title(words: List[Dict[str, Any]], hl: Dict[str, Any], censor: bool = False) -> str:
    """
    "AI auto-title" for an empty Hook Title: the clip's opening line (up to 7 words) when someone
    talks, else a reaction-style hook for chat spikes, else the highlight's own title.
    """
    toks: List[str] = []
    for w in words:
        t = str(w.get("word", "")).strip()
        if not t:
            continue
        if censor:
            from pipeline.profanity import is_profane, mask
            t = mask(t) if is_profane(t) else t
        toks.append(t)
        if len(toks) >= 7 or t.endswith((".", "!", "?")):
            break
    if len(toks) >= 3:
        return " ".join(toks).rstrip(".,!?") + "..."
    if hl.get("source") == "chat_reaction":
        return "CHAT WENT CRAZY..."
    title = str(hl.get("title") or "")
    return "WAIT FOR IT..." if title.lower() in GENERIC_TITLES else title


async def render_highlight_clip(
    *,
    job_id: str,
    job_dir: Path,
    c_num: int,
    clip_label: str,
    video_to_render: str,
    render_start: float,
    clip_dur: float,
    source_h: int,
    words_for_clip: List[Dict[str, Any]],
    audio_path: str,
    hl: Dict[str, Any],
    template: str,
    subtitle_style: str,
    text_color: Optional[str],
    highlight_color: Optional[str],
    enable_face_tracking: bool,
    remove_silence: bool,
    enable_progress_bar: bool,
    hook_title: Optional[str],
    cta_text: Optional[str],
    pip_corner: str,
    facecam_ratio: float,
    progress: float,
    render_progress: float,
    per_clip_tokens: int = 0,
    render_kwargs: Optional[Dict[str, Any]] = None,
    status: str = "rendering",
    max_duration: Optional[float] = None,
    template_pool: Optional[List[str]] = None,
    style_pool: Optional[List[str]] = None,
    hook_anchor: Optional[float] = None,
    min_duration: Optional[float] = None,
    moment_at: Optional[float] = None,
    replace_clip: Optional[Dict[str, Any]] = None,
    edit_pad_cut: Optional[Callable[[Path], float]] = None,
    studio: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    edit_pad_cut(dest): writes this clip's edit source with extra seconds around it (live: from the
    recording) and returns the seconds before the clip. studio: layers from the Studio editor
    (texts, pictures, sounds) drawn on top of the render, see pipeline/studio.py.

    replace_clip: the library sidecar of a clip being EDITED; the new render replaces that
    clip in place (same id, same file) instead of adding a new one.

    hook_anchor: seconds into the clip of a moment that must stay in it (live: the chat
    reaction). With max_duration, the clip start is chosen to open on the best hook line.

    Turns one highlight of a source video into a finished 9:16 short: template resolution,
    low-quality fallback, optional silence trimming, .ass subtitles, FFmpeg/NVENC render, and
    clip registration for streaming/download. Shared by the batch pipeline and live clipping.
    Raises ClipRenderError if the render fails.
    """
    loop = asyncio.get_running_loop()
    render_kwargs = render_kwargs or {}
    clip_id = replace_clip["id"] if replace_clip else f"{job_id}_clip_{c_num}"
    # Inputs needed to render this clip again later with other choices (Edit in the library).
    edit_inputs = {
        "render_start": float(render_start), "clip_dur": float(clip_dur), "words": list(words_for_clip),
        "hl": {k: v for k, v in hl.items() if k != "words"}, "max_duration": max_duration,
        "min_duration": min_duration, "hook_anchor": hook_anchor, "moment_at": moment_at,
        "settings": {
            "template": template, "subtitle_style": subtitle_style, "template_pool": template_pool,
            "style_pool": style_pool, "text_color": text_color, "highlight_color": highlight_color,
            "enable_face_tracking": enable_face_tracking, "remove_silence": remove_silence,
            "enable_progress_bar": enable_progress_bar, "hook_title": hook_title, "cta_text": cta_text,
            "pip_corner": pip_corner, "facecam_ratio": facecam_ratio,
            "render_kwargs": {k: v for k, v in render_kwargs.items() if isinstance(v, (str, int, float, bool, type(None)))},
        },
    }

    edit_src_video, edit_src_start, edit_src_dur = str(video_to_render), float(render_start), float(clip_dur)
    if source_h <= 0 and video_to_render:
        _, source_h, _ = get_video_dimensions(video_to_render)

    # Reel format (pipeline/reel_format.py): fixed look, so no per-clip layout / caption choice.
    reel = bool(render_kwargs.get("reel_format"))
    if reel:
        template_pool = style_pool = None
        template, subtitle_style = "split_screen", "hormozi"   # word by word, current word yellow
        cta_text = None
        hook_title = None

    # Several ticked templates / styles (or "auto"): pick the best fit for THIS clip.
    pick_reason = ""
    clip_feats = None
    if template_pool or style_pool:
        from pipeline.style_picker import (AUTO_STYLES, AUTO_TEMPLATES, analyze_clip, choose,
                                           expand_pool, needs_analysis)
        from pipeline.template_registry import TEMPLATE_REGISTRY
        from pipeline.subtitle_generator import STYLE_CONFIGS
        tpool = expand_pool(template_pool, template, AUTO_TEMPLATES, list(TEMPLATE_REGISTRY))
        spool = expand_pool(style_pool, subtitle_style, AUTO_STYLES, list(STYLE_CONFIGS))
        feats = None
        if needs_analysis(tpool, spool):
            update_job_state(job_id, stage=f"Choosing the best layout and caption style for clip {clip_label}...")
            try:
                # Time limit: on a broken cut (e.g. written while the disk was full) the frame
                # reader once hung for hours, and a live session stops clipping while it waits.
                feats = await asyncio.wait_for(loop.run_in_executor(
                    None, lambda: analyze_clip(video_to_render, render_start, clip_dur, words_for_clip, hl,
                                               render_kwargs.get("facecam_position"))), timeout=180)
            except asyncio.TimeoutError:
                logger.warning(f"Clip {c_num}: layout analysis took over 3 minutes; using the default look")
                feats = None
        template, subtitle_style, pick_reason = choose(job_id, tpool, spool, feats)
        clip_feats = feats

    # Resolve effective template: respects explicit template choice; resolves 'auto' dynamically
    effective_template = resolve_effective_template(
        template=template,
        video_path=video_to_render,
        start_time=render_start,
        duration=clip_dur,
        enable_face_tracking=enable_face_tracking,
    )
    # Facecam layouts need a real webcam face in this clip; say so instead of silently changing look.
    if effective_template in ("gameplay_facecam", "split_screen", "pip"):
        from pipeline.facecam import locate_facecam
        fc = await loop.run_in_executor(None, lambda: locate_facecam(
            str(video_to_render), round(float(render_start), 2), round(float(clip_dur), 2),
            render_kwargs.get("facecam_position") or "auto"))
        if fc is None:
            note = ("no facecam found in this clip, so it used Blurred Background. If your facecam is "
                    "always in one corner, set Facecam Location to that corner")
            if reel:   # the reel format has no blurred backgrounds: full-height crop of the action
                note = note.replace("Blurred Background", "a full-screen crop")
                effective_template = "auto_crop"
            elif effective_template != "pip":
                effective_template = "blurred_bg"
            else:
                note = note.replace("so it used Blurred Background", "so PiP shows gameplay only")
            pick_reason = f"{pick_reason}; {note}" if pick_reason else note
            logger.info(f"Clip {c_num}: {note}")

    quality_warning_msg = None
    if 0 < source_h < 720:
        quality_warning_msg = f"Source is low quality ({source_h}p), output will be blurry"
        logger.warning(quality_warning_msg)
        if effective_template in ("auto_crop", "progress_bar") and not reel:
            logger.info(
                f"Source height is {source_h}p (< 720p). "
                f"Automatically switching template from '{effective_template}' to 'blurred_bg'."
            )
            effective_template = "blurred_bg"

    # Silence & Filler Word Trimming (dead air > 0.8s and isolated 'um', 'uh', 'ah').
    # The trimmer works on a file that IS the clip (starting at 0) with its own audio, so the
    # highlight is first cut out of the source; trimming the source itself would analyse and
    # cut its first clip_dur seconds instead of the highlight.
    cut_points: List[float] = []
    if hook_anchor is not None and words_for_clip:
        # Tag the word at the reaction so it can be found again after silence trimming.
        near = min(words_for_clip, key=lambda w: abs(float(w.get("start", 0)) - hook_anchor))
        words_for_clip = [{**w, "_anchor": True} if w is near else w for w in words_for_clip]
    if moment_at is not None and words_for_clip:
        # The first word at or after the moment chat reacted to: the clip may not start later.
        later = [w for w in words_for_clip if float(w.get("start", 0)) >= moment_at - 0.3]
        if later:
            first = later[0]
            words_for_clip = [{**w, "_moment": True} if w is first else w for w in words_for_clip]
    pre_trim_dur = clip_dur
    silence_trimmed = False
    if remove_silence:
        try:
            from pipeline.silence_remover import apply_silence_trimming
            from pipeline.audio_extractor import extract_audio
            seg_vid = job_dir / f"clip_{c_num}_segment.mp4"
            seg_wav = job_dir / f"clip_{c_num}_segment.wav"
            await loop.run_in_executor(
                None, lambda: _cut_segment(video_to_render, render_start, clip_dur, seg_vid))
            await loop.run_in_executor(None, lambda: extract_audio(str(seg_vid), str(seg_wav)))
            trimmed_raw = str(job_dir / f"clip_{c_num}_cleaned.mp4")
            cleaned_vid, remapped_words, new_dur = await loop.run_in_executor(
                None,
                lambda: apply_silence_trimming(
                    video_path=str(seg_vid),
                    wav_path=str(seg_wav),
                    output_trimmed_video=trimmed_raw,
                    whisper_words=words_for_clip,
                    total_duration=clip_dur,
                    cut_points_out=cut_points,
                )
            )
            video_to_render = cleaned_vid
            words_for_clip = remapped_words
            clip_dur = new_dur
            render_start = 0.0  # the segment / trimmed file starts at the highlight
            silence_trimmed = True
        except Exception as e_trim:
            logger.warning(f"Silence trimming was skipped for clip {c_num}: {e_trim}")
            update_job_state(
                job_id,
                stage=f"Clip {c_num}: silence trimming was skipped for this clip. Continuing...",
            )

    # Length cap (live clips are cut with extra lead-in): start the clip on its strongest hook
    # line, keeping the chat reaction inside it; with no hook, keep the LAST max_duration seconds
    # so the clip ends on the moment chat reacted to. Captions shift to the new start.
    ranged = bool(min_duration and max_duration and min_duration < max_duration - 1.0)
    if max_duration and (clip_dur > max_duration + 0.05 or ranged):
        from pipeline.hook_finder import best_window, shift_words
        anchor = hook_anchor
        if anchor is not None and clip_dur != pre_trim_dur:
            tagged = [w for w in words_for_clip if w.get("_anchor")]
            anchor = float(tagged[0]["start"]) if tagged else anchor * clip_dur / max(pre_trim_dur, 0.1)
        limits = None
        if moment_at is not None:
            tagged_m = [w for w in words_for_clip if w.get("_moment")]
            m_at = float(tagged_m[0]["start"]) if tagged_m else moment_at * clip_dur / max(pre_trim_dur, 0.1)
            limits = (0.0, max(0.0, m_at - 1.0))     # never open after the moment itself
        shift, new_len, hook_note = best_window(words_for_clip, clip_dur, min_duration or max_duration, max_duration,
                                                must_include=anchor, prefer_late=True, start_limits=limits)
        if hook_note:
            pick_reason = f"{pick_reason}; {hook_note}" if pick_reason else hook_note
            logger.info(f"Clip {c_num}: {hook_note}")
        render_start += shift
        clip_dur = new_len
        if not silence_trimmed:   # where the finished clip sits in its kept source (trim handles)
            edit_inputs["final_window"] = [round(shift, 3), round(new_len, 3)]
        words_for_clip = shift_words(words_for_clip, shift, new_len)
        cut_points = [round(t - shift, 3) for t in cut_points if 0.2 < t - shift < new_len - 0.2]
    elif hl.get("hook_reason"):
        pick_reason = f"{pick_reason}; {hl['hook_reason']}" if pick_reason else hl["hook_reason"]

    # Options that need the final word timings / fonts
    # Reels Editing Agent (automatic polish for fresh clips when enabled)
    agent_notes: List[str] = []
    auto_studio: Optional[Dict[str, Any]] = None
    if render_kwargs.get("reel_agent", True) and not replace_clip and not studio:
        try:
            from pipeline.post_writer import _job_ai
            from pipeline.reels_agent import plan_auto_reel_edit
            job_ai = _job_ai.get(job_id) or {}
            update_job_state(job_id, stage=f"Reels Agent polishing pacing, SFX & hook for clip {clip_label}...")
            agent_plan = await loop.run_in_executor(None, lambda: plan_auto_reel_edit(
                video_path=str(video_to_render),
                start_time=float(render_start),
                duration=float(clip_dur),
                words=words_for_clip,
                hl=hl,
                reel_format=reel,
                has_hook_title=bool(hook_title),
                ai_provider=render_kwargs.get("ai_provider") or job_ai.get("provider"),
                api_key=render_kwargs.get("api_key") or job_ai.get("key"),
            ))
            agent_notes = list(agent_plan.get("notes") or [])
            if agent_plan.get("sounds") or agent_plan.get("texts"):
                auto_studio = {
                    "texts": list(agent_plan.get("texts") or []),
                    "sounds": list(agent_plan.get("sounds") or []),
                }
                if not render_kwargs.get("sfx_cuts") and auto_studio["sounds"]:
                    # Keep Studio sound events editable and render them on this pass
                    studio = {**(studio or {}), "sounds": auto_studio["sounds"], "texts": auto_studio["texts"]}
                elif auto_studio["texts"]:
                    studio = {**(studio or {}), "texts": auto_studio["texts"]}
                edit_inputs["studio"] = auto_studio
            if agent_notes:
                note_str = "Reels Agent: " + "; ".join(agent_notes)
                pick_reason = f"{pick_reason}; {note_str}" if pick_reason else note_str
                logger.info(f"Clip {c_num}: {note_str}")
        except Exception as e_agent:
            logger.warning(f"Clip {c_num}: Reels Agent polish skipped ({e_agent})")

    profanity_censor = bool(render_kwargs.get("profanity_censor"))
    font_family = None
    if render_kwargs.get("custom_font_path"):
        from pipeline.fonts import resolve_font
        resolved_font = resolve_font(render_kwargs["custom_font_path"])
        font_family = resolved_font[1] if resolved_font else None
    audio_opts: Dict[str, Any] = {"cut_points": cut_points}
    if profanity_censor:
        from pipeline.profanity import profane_intervals
        audio_opts["profanity_intervals"] = profane_intervals(words_for_clip)
    # Music that suits this clip (hype / gaming / suspense / chill / funny / epic / EDM) and sound
    # effects on its moments (jump cuts, hype words, funny reactions, the loudest beat).
    if render_kwargs.get("bg_music") or render_kwargs.get("sfx_cuts"):
        try:
            from pipeline.sound_library import plan_clip_audio
            from pipeline.template_registry import audio_peaks
            src_for_peaks, at, span = str(video_to_render), float(render_start), float(clip_dur)
            peaks = await loop.run_in_executor(None, lambda: audio_peaks(src_for_peaks, at, span, max_peaks=6))
            loudest = await loop.run_in_executor(None, lambda: audio_peaks(src_for_peaks, at, span, max_peaks=1))
            scene = None
            if clip_feats is not None:
                scene = getattr(clip_feats, "scene", None)
            elif effective_template in ("gameplay_facecam", "squad", "split_screen", "pip"):
                scene = "gameplay"
            sound = await loop.run_in_executor(None, lambda: plan_clip_audio(
                job_id=job_id, clip_key=clip_id, duration=clip_dur, words=words_for_clip, hl=hl, scene=scene,
                peaks=peaks, loudest=loudest[0] if loudest else None, cut_points=cut_points,
                music=bool(render_kwargs.get("bg_music")), sfx_on=bool(render_kwargs.get("sfx_cuts")),
                mood_choice=render_kwargs.get("music_mood") or "auto",
                sfx_level=render_kwargs.get("sfx_level") or "normal",
                explicit_music=render_kwargs.get("bg_music_path")))
            if sound.music:
                audio_opts["music_file"] = str(sound.music)
            if sound.sfx:
                audio_opts["sfx_events"] = [(t, str(f), v) for t, f, v, _ in sound.sfx]
            if sound.reason:
                pick_reason = f"{pick_reason}; {sound.reason}" if pick_reason else sound.reason
                logger.info(f"Clip {c_num}: {sound.reason}")
        except Exception as e_snd:
            logger.warning(f"Sound picking failed for clip {c_num} ({e_snd}); using the default music / effects.")
    if studio and studio.get("sounds") is not None:
        # Studio: the user's own sound effects at their times replace the automatic ones.
        from pipeline.studio import resolve_sounds
        events = resolve_sounds(studio.get("sounds") or [], clip_dur)
        audio_opts["sfx_cuts"] = bool(events)
        audio_opts["sfx_events"] = events
    if studio and studio.get("music_volume") is not None:
        audio_opts["music_volume"] = max(0.0, min(1.0, float(studio["music_volume"])))
    from core.config import AUTO_HOOK_TITLE
    effective_hook = hook_title or (auto_hook_title(words_for_clip, hl, censor=profanity_censor) if AUTO_HOOK_TITLE else None)

    # Video Call stacks people in panels: put captions on the seam between them, not on a face.
    caption_margin_v = None
    if effective_template == "multi_cam":
        from pipeline.facecam import locate_call_tiles
        from pipeline.template_registry import CALL_ROWS
        n_panels = min(6, len(locate_call_tiles(str(video_to_render), round(float(render_start), 2), round(float(clip_dur), 2))))
        if n_panels >= 2:
            rows = len(CALL_ROWS[n_panels])
            seams = [1920 * i / rows for i in range(1, rows)]
            seam = min(seams, key=lambda y: abs(y - 1344))   # the seam closest to the normal caption line
            caption_margin_v = int(1920 - seam - 40)

    # Top-anchored caption styles (Streamer Phrases) sit just under the facecam, like gaming reels:
    # margin_v then counts from the top, so pass the y of the seam between facecam and gameplay.
    from pipeline.subtitle_generator import resolve_style_config
    if resolve_style_config(subtitle_style).get("anchor_top"):
        cam_ratio = min(0.6, max(0.2, float(facecam_ratio or 0.40)))
        seam_y = {"gameplay_facecam": 1920 * cam_ratio, "reaction_stack": 1920 * cam_ratio,
                  "split_screen": 960, "squad": 1920 * 0.40}.get(effective_template)
        if caption_margin_v is not None:                       # multi_cam: just under its seam
            caption_margin_v = int(1920 - caption_margin_v - 40 + 24)
        elif seam_y is not None:
            caption_margin_v = int(seam_y + 24)

    if reel:
        from pipeline.reel_format import SUBTITLE_MARGIN_V
        caption_margin_v = SUBTITLE_MARGIN_V

    # Several people on camera: colour each speaker's captions (and their cam border) so viewers
    # can tell who says what; slightly smaller captions so they do not cover the small panels.
    speaker_colors: Optional[List[str]] = None
    caption_scale = 1.0
    if effective_template in ("multi_cam", "squad"):
        caption_scale = 0.82
        try:
            from pipeline.facecam import locate_cams
            from pipeline.scene_detector import detect_scene
            from pipeline.speakers import SPEAKER_COLORS, attribute_speakers
            from pipeline.template_registry import _reading_order
            s0, d0 = round(float(render_start), 2), round(float(clip_dur), 2)
            sc = detect_scene(str(video_to_render), s0, d0)
            is_call = effective_template == "multi_cam" or bool(sc and sc.kind == "video_call")
            cams = list(locate_cams(str(video_to_render), s0, d0, call=is_call))
            if len(cams) >= 2:
                cams = _reading_order(cams[:6])
                who = await loop.run_in_executor(None, lambda: attribute_speakers(
                    str(video_to_render), float(render_start), float(clip_dur), cams, words_for_clip))
                if any(w is not None for w in who):
                    words_for_clip = [{**w, "speaker": s} for w, s in zip(words_for_clip, who)]
                    speaker_colors = SPEAKER_COLORS[:len(cams)]
        except Exception as e_spk:
            logger.warning(f"Speaker colours skipped for clip {c_num}: {e_spk}")

    # Subtitle Generation with selected subtitle style
    style_label = subtitle_style.replace("_", " ").title()
    update_job_state(
        job_id,
        status=status,
        progress=progress,
        stage=f"Burning {style_label} captions for clip {clip_label}...",
    )
    ass_path = str(job_dir / f"clip_{c_num}.ass")

    await loop.run_in_executor(
        None,
        lambda: generate_ass_subtitles(
            whisper_data=words_for_clip,
            output_ass_path=ass_path,
            style=subtitle_style,
            text_color=text_color,
            highlight_color=highlight_color,
            profanity_censor=profanity_censor,
            font_family=font_family,
            margin_v=caption_margin_v,
            font_scale=caption_scale,
            speaker_colors=speaker_colors,
        )
    )

    # VideoEngine Render with Active Speaker Face Tracking and NVENC
    render_stage_msg = f"Rendering vertical 9:16 short {clip_label} ({effective_template})..."
    if quality_warning_msg:
        render_stage_msg = f"{quality_warning_msg}. " + render_stage_msg

    update_job_state(
        job_id,
        status=status,
        progress=render_progress,
        stage=render_stage_msg,
    )
    out_mp4 = str(job_dir / f"clip_{c_num}.mp4")

    try:
        await render_short(
            video_path=video_to_render,
            start_time=render_start,
            duration=clip_dur,
            template=effective_template,
            subtitle_ass_path=ass_path,
            output_path=out_mp4,
            enable_face_tracking=enable_face_tracking,
            enable_progress_bar=enable_progress_bar,
            hook_title=effective_hook,
            cta_text=cta_text,
            pip_corner=pip_corner,
            facecam_ratio=facecam_ratio,
            **{**render_kwargs, **audio_opts, "speaker_colors": speaker_colors},
        )
    except Exception as e_render:
        clean_err = extract_clean_error(e_render)
        logger.error(f"Render failed for clip {c_num}: {clean_err}")
        raise ClipRenderError(clean_err) from e_render

    # Small webcams: AI-upscale the facecam panel (pipeline/upscale.py). Before the segment files
    # below are deleted (the render may have read the silence-trimmed segment) and before the teaser
    # and reel finish, which work on the whole picture. Skipped with a watermark (it sits on the panel).
    if (render_kwargs.get("ai_upscale", True) and effective_template in ("split_screen", "gameplay_facecam")
            and not render_kwargs.get("watermark_path")):
        try:
            from pipeline import upscale
            from pipeline.template_registry import _even, facecam_crop
            panel_h = 960 if effective_template == "split_screen" else _even(1920 * min(0.6, max(0.2, float(facecam_ratio or 0.4))))
            crop = await loop.run_in_executor(None, lambda: facecam_crop(
                video_to_render, render_start, clip_dur, 1080 / panel_h, render_kwargs.get("facecam_position"),
                zoom_face=reel and effective_template == "split_screen"))
            if upscale.available() and upscale.needs_upscale(crop, panel_h):
                update_job_state(job_id, stage=f"Sharpening the small webcam with AI for clip {clip_label}...")
                ok = await loop.run_in_executor(None, lambda: upscale.upscale_panel(
                    Path(out_mp4), str(video_to_render), float(render_start), float(clip_dur), crop, 1080, panel_h,
                    job_dir / f"clip_{c_num}_esr"))
                if ok:
                    note = "small webcam sharpened with AI"
                    pick_reason = f"{pick_reason}; {note}" if pick_reason else note
                    logger.info(f"Clip {c_num}: {note}")
        except Exception as e_up:
            logger.warning(f"Clip {c_num}: AI webcam upscale skipped ({e_up})")

    for tmp in (f"clip_{c_num}_segment.mp4", f"clip_{c_num}_segment.wav"):
        (job_dir / tmp).unlink(missing_ok=True)

    # Studio layers: the user's texts and pictures at their times and places, on top of the render.
    if studio and (studio.get("texts") or studio.get("pictures")):
        from pipeline.studio import apply_overlays
        update_job_state(job_id, stage=f"Adding your texts and pictures to clip {clip_label}...")
        ok = await loop.run_in_executor(None, lambda: apply_overlays(
            Path(out_mp4), studio.get("texts") or [], studio.get("pictures") or [], clip_dur, job_dir))
        if not ok:
            raise ClipRenderError("Could not add the Studio texts / pictures (see the backend log)")

    # Hook in the first second: a 1.2 s teaser of the clip's biggest moment goes in front
    # (pipeline/teaser.py). Skipped when the peak is already at the start or nothing stands out.
    if render_kwargs.get("hook_teaser", True):
        try:
            from pipeline.teaser import add_teaser
            teaser = await loop.run_in_executor(None, lambda: add_teaser(Path(out_mp4)))
            if teaser:
                clip_dur += teaser["teaser_sec"]
                note = f"opens with a {teaser['teaser_sec']:g} s teaser of its peak ({teaser['from']:g} s in)"
                pick_reason = f"{pick_reason}; {note}" if pick_reason else note
                logger.info(f"Clip {c_num}: {note}")
        except Exception as e_teaser:
            logger.warning(f"Clip {c_num}: teaser skipped ({e_teaser})")

    reel_post: Dict[str, Any] = {}
    if reel:
        try:
            from core.clip_library import job_label
            from pipeline.reel_format import finish, hook_png, write_post
            from pipeline.teaser import find_peak
            update_job_state(job_id, stage=f"Adding the hook caption, punch-in and boom to clip {clip_label}...")
            keep = render_kwargs.get("keep_post") or {}
            if keep.get("hook") or keep.get("alt_hooks"):    # an edit: keep this clip's options
                reel_post = {"hook": keep.get("hook") or "", "alt_hooks": list(keep.get("alt_hooks") or []),
                             "title": keep.get("title") or "", "hashtags": list(keep.get("hashtags") or []),
                             "moment": "kept"}
            else:
                reel_post = await loop.run_in_executor(
                    None, lambda: write_post(job_id, words_for_clip, hl, job_label(job_id)))
            custom = render_kwargs.get("hook_caption_text")
            if custom is not None and custom != reel_post["hook"]:
                # the user's own words (or a picked alternative; the old hook joins the alternatives)
                alts = [a for a in reel_post["alt_hooks"] if a != custom]
                if reel_post["hook"]:
                    alts = [reel_post["hook"]] + alts
                reel_post.update(hook=custom, alt_hooks=alts[:3], moment="your own words")
            png = job_dir / f"clip_{c_num}_hook.png"
            if reel_post["hook"]:
                await loop.run_in_executor(None, lambda: hook_png(reel_post["hook"], png))
            peak = await loop.run_in_executor(None, lambda: find_peak(Path(out_mp4)))
            ok = await loop.run_in_executor(None, lambda: finish(Path(out_mp4), png, peak))
            png.unlink(missing_ok=True)
            note = (f"reel: hook \"{reel_post['hook']}\" ({reel_post['moment']}), "
                    + (f"punch-in and boom at {peak:.1f} s" if peak is not None else "no clear peak for a punch-in")
                    + ("" if ok else "; finishing pass failed, clip kept without it"))
            pick_reason = f"{pick_reason}; {note}" if pick_reason else note
            logger.info(f"Clip {c_num}: {note}")
        except Exception as e_reel:
            logger.warning(f"Clip {c_num}: reel finishing skipped ({e_reel})")

    clip_meta = {
        "id": clip_id,
        "title": hl.get("title", f"Short #{c_num}"),
        "duration": round(clip_dur, 1),
        "highlight_score": float(hl.get("score", 9.2)),
        "transcript": hl.get("transcript", ""),
        "video_url": f"/api/clips/{clip_id}/stream",
        "download_url": f"/api/clips/{clip_id}/download",
        "template": effective_template,
        "subtitle_style": subtitle_style,
        "tokens_used": per_clip_tokens,
        "source": hl.get("source", "ai_highlight"),
        "low_quality_warning": quality_warning_msg,
        "style_reason": pick_reason or None,
    }
    if reel_post:
        clip_meta.update({"hook_caption": reel_post["hook"], "alt_hooks": reel_post["alt_hooks"],
                          "post_title": reel_post["title"], "hashtags": reel_post["hashtags"]})
    if agent_notes:
        clip_meta["agent_notes"] = agent_notes

    # Clipping for a campaign: the clip gets the campaign's rules, checklist and hashtags.
    if not replace_clip:
        try:
            from pipeline.campaigns import stamp_clip
            clip_meta["has_watermark"] = bool(render_kwargs.get("watermark_path"))
            clip_meta = stamp_clip(job_id, clip_meta)
        except Exception as e_camp:
            logger.warning(f"Clip {c_num}: campaign rules not added ({e_camp})")

    # Save to the permanent Clips library right away, so the clip survives the job being
    # stopped, the app closing or the backend restarting. Only the user deletes library clips.
    final_path = Path(out_mp4)
    if replace_clip:
        from core.clip_library import replace_clip_render
        final_path = await loop.run_in_executor(
            None, lambda: replace_clip_render(replace_clip, Path(out_mp4), clip_meta, edit_inputs["settings"]))
        clip_meta = {**replace_clip, **clip_meta, "file_path": str(final_path)}
        try:
            from core.config import get_ig_draft_mode_default
            if get_ig_draft_mode_default() and Path(final_path).exists():
                from pipeline.reels_publisher import create_draft
                await loop.run_in_executor(
                    None, lambda: create_draft(clip_id=clip_meta.get("id"), reel_path=str(final_path)))
        except Exception as e_draft:
            logger.debug(f"Draft creation on re-render skipped: {e_draft}")
        try:
            from api.schemas import ClipInfo
            clip_obj = ClipInfo(**{k: v for k, v in clip_meta.items() if k in ClipInfo.model_fields})
            job_manager.register_clip(clip_obj, final_path)
        except Exception as e_reg:
            logger.debug(f"Clip registration: {e_reg}")
        return clip_meta
    try:
        from core.clip_library import save_clip
        final_path = await loop.run_in_executor(None, lambda: save_clip(job_id, clip_meta, Path(out_mp4), c_num))
        clip_meta["file_path"] = str(final_path)
    except Exception as e_lib:
        logger.error(f"Could not save clip {c_num} to the Clips library (kept at {out_mp4}): {e_lib}")

    # Keep the unedited cut of this moment so the clip can be edited later (other template,
    # captions, music...). Never blocks the clip.
    if final_path != Path(out_mp4):
        try:
            from core.clip_library import save_edit_source
            await loop.run_in_executor(None, lambda: save_edit_source(
                clip_id, final_path, edit_inputs, src_video=edit_src_video, src_start=edit_src_start,
                src_dur=edit_src_dur, cutter=_cut_segment, pad_cut=edit_pad_cut))
        except Exception as e_src:
            logger.warning(f"Clip {c_num} will not be editable (could not keep its source): {e_src}")

    # Ready-to-post title, description, hashtags and thumbnail: off unless POST_ASSETS=1
    from core.config import POST_ASSETS
    if POST_ASSETS and final_path != Path(out_mp4):
        try:
            from core.clip_library import job_label
            from pipeline.post_writer import create_post_assets
            update_job_state(job_id, stage=f"Writing title, description and thumbnail for clip {clip_label}...")
            post = await loop.run_in_executor(None, lambda: create_post_assets(
                job_id, final_path, words_for_clip, hl, source_label=job_label(job_id),
                censor=profanity_censor, font_spec=render_kwargs.get("custom_font_path")))
            clip_meta.update(post)
        except Exception as e_post:
            logger.warning(f"Post title/thumbnail for clip {c_num} failed: {e_post}")

    # Phase 2: Create an Instagram Reel draft awaiting approval after exporting a clip
    from core.config import get_ig_draft_mode_default
    if get_ig_draft_mode_default() and Path(final_path).exists():
        try:
            from pipeline.reels_publisher import create_draft
            await loop.run_in_executor(
                None, lambda: create_draft(clip_id=clip_meta.get("id"), reel_path=str(final_path)))
        except Exception as e_draft:
            logger.debug(f"Draft creation skipped for clip {c_num}: {e_draft}")

    try:
        from api.schemas import ClipInfo
        clip_obj = ClipInfo(**{k: v for k, v in clip_meta.items() if k in ClipInfo.model_fields})
        job_manager.register_clip(clip_obj, final_path)
    except Exception as e_reg:
        logger.debug(f"Clip registration: {e_reg}")

    return clip_meta


# ==============================================================================
# Pipeline Execution Flow with Chat Reaction Engine & Token Deduction
# ==============================================================================
async def run_clipping_pipeline(
    job_id: str,
    video_path: Optional[str] = None,
    video_url: Optional[str] = None,
    clip_count: int = 3,
    target_duration: float = 60.0,
    min_clip_duration: Optional[float] = None,
    max_clip_duration: Optional[float] = None,
    template: str = "blurred_bg",
    subtitle_style: str = "hormozi",
    use_ollama: bool = True,
    chat_log_path: Optional[str] = None,
    enable_face_tracking: bool = True,
    remove_silence: bool = True,
    ai_provider: Optional[str] = None,
    api_key: Optional[str] = None,
    text_color: Optional[str] = None,
    highlight_color: Optional[str] = None,
    enable_progress_bar: bool = False,
    hook_title: Optional[str] = None,
    cta_text: Optional[str] = None,
    pip_corner: str = "bottom_right",
    facecam_ratio: float = 0.40,
    max_quality: Optional[str] = "1080p",
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    live_probe: Optional[Dict[str, Any]] = None,
    template_pool: Optional[List[str]] = None,
    style_pool: Optional[List[str]] = None,
    vod_start: Optional[float] = None,
    vod_end: Optional[float] = None,
    use_chat_replay: bool = True,
    moments_text: Optional[str] = None,
    moment_screenshots: Optional[List[Dict[str, Any]]] = None,
    only_my_moments: bool = False,
    **kwargs,
) -> Dict[str, Any]:
    r"""
    Executes the Two-Stage Viral Pipeline:
    Stage 1: Audio-Only Ingestion & Virality Scoring
       - If URL (YouTube/Twitch/Kick): downloads ONLY audio track via yt-dlp (format='bestaudio/best')
       - Runs faster-whisper strictly on CUDA (RTX 2050) for word-level timestamps
       - Detects viral highlights combining RMS acoustic energy peaks with Gemini/AI semantic analysis
    Stage 2: Targeted Video Ingestion & Hardware NVENC Rendering
       - If URL: downloads strictly the 30-to-60s video sections via yt-dlp download_ranges
       - Generates Hormozi karaoke .ass subtitles
       - Asynchronously renders 9:16 vertical shorts with OpenCV face tracking and NVENC (h264_nvenc -preset p5)
    """
    logger.info(f"Starting run_clipping_pipeline for job_id={job_id} (url={video_url}, file={video_path}, max_quality={max_quality})")
    job_dir = OUTPUT_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    from core.clip_library import set_job_label
    from pipeline.post_writer import set_job_ai
    set_job_ai(job_id, ai_provider, api_key)
    set_job_label(job_id, Path(video_path).stem if video_path else (video_url or "").strip().rstrip("/").split("/")[-1])
    # Clip length range: each clip gets its own length inside [dmin, dmax] (hook_finder).
    dmax = float(max_clip_duration or target_duration or 60.0)
    dmin = min(dmax, float(min_clip_duration or dmax))
    loop = asyncio.get_running_loop()

    is_url_mode = bool(video_url and video_url.strip())
    clean_url = video_url.strip() if is_url_mode else ""

    try:
        # -------------------------------------------------------------
        # Step 0: Live streams. A currently-live URL never finishes downloading
        # (yt-dlp would record it in real time until the broadcast ends), so it goes to
        # the live session instead: record the whole stream, clip each chat spike as it
        # happens, finish when the stream ends or the user presses Stop.
        # -------------------------------------------------------------
        if is_url_mode:
            if live_probe is None:
                update_job_state(job_id, status="downloading", progress=2.0, stage="Checking whether the URL is a live stream...")
                live_probe = await loop.run_in_executor(
                    None,
                    lambda: probe_live_status(clean_url, cookies_from_browser, cookies_file),
                )
            if live_probe["is_live"]:
                return await run_live_session(
                    job_id=job_id,
                    url=clean_url,
                    job_dir=job_dir,
                    clip_duration=dmax,
                    update_state=lambda **kw: update_job_state(job_id, **kw),
                    render_clip=render_highlight_clip,
                    render_settings=dict(
                        template=template,
                        subtitle_style=subtitle_style,
                        template_pool=template_pool,
                        style_pool=style_pool,
                        text_color=text_color,
                        highlight_color=highlight_color,
                        enable_face_tracking=enable_face_tracking,
                        remove_silence=remove_silence,
                        enable_progress_bar=enable_progress_bar,
                        hook_title=hook_title,
                        cta_text=cta_text,
                        pip_corner=pip_corner,
                        facecam_ratio=facecam_ratio,
                        render_kwargs=kwargs,
                        min_duration=dmin,
                    ),
                    max_quality=max_quality,
                    cookies_from_browser=cookies_from_browser,
                    cookies_file=cookies_file,
                )

        # -------------------------------------------------------------
        # Step 1: Stage 1 Audio Ingestion (0% -> 15%)
        # -------------------------------------------------------------
        if is_url_mode:
            update_job_state(
                job_id,
                status="downloading",
                progress=8.0,
                stage="[Stage 1] Ingesting lightweight audio track from stream...",
            )
            try:
                dl_res = await loop.run_in_executor(
                    None,
                    lambda: download_audio_only(
                        clean_url,
                        output_dir=job_dir,
                        cookies_from_browser=cookies_from_browser,
                        cookies_file=cookies_file,
                        job_id=job_id,
                        section=(vod_start, vod_end) if (vod_start or vod_end) else None,
                    )
                )
            except Exception as e_dl:
                clean_err = extract_clean_error(e_dl)
                logger.error(f"[Stage 1] Audio download failed: {clean_err}")
                cur_rem = token_tracker.get_status().get("tokens_remaining", 50000)
                return update_job_state(
                    job_id,
                    status="failed",
                    progress=100.0,
                    stage="Download Failed",
                    tokens_remaining=cur_rem,
                    error=clean_err,
                    error_message=clean_err,
                )
            audio_path = dl_res["audio_path"]
            set_job_label(job_id, dl_res.get("title") or "")
            video_dur = float(dl_res.get("duration", 0.0))
            if video_dur <= 0 or vod_start or vod_end:
                video_dur = get_media_duration(audio_path)   # only the chosen part was downloaded
            logger.info(f"[Stage 1] Audio downloaded: {dl_res.get('title')} ({video_dur:.1f}s)")
        else:
            if not video_path or not Path(video_path).exists():
                err_msg = f"Local video file not found: {video_path}"
                logger.error(err_msg)
                cur_rem = token_tracker.get_status().get("tokens_remaining", 50000)
                return update_job_state(
                    job_id,
                    status="failed",
                    progress=100.0,
                    stage="File Not Found",
                    tokens_remaining=cur_rem,
                    error=err_msg,
                    error_message=err_msg,
                )
            update_job_state(
                job_id,
                status="extracting_audio",
                progress=10.0,
                stage="Extracting 16kHz audio track from local video...",
            )
            audio_path = str(job_dir / "audio.wav")
            await loop.run_in_executor(
                None,
                lambda: extract_audio(video_path, audio_path)
            )
            video_dur = get_media_duration(video_path)
            logger.info(f"Local audio extracted: {video_path} (duration: {video_dur:.1f}s)")

        # -------------------------------------------------------------
        # Step 2: Run Transcriber with Heartbeat Watchdog & Live Progress (15% -> 45%)
        # -------------------------------------------------------------
        update_job_state(
            job_id,
            status="transcribing",
            progress=15.0,
            stage="Initializing faster-whisper AI transcription...",
        )
        transcriber = LocalTranscriber(model_size="small", compute_type="float16", device="cuda")

        heartbeat_event = asyncio.Event()
        last_heartbeat_time = time.time()

        def on_transcribe_progress(data: Any, *args):
            nonlocal last_heartbeat_time
            last_heartbeat_time = time.time()
            loop.call_soon_threadsafe(heartbeat_event.set)

            if isinstance(data, dict):
                pct = float(data.get("pct", 0.0))
                current_sec = float(data.get("current_sec", 0.0))
                total_sec = float(data.get("total_sec", video_dur))
            elif isinstance(data, (int, float)):
                pct = float(data)
                current_sec = (pct / 100.0) * video_dur
                total_sec = video_dur
            else:
                pct = 0.0
                current_sec = 0.0
                total_sec = video_dur

            # Scale progress across the transcription window (15% -> 45%)
            overall_progress = min(45.0, 15.0 + (pct / 100.0) * 30.0)
            sec_curr_str = f"{int(current_sec)}s" if current_sec > 0 else "0s"
            sec_tot_str = f"{int(total_sec)}s" if total_sec > 0 else f"{int(video_dur)}s"
            stage_text = f"Transcribing audio: {pct:.0f}% ({sec_curr_str} / {sec_tot_str})..."

            update_job_state(
                job_id,
                status="transcribing",
                progress=round(overall_progress, 1),
                stage=stage_text,
            )

        async def monitor_heartbeat():
            while True:
                try:
                    await asyncio.wait_for(heartbeat_event.wait(), timeout=120.0)
                    heartbeat_event.clear()
                except asyncio.TimeoutError:
                    stalled_sec = time.time() - last_heartbeat_time
                    if stalled_sec >= 120.0:
                        raise TimeoutError(
                            f"Transcription watchdog: No progress for {int(stalled_sec)}s (120s limit exceeded)."
                        )

        transcribe_task = loop.run_in_executor(
            None,
            lambda: transcriber.transcribe(
                audio_path,
                model_size="small",
                progress_callback=on_transcribe_progress,
                caption_language=kwargs.get("caption_language"),
            )
        )
        monitor_task = asyncio.create_task(monitor_heartbeat())

        try:
            done, pending = await asyncio.wait(
                [transcribe_task, monitor_task],
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

            if transcribe_task in done:
                transcript = transcribe_task.result()
            else:
                monitor_task.result()
        finally:
            monitor_task.cancel()

        all_words = transcript.get("words", [])
        if not all_words and "segments" in transcript:
            for s in transcript["segments"]:
                all_words.extend(s.get("words", []))
        total_word_count = len(all_words)
        logger.info(f"Whisper transcription completed: {total_word_count} words.")

        # -------------------------------------------------------------
        # Step 3: Highlight Detection & Chat Reaction Analysis (45% -> 60%)
        # -------------------------------------------------------------
        update_job_state(
            job_id,
            status="detecting_highlights",
            progress=50.0,
            stage="Analyzing audio RMS peaks, hooks, and chat reaction spikes...",
        )

        chat_clips: List[Dict[str, Any]] = []
        # Past YouTube live stream: its chat replay finds the moments, with the live-clipping rules.
        if (is_url_mode and use_chat_replay and not chat_log_path
                and re.search(r"(youtube\.com|youtu\.be)", clean_url or "")):
            update_job_state(job_id, stage="Reading the stream's chat replay to find where chat went wild...")
            try:
                from core.config import LIVE_POST_SPIKE_SEC, LIVE_PRE_SPIKE_SEC
                from pipeline.vod_chat import fetch_youtube_chat_replay, find_vod_spikes
                replay = await loop.run_in_executor(None, lambda: fetch_youtube_chat_replay(
                    clean_url, job_dir / "vod_chat", cookies_from_browser, cookies_file))
                if replay:
                    a = float(vod_start or 0.0)
                    b = a + video_dur
                    spikes = await loop.run_in_executor(None, lambda: find_vod_spikes(
                        replay, a, b, LIVE_PRE_SPIKE_SEC, LIVE_POST_SPIKE_SEC, dmin, dmax))
                    from core.config import MOMENT_LOOKBACK_VOD_SEC, REEL_PRE_SEC
                    from pipeline.vod_chat import start_at_moments
                    spikes = await loop.run_in_executor(None, lambda: start_at_moments(
                        spikes, audio_path, (REEL_PRE_SEC if kwargs.get("reel_format") else LIVE_PRE_SPIKE_SEC),
                        MOMENT_LOOKBACK_VOD_SEC, dmin, dmax))
                    chat_clips = sorted(sorted(spikes, key=lambda h: -h["score"])[:clip_count], key=lambda h: h["start"])
                    update_job_state(job_id, stage=f"Chat replay: {len(replay)} messages, {len(spikes)} spike(s) found")
                else:
                    logger.info("[VOD chat] This video has no chat replay; using audio and talk instead")
            except Exception as e_chat:
                logger.warning(f"[VOD chat] Chat replay unavailable ({extract_clean_error(e_chat)}); using audio and talk")
        if not chat_clips and chat_log_path and Path(chat_log_path).exists():
            logger.info(f"Analyzing chat log for reaction spikes: {chat_log_path}")
            chat_messages = await loop.run_in_executor(
                None,
                lambda: parse_chat_messages(chat_log_path)
            )
            if chat_messages:
                chat_clips = await loop.run_in_executor(
                    None,
                    lambda: detect_chat_reaction_spikes(
                        messages=chat_messages,
                        total_video_duration=video_dur,
                        clip_count=clip_count,
                    )
                )
                logger.info(f"Detected {len(chat_clips)} chat reaction spike moments.")

        # Clip-worthy moments the user gave (times, ranges, descriptions, screenshots).
        user_clips = await _user_moment_clips(
            job_id, job_dir, loop, moments_text, moment_screenshots, all_words, video_dur, dmin, dmax,
            video_path=None if is_url_mode else video_path, url=clean_url if is_url_mode else None,
            vod_start=vod_start, vod_end=vod_end, ai_provider=ai_provider, api_key=api_key,
            cookies_from_browser=cookies_from_browser, cookies_file=cookies_file,
            pre_sec=(REEL_PRE_SEC_USER if kwargs.get("reel_format") else 6.0))
        target_count = max(clip_count, len(user_clips))

        # Also get audio & transcript highlight candidates (with AI provider routing)
        audio_highlights = [] if (user_clips and only_my_moments) else await loop.run_in_executor(
            None,
            lambda: find_highlights(
                audio_path=audio_path,
                transcript=transcript,
                clip_count=clip_count,
                target_duration=(dmin + dmax) / 2.0,
                use_ollama=use_ollama,
                ai_provider=ai_provider,
                api_key=api_key,
            )
        )

        # Merge chat reaction clips with audio highlights
        # If chat clips exist, prioritize them for streamer VODs!
        final_highlights: List[Dict[str, Any]] = []
        if chat_clips:
            final_highlights.extend(chat_clips)
            # Fill remaining clip slots with audio peaks
            for a_hl in audio_highlights:
                if len(final_highlights) >= clip_count:
                    break
                # Deduplicate by start time
                if not any(abs(a_hl["start"] - c["start"]) < 12.0 for c in final_highlights):
                    final_highlights.append(a_hl)
        else:
            final_highlights = audio_highlights
        if user_clips:
            # The user's moments come first; automatic picks only fill the remaining slots.
            others = [] if only_my_moments else [
                h for h in final_highlights
                if not any(min(float(h["end"]), u["end"]) - max(float(h["start"]), u["start"]) > 0 for u in user_clips)]
            final_highlights = list(user_clips) + others

        # -------------------------------------------------------------
        # Phase 23: Strict Boundary Clamping for Highlights
        # -------------------------------------------------------------
        clamped_final_highlights: List[Dict[str, Any]] = []
        for hl in final_highlights:
            hl_start = max(0.0, float(hl.get("start", 0.0)))
            hl_end = float(hl.get("end", hl_start + 60.0))

            mine = hl.get("source") == "user_moment"
            # Discard whole-stream fallback (e.g. 0.0 to end of 3293s stream)
            if not mine and hl_start <= 2.0 and (
                (video_dur > 90.0 and hl_end >= video_dur - 10.0)
                or (hl_end - hl_start) >= 300.0
            ):
                logger.warning(f"Discarding full-video highlight: [{hl_start:.1f}s -> {hl_end:.1f}s] of {video_dur:.1f}s")
                continue

            # The Clamp: a highlight longer than the allowed maximum (at least 90 s) is cut to dmax
            # (60 s by default).
            cap = 180.0 if mine else max(90.0, dmax)
            if (hl_end - hl_start) > cap:
                logger.warning(
                    f"Highlight duration exceeded {cap:.0f}s ({hl_end - hl_start:.1f}s). "
                    f"Overriding end_time to start + {dmax:.0f}s: [{hl_start:.1f}s -> {hl_start + dmax:.1f}s]"
                )
                hl_end = hl_start + dmax

            if video_dur and hl_end > video_dur:
                hl_end = video_dur
                if (hl_end - hl_start) > cap:
                    hl_start = max(0.0, hl_end - dmax)

            if hl_end <= hl_start:
                continue

            hl["start"] = round(hl_start, 2)
            hl["end"] = round(hl_end, 2)
            hl["duration"] = round(hl_end - hl_start, 2)
            clamped_final_highlights.append(hl)

        final_highlights = clamped_final_highlights

        if not final_highlights:
            # Fallback must be strictly bounded <= 60s, never processing a 1-hour clip
            fallback_dur = min(video_dur, 60.0)
            fallback_start = 0.0 if video_dur <= 60.0 else min(video_dur - fallback_dur, 10.0)
            final_highlights = [{
                "clip_index": 1,
                "start": fallback_start,
                "end": fallback_start + fallback_dur,
                "duration": fallback_dur,
                "score": 9.0,
                "title": "Viral Highlight",
                "transcript": transcript.get("full_text", "")[:120],
                "words": all_words,
                "source": "ai_highlight",
            }]

        final_highlights = final_highlights[:target_count]
        taken: List[Tuple[float, float]] = []
        for i, hl in enumerate(final_highlights):
            hl["clip_index"] = i + 1
            if hl.get("source") == "user_moment":
                pass   # already placed around the user's moment (or their exact range)
            elif hl.get("source") != "chat_reaction" or not hl.get("chat_reason"):
                # chat spikes keep their window (5 s before chat surges until it calms)
                _start_on_hook(hl, all_words, video_dur, dmin, dmax, taken)
            taken.append((float(hl["start"]), float(hl["end"])))

        # -------------------------------------------------------------
        # Step 4: Token Billing Initialization
        # -------------------------------------------------------------
        current_token_status = token_tracker.get_status()
        tokens_used = 0
        tokens_remaining = current_token_status.get("tokens_remaining", 50000)
        per_clip_tokens = 0

        update_job_state(
            job_id,
            tokens_used=tokens_used,
            tokens_remaining=tokens_remaining,
        )

        # -------------------------------------------------------------
        # Step 5: Generate .ASS Subtitles & Render MP4s (65% -> 98%)
        # -------------------------------------------------------------
        rendered_clips = []
        total_clips = len(final_highlights)

        for idx, hl in enumerate(final_highlights):
            c_num = hl.get("clip_index", idx + 1)
            clip_id = f"{job_id}_clip_{c_num}"
            clip_pct = 65.0 + (idx / total_clips) * 30.0

            # Filter or rebase words for this specific clip window
            clip_start = hl["start"]
            clip_end = hl["end"]
            clip_dur = hl["duration"]

            # If words not pre-rebased, slice and rebase from all_words
            if "words" in hl and hl["words"]:
                words_for_clip = hl["words"]
            else:
                words_for_clip = []
                for w in all_words:
                    if clip_start <= w.get("start", 0) <= clip_end:
                        words_for_clip.append({
                            "word": w.get("word", ""),
                            "start": max(0.0, round(w.get("start", 0) - clip_start, 2)),
                            "end": max(0.0, round(w.get("end", 0) - clip_start, 2)),
                        })

            # Stage 2: Targeted Video Ingestion (URL mode) or Local Fast-Seek
            source_h = 0
            if is_url_mode:
                update_job_state(
                    job_id,
                    status="downloading",
                    progress=clip_pct,
                    stage=f"[Stage 2] Downloading viral video segment {c_num} of {total_clips} ({clip_start:.0f}s - {clip_end:.0f}s)...",
                )
                # EDIT_PAD_SEC extra on each side, so the trim handles can lengthen the clip later.
                from core.config import EDIT_PAD_SEC
                sec_pad = max(0.0, min(EDIT_PAD_SEC, float(vod_start or 0.0) + clip_start))
                try:
                    section_data = await loop.run_in_executor(
                        None,
                        lambda: download_video_section(
                            url=clean_url,
                            start_time=float(vod_start or 0.0) + clip_start - sec_pad,   # section-relative -> video time
                            end_time=float(vod_start or 0.0) + clip_end + EDIT_PAD_SEC,
                            output_dir=job_dir,
                            max_quality=max_quality,
                            cookies_from_browser=cookies_from_browser,
                            cookies_file=cookies_file,
                            job_id=job_id,
                        )
                    )
                except Exception as e_sec:
                    clean_err = extract_clean_error(e_sec)
                    logger.error(f"[Stage 2] Video segment download failed for clip {c_num}: {clean_err}")
                    cur_rem = token_tracker.get_status().get("tokens_remaining", 50000)
                    return update_job_state(
                        job_id,
                        status="failed",
                        progress=100.0,
                        stage="Video Download Failed",
                        tokens_remaining=cur_rem,
                        error=clean_err,
                        error_message=clean_err,
                    )
                video_to_render = section_data["file_path"]
                render_start = sec_pad  # the section starts sec_pad before the clip
                # Some sources (Twitch) give a section whose first frame is stamped e.g. 0.5 s: its
                # content starts that much after clip_start, while FFmpeg renders it from 0.
                lead = _media_start_offset(video_to_render)
                if lead > 0.05:
                    words_for_clip = [{**w, "start": round(max(0.0, w["start"] - lead), 2),
                                       "end": round(max(0.0, w["end"] - lead), 2)}
                                      for w in words_for_clip if w.get("end", 0) - lead > 0.05]
                    logger.info(f"[Stage 2] Clip {c_num}: section starts {lead:.2f}s late; captions moved to match")
                else:
                    lead = 0.0
                sec_dur = float(section_data.get("duration") or 0.0)
                if sec_dur > 0:
                    clip_dur = max(1.0, min(clip_dur, sec_dur - sec_pad))
                source_h = int(section_data.get("height") or 0)
            else:
                video_to_render = video_path
                render_start = clip_start

            try:
                clip_meta = await render_highlight_clip(
                    job_id=job_id,
                    job_dir=job_dir,
                    c_num=c_num,
                    clip_label=f"{c_num} of {total_clips}",
                    video_to_render=video_to_render,
                    render_start=render_start,
                    clip_dur=clip_dur,
                    source_h=source_h,
                    words_for_clip=words_for_clip,
                    audio_path=audio_path,
                    hl=hl,
                    template=template,
                    subtitle_style=subtitle_style,
                    template_pool=template_pool,
                    style_pool=style_pool,
                    text_color=text_color,
                    highlight_color=highlight_color,
                    enable_face_tracking=enable_face_tracking,
                    remove_silence=remove_silence,
                    enable_progress_bar=enable_progress_bar,
                    hook_title=hook_title,
                    cta_text=cta_text,
                    pip_corner=pip_corner,
                    facecam_ratio=facecam_ratio,
                    progress=clip_pct,
                    render_progress=clip_pct + (15.0 / total_clips),
                    per_clip_tokens=per_clip_tokens,
                    render_kwargs=kwargs,
                )
            except ClipRenderError as e_render:
                clean_err = str(e_render)
                cur_rem = token_tracker.get_status().get("tokens_remaining", 50000)
                return update_job_state(
                    job_id,
                    status="failed",
                    progress=100.0,
                    stage="FFmpeg Render Failed",
                    tokens_remaining=cur_rem,
                    error=clean_err,
                    error_message=clean_err,
                )
            rendered_clips.append(clip_meta)

        # -------------------------------------------------------------
        # Step 6: Token Billing Deduction
        # Skip the deduction only if words == 0 or exported clips == 0.
        # Otherwise deduct the normal duration + render cost.
        # -------------------------------------------------------------
        if total_word_count == 0 or len(rendered_clips) == 0:
            logger.info(
                f"Token Billing: Deduction skipped (words={total_word_count}, exported_clips={len(rendered_clips)}). "
                f"Tokens remaining: {tokens_remaining}"
            )
            tokens_used = 0
        else:
            cost_data = token_tracker.calculate_cost(
                video_duration_sec=video_dur,
                words_count=total_word_count,
                clip_count=len(rendered_clips),
            )
            tokens_to_deduct = cost_data["total_tokens"]
            tokens_used, tokens_remaining = token_tracker.deduct(tokens_to_deduct)
            per_clip_tokens = cost_data["per_clip_tokens"]
            logger.info(
                f"Token Billing: Deducted {tokens_used} tokens (duration={video_dur:.1f}s, words={total_word_count}, clips={len(rendered_clips)}). "
                f"Tokens remaining: {tokens_remaining}"
            )
            for c in rendered_clips:
                c["tokens_used"] = per_clip_tokens

        # -------------------------------------------------------------
        # Final Completion
        # -------------------------------------------------------------
        final_state = update_job_state(
            job_id,
            status="completed",
            progress=100.0,
            stage="All vertical shorts rendered successfully!",
            clips=rendered_clips,
            tokens_used=tokens_used,
            tokens_remaining=tokens_remaining,
        )
        logger.info(f"Job {job_id} completed: {len(rendered_clips)} shorts, {tokens_used} tokens used.")
        return final_state

    except Exception as e:
        clean_err = extract_clean_error(e)
        logger.error(f"Pipeline execution failed: {clean_err}\n{traceback.format_exc()}")
        cur_rem = token_tracker.get_status().get("tokens_remaining", 50000)
        return update_job_state(
            job_id,
            status="failed",
            progress=100.0,
            stage="Failed",
            tokens_remaining=cur_rem,
            error=clean_err,
            error_message=clean_err,
        )


VIDEO_SLOTS = max(1, int(os.getenv("VIDEO_SLOTS", "2")))   # normal (not live) videos clipped at the same time
_VIDEO_SEM: Optional[asyncio.Semaphore] = None


def _video_slots() -> asyncio.Semaphore:
    global _VIDEO_SEM
    if _VIDEO_SEM is None:
        _VIDEO_SEM = asyncio.Semaphore(VIDEO_SLOTS)
    return _VIDEO_SEM


async def execute_background_task(job_id: str, timeout: Optional[float] = None) -> Dict[str, Any]:
    """
    Background Task Execution Wrapper with Dynamic Anti-Hang Timeout & Subprocess Deadlock Prevention.
    Dynamic timeout: max(600, video_duration_seconds * 0.5) when on GPU, and video_duration_seconds * 2 when on CPU.
    Monitors transcription via heartbeat watchdog (resetting every segment, failing only if stalled for 120s).
    """
    job = job_manager.get_job(job_id)
    if not job:
        logger.error(f"Cannot execute non-existent job {job_id}")
        return update_job_state(
            job_id,
            status="failed",
            progress=100.0,
            stage="Failed",
            error=f"Job {job_id} not found in manager",
            error_message=f"Job {job_id} not found in manager",
        )

    slot_held = False
    try:
        req = job.request
        dur = float(req.duration if isinstance(req.duration, (int, float)) else 60.0)
        from pipeline.vod_chat import parse_timestamp
        try:
            vod_seconds = (parse_timestamp(getattr(req, "vod_start", None)), parse_timestamp(getattr(req, "vod_end", None)))
        except ValueError as e_ts:
            return update_job_state(job.job_id, status="failed", progress=100.0, stage="Bad timestamp",
                                    error=str(e_ts), error_message=str(e_ts))
        if vod_seconds[0] and vod_seconds[1] and vod_seconds[1] <= vod_seconds[0] + 10:
            msg = "The end time must be at least 10 seconds after the start time."
            return update_job_state(job.job_id, status="failed", progress=100.0, stage="Bad timestamp",
                                    error=msg, error_message=msg)
        video_path = job.file_path or ""
        url_target = (getattr(req, "url", None) or getattr(req, "video_url", None) or "").strip()

        # Check GPU availability
        is_gpu = False
        try:
            import ctranslate2
            is_gpu = ctranslate2.get_cuda_device_count() > 0
        except Exception:
            is_gpu = False

        # Measure video duration if local file exists
        video_dur = 0.0
        if video_path and Path(video_path).exists():
            try:
                video_dur = get_media_duration(video_path)
            except Exception:
                video_dur = 0.0

        # Calculate dynamic watchdog timeout:
        # max(600, video_duration_seconds * 0.5) when on GPU, and video_duration_seconds * 2 when on CPU
        if video_dur > 0:
            if is_gpu:
                dynamic_timeout = max(600.0, video_dur * 0.5)
            else:
                dynamic_timeout = max(600.0, video_dur * 2.0)
        else:
            # Stream URL mode or duration not yet probed
            dynamic_timeout = 1800.0 if is_gpu else 3600.0
            if vod_seconds[1]:   # a chosen part of a long video / past stream: scale with its length
                span = vod_seconds[1] - (vod_seconds[0] or 0.0)
                dynamic_timeout = max(dynamic_timeout, span * (0.6 if is_gpu else 2.0))
            elif vod_seconds[0] is not None:
                dynamic_timeout = max(dynamic_timeout, 4 * 3600.0)   # "to the end" of an unknown-length VOD
        # Each clip needs its own cut + render (about a minute on GPU): many clips need more time.
        dynamic_timeout += max(0, int(req.clip_count or 3)) * (120.0 if is_gpu else 300.0)
        # Clip-worthy moments: each screenshot is searched in the video (up to a few minutes),
        # and every moment can add a clip beyond clip_count.
        n_shots = len(getattr(req, "moment_screenshots", None) or [])
        n_lines = len([l for l in (getattr(req, "moments_text", None) or "").splitlines() if l.strip()])
        dynamic_timeout += n_shots * 240.0 + (n_shots + n_lines) * (120.0 if is_gpu else 300.0)

        effective_timeout: Optional[float] = dynamic_timeout if (timeout is None or timeout == 600.0) else max(timeout, dynamic_timeout)

        # A live stream runs as long as the broadcast (hours), so it gets no anti-hang timeout;
        # the live session enforces its own limits (LIVE_MAX_HOURS, Stop button, stream end).
        live_probe: Optional[Dict[str, Any]] = None
        if url_target:
            update_job_state(job_id, status="downloading", progress=2.0, stage="Checking whether the URL is a live stream...")
            live_probe = await asyncio.get_running_loop().run_in_executor(
                None,
                lambda: probe_live_status(url_target, getattr(req, "cookies_from_browser", None), getattr(req, "cookies_file", None)),
            )
            if live_probe["is_live"]:
                effective_timeout = None

        logger.info(
            f"Starting background worker task for job_id={job_id} with dynamic timeout: "
            f"{'none (live stream)' if effective_timeout is None else f'{effective_timeout:.1f}s'} "
            f"(video_dur={video_dur:.1f}s, device={'GPU' if is_gpu else 'CPU'})."
        )

        # Several videos can be started at once (Videos page). They share one GPU, so at most
        # VIDEO_SLOTS run together and the rest wait their turn; live sessions never wait.
        if not (live_probe and live_probe["is_live"]):
            slot = _video_slots()
            if slot.locked():
                update_job_state(job_id, status="queued", progress=0.0,
                                 stage="Waiting in line: another video is being clipped. This one starts when it finishes.")
                logger.info(f"Job {job_id} waits for a free video slot ({VIDEO_SLOTS} at a time)")
            await slot.acquire()
            slot_held = True

        # Clipping for a campaign: keep the clip length inside its range, leave a watermark off
        # when it forbids one; render_highlight_clip adds its hashtags and checklist to each clip.
        run_min, run_max = getattr(req, "min_duration", None), getattr(req, "max_duration", None)
        run_watermark = getattr(req, "watermark_path", None)
        if getattr(req, "campaign_id", None):
            try:
                from pipeline.campaigns import bind_job, fit_length
                camp = await asyncio.get_running_loop().run_in_executor(None, lambda: bind_job(job_id, req.campaign_id))
                if camp:
                    rules = camp.get("rules") or {}
                    run_min, run_max, len_note = fit_length(rules, run_min, run_max, dur)
                    notes = [len_note] if len_note else []
                    if rules.get("no_watermark") and run_watermark:
                        run_watermark = None
                        notes.append("watermark left off (the campaign forbids one)")
                    logger.info(f"Job {job_id} clips for campaign {camp.get('title')!r}"
                                + (f": {', '.join(notes)}" if notes else ""))
                else:
                    logger.warning(f"Job {job_id}: campaign {req.campaign_id} not found; clipping without its rules")
            except Exception as e_camp:
                logger.warning(f"Job {job_id}: campaign rules could not be applied ({e_camp})")

        # Wrap the main pipeline execution in asyncio.wait_for with dynamic timeout
        result = await asyncio.wait_for(
            run_clipping_pipeline(
                job_id=job.job_id,
                video_path=video_path,
                video_url=url_target,
                clip_count=req.clip_count,
                target_duration=dur,
                min_clip_duration=run_min,
                max_clip_duration=run_max,
                template=req.template,
                subtitle_style=req.subtitle_style,
                template_pool=getattr(req, "templates", None),
                style_pool=getattr(req, "subtitle_styles", None),
                use_ollama=req.use_ollama,
                chat_log_path=req.chat_log_path,
                enable_face_tracking=getattr(req, "enable_face_tracking", True),
                remove_silence=getattr(req, "remove_silence", True),
                ai_provider=getattr(req, "ai_provider", None),
                api_key=getattr(req, "api_key", None),
                text_color=getattr(req, "text_color", None),
                highlight_color=getattr(req, "highlight_color", None),
                enable_progress_bar=getattr(req, "enable_progress_bar", False),
                progress_bar_color=getattr(req, "progress_bar_color", "#2E7D32"),
                hook_title=getattr(req, "hook_title", None),
                cta_text=getattr(req, "cta_text", None),
                pip_corner=getattr(req, "pip_corner", "bottom_right"),
                facecam_position=getattr(req, "facecam_position", "auto"),
                facecam_ratio=getattr(req, "facecam_ratio", 0.40),
                bg_music=getattr(req, "bg_music", False),
                bg_music_path=getattr(req, "bg_music_path", None),
                sfx_cuts=getattr(req, "sfx_cuts", False),
                music_mood=getattr(req, "music_mood", "auto"),
                sfx_level=getattr(req, "sfx_level", "normal"),
                live_reactions=getattr(req, "live_reactions", True),
                profanity_censor=getattr(req, "profanity_censor", False),
                hook_teaser=getattr(req, "hook_teaser", True),
                caption_language=getattr(req, "caption_language", "auto"),
                reel_format=getattr(req, "reel_format", True),
                reel_agent=getattr(req, "reel_agent", True),
                ai_upscale=getattr(req, "ai_upscale", True),
                watermark_path=run_watermark,
                custom_font_path=getattr(req, "custom_font_path", None),
                max_quality=getattr(req, "max_quality", "1080p"),
                cookies_from_browser=getattr(req, "cookies_from_browser", None),
                cookies_file=getattr(req, "cookies_file", None),
                live_probe=live_probe,
                vod_start=vod_seconds[0],
                vod_end=vod_seconds[1],
                use_chat_replay=getattr(req, "use_chat_replay", True),
                moments_text=getattr(req, "moments_text", None),
                moment_screenshots=getattr(req, "moment_screenshots", None),
                only_my_moments=getattr(req, "only_my_moments", False),
            ),
            timeout=effective_timeout,
        )
        return result

    except asyncio.TimeoutError:
        timeout_err = f"Pipeline execution timed out after {int(effective_timeout)} seconds."
        logger.error(f"Anti-hang watchdog: Job {job_id} timed out after {effective_timeout} seconds.")
        cur_rem = token_tracker.get_status().get("tokens_remaining", 50000)
        update_job_state(
            job_id,
            status="failed",
            progress=100.0,
            stage="Timed Out",
            tokens_remaining=cur_rem,
            error=timeout_err,
            error_message=timeout_err,
        )
        await job_manager.update_job(
            job_id=job_id,
            status="failed",
            progress=100.0,
            stage="Timed Out",
            error=timeout_err,
            error_message=timeout_err,
        )
        return job_store.get(job_id, {})

    except Exception as e:
        clean_err = extract_clean_error(e)
        logger.error(f"Global unhandled exception in background task for job {job_id}: {clean_err}\n{traceback.format_exc()}")
        cur_rem = token_tracker.get_status().get("tokens_remaining", 50000)
        update_job_state(
            job_id,
            status="failed",
            progress=100.0,
            stage="Failed",
            tokens_remaining=cur_rem,
            error=clean_err,
            error_message=clean_err,
        )
        await job_manager.update_job(
            job_id=job_id,
            status="failed",
            progress=100.0,
            stage="Failed",
            error=clean_err,
            error_message=clean_err,
        )
        return job_store.get(job_id, {})
    finally:
        if slot_held:
            _video_slots().release()
        # Finished clips are already in the library (Clips/ + edit_sources/): the job's working
        # folder (downloaded sections, audio, temporary cuts) only fills the disk. 102 old job
        # folders once took 49 GB and filled the drive. Live recording pieces stay for salvage.
        await asyncio.get_running_loop().run_in_executor(None, lambda: cleanup_job_dir(job_id))


def cleanup_job_dir(job_id: str) -> None:
    """Deletes a finished job's working files in storage/output/<job>, except live_segments/."""
    if os.getenv("KEEP_WORK_FILES", "0") == "1":
        return
    job_dir = OUTPUT_DIR / job_id
    if not job_dir.is_dir():
        return
    freed = 0
    for f in sorted(job_dir.rglob("*"), key=lambda q: -len(q.parts)):
        if ("live_segments" in f.relative_to(job_dir).parts or f.name == "full_recording.mp4"
                or re.fullmatch(r"clip_\d+\.mp4", f.name)):
            # an unmerged / unmoved stream recording, or a finished clip the library could not
            # take: the only copy (import_existing_outputs moves them in at the next startup)
            continue
        try:
            if f.is_file():
                freed += f.stat().st_size
                f.unlink()
            elif f.is_dir() and not any(f.iterdir()):
                f.rmdir()
        except OSError:
            pass
    try:
        if not any(job_dir.iterdir()):
            job_dir.rmdir()
    except OSError:
        pass
    if freed:
        logger.info(f"Job {job_id}: deleted {freed / 1e6:.0f} MB of working files (clips are in the library)")


# ==============================================================================
# FastAPI Application & Lifespan
# ==============================================================================
@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_samples_dirs()
    loop = asyncio.get_running_loop()
    job_manager.set_loop(loop)
    check_ytdlp_version()
    from core.clip_library import import_existing_outputs, register_all
    await loop.run_in_executor(None, import_existing_outputs)  # one-time: earlier clips -> Clips folder
    from pipeline.live_session import salvage_unfinished_recordings
    register_all(job_manager)  # clips from earlier runs stay playable / downloadable
    loop.run_in_executor(None, salvage_unfinished_recordings)  # live recordings cut off by a restart
    from pipeline.thumbnail_studio import cleanup_old_packs
    loop.run_in_executor(None, cleanup_old_packs)  # Thumbnail Maker sets older than 7 days
    from pipeline.sound_library import ensure_library
    from pipeline.previews import build_all_previews

    def _sound_and_previews():
        ensure_library()       # music + sound effects library (built once, then cached)
        build_all_previews()   # music / caption previews for the settings page
    loop.run_in_executor(None, _sound_and_previews)
    from core.post_queue import scheduler_loop
    post_scheduler = loop.create_task(scheduler_loop())  # scheduled YouTube / Instagram posts
    token_status = token_tracker.get_status()
    logger.info(f"Hookline API server initialized. Tokens remaining: {token_status.get('tokens_remaining', 50000)}")
    yield
    post_scheduler.cancel()
    logger.info("Hookline API server shutting down.")


app = FastAPI(
    title="Hookline Backend API",
    description="100% Free Local AI Video Clipping Pipeline with Chat Reaction Engine & SaaS Tokens",
    version="1.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include core routes
app.include_router(api_router)

# Mount static output files
app.mount("/static/output", StaticFiles(directory=str(OUTPUT_DIR)), name="output_static")


# Token management endpoints
@app.get("/api/tokens", response_model=TokenStatusResponse)
async def get_tokens():
    """Returns simulated SaaS token quota and usage statistics."""
    return token_tracker.get_status()


@app.post("/api/tokens/refill", response_model=TokenStatusResponse)
async def refill_tokens():
    """Refills simulated token quota (+50,000 free tokens)."""
    return token_tracker.refill(50_000)


# Chat log file upload endpoint
@app.post("/api/upload-chat", response_model=UploadResponse)
async def upload_chat_log(file: UploadFile = File(...)):
    """Uploads an optional Twitch or YouTube chat log file (.json or .txt)."""
    file_id = f"chat_{uuid.uuid4().hex[:12]}"
    filename = Path(file.filename or "chat.txt").name
    dest = UPLOADS_DIR / f"{file_id}_{filename}"

    size_bytes = 0
    async with aiofiles.open(dest, "wb") as f_out:
        while chunk := await file.read(1024 * 1024):
            size_bytes += len(chunk)
            await f_out.write(chunk)

    logger.info(f"Saved uploaded chat log: {dest.name} ({size_bytes} bytes)")
    return UploadResponse(
        file_id=file_id,
        file_path=str(dest),
        filename=filename,
        size_bytes=size_bytes,
    )


@app.get("/")
async def root():
    return {
        "service": "Hookline API",
        "status": "online",
        "tokens": token_tracker.get_status(),
        "docs": "/docs",
        "api": "/api",
    }
