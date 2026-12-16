"""
Live chat-spike clipping session.

For a currently-live YouTube/Twitch/Kick URL:
  1. LiveRecorder records the whole stream (from when the job starts) into wall-clock segments.
  2. A chat collector follows live chat; LiveSpikeDetector watches it for bursts and spam waves.
  3. Each spike at time T is cut from the recording (T - pre .. T + post, NVENC), transcribed with
     faster-whisper on the GPU, and rendered into a 9:16 short as soon as its video is recorded.
     Clips are pushed to the job while the stream is still running.
  4. When the stream ends, the user presses Stop, or a safety limit is hit, open bursts are
     flushed, recording stops, the segments are merged into full_recording.mp4, and the job completes.

main.py passes in update_state/render_clip callbacks so this module does not import main.
"""

import asyncio
import logging
import threading
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from core.config import (
    LIVE_KEEP_RECORDING,
    LIVE_MAX_CLIPS,
    LIVE_MAX_HOURS,
    LIVE_POST_SPIKE_SEC,
    LIVE_PRE_SPIKE_SEC,
    REEL_POST_SEC,
    REEL_PRE_SEC,
    MOMENT_LOOKBACK_LIVE_SEC,
    LIVE_REACTIONS,
    LIVE_REACTION_SCAN_SEC,
    LIVE_SPIKE_EXPLOSION_RATE,
    LIVE_SPIKE_RATE_MULTIPLIER,
)
from core.token_tracker import token_tracker
from pipeline.audio_extractor import extract_audio
from pipeline.downloader import extract_clean_error
from pipeline.live_chat import create_chat_collector
from pipeline.live_recorder import LiveRecorder
from pipeline.live_spike_detector import BASELINE_SEC, WINDOW_SEC, LiveSpikeDetector, Spike
from core.clip_library import save_recording, set_job_label

logger = logging.getLogger("autoshorts.live_session")

# job_id -> stop flag, so POST /api/jobs/{id}/stop can end a running live session.
_STOP_FLAGS: Dict[str, threading.Event] = {}
# job_id -> recorder of a running session (the timeline on the Live Streams page reads it), and
# a callback that adds a clip made by hand from that timeline (pipeline/live_timeline.py).
RECORDERS: Dict[str, LiveRecorder] = {}
CLIP_SINKS: Dict[str, Callable[[Dict[str, Any]], None]] = {}


def request_stop(job_id: str) -> bool:
    flag = _STOP_FLAGS.get(job_id)
    if not flag:
        return False
    flag.set()
    return True


def is_live_session(job_id: str) -> bool:
    return job_id in _STOP_FLAGS


def _hms(seconds: float) -> str:
    s = int(max(0, seconds))
    return f"{s // 3600:d}:{s % 3600 // 60:02d}:{s % 60:02d}"


async def run_live_session(
    *,
    job_id: str,
    url: str,
    job_dir: Path,
    update_state: Callable[..., Dict[str, Any]],
    render_clip: Callable[..., Awaitable[Dict[str, Any]]],
    render_settings: Dict[str, Any],
    clip_duration: float = 60.0,
    max_quality: Optional[str] = "1080p",
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
) -> Dict[str, Any]:
    loop = asyncio.get_running_loop()
    stop_flag = threading.Event()
    _STOP_FLAGS[job_id] = stop_flag

    # Stats for the Live Streams page, sent with every state update.
    info: Dict[str, Any] = {
        "url": url, "title": "", "platform": "", "phase": "connecting",
        "started_at": time.time(), "ended_at": None, "recorded_sec": 0.0,
        "chat_messages": 0, "chat_rate": 0.0, "chat_baseline": 0.0,
        "spikes_detected": 0, "spikes_waiting": 0, "clips_made": 0, "clips_failed": 0,
        "clip_seconds": 0.0, "clip_duration": float(clip_duration or 60.0),
        "min_clip_duration": float(render_settings.get("min_duration") or clip_duration or 60.0),
        "activity": "", "stop_reason": "", "events": [],
    }
    _push_state = update_state

    def update_state(**kw: Any) -> Dict[str, Any]:  # noqa: F811 - wraps the caller's update_state
        if kw.get("stage"):
            info["activity"] = kw["stage"]
        if kw.get("status") == "completed":
            info["phase"], info["ended_at"] = "done", time.time()
        elif kw.get("status") == "failed":
            info["phase"], info["ended_at"] = "failed", time.time()
        return _push_state(live={**info, "events": list(info["events"])}, **kw)

    def event(kind: str, text: str) -> None:
        ts = time.time()
        info["events"].append({"at": ts, "stream_time": _hms(ts - info["started_at"]), "kind": kind, "text": text})
        del info["events"][:-80]

    def fail(msg: str) -> Dict[str, Any]:
        RECORDERS.pop(job_id, None)
        CLIP_SINKS.pop(job_id, None)
        return update_state(
            status="failed", progress=100.0, stage="Live Clipping Failed",
            tokens_remaining=token_tracker.get_status().get("tokens_remaining", 50000),
            error=msg, error_message=msg,
        )

    recorder = LiveRecorder(url, job_dir / "live_segments", max_quality, cookies_from_browser, cookies_file)
    RECORDERS[job_id] = recorder
    try:
        chat = create_chat_collector(url, job_dir / "live_chat", cookies_file, cookies_from_browser)
    except ValueError as e:
        _STOP_FLAGS.pop(job_id, None)
        return fail(str(e))

    update_state(status="live_recording", progress=5.0,
                 stage=f"Live stream detected. Connecting to the video and {chat.display_name} chat...")
    try:
        await loop.run_in_executor(None, recorder.start)
        set_job_label(job_id, recorder.title)
        info["title"], info["platform"] = recorder.title, chat.display_name
        info["started_at"] = recorder.started_at or info["started_at"]
        info["phase"] = "recording"
        event("start", f"Recording started; watching {chat.display_name} chat")
    except Exception as e:
        _STOP_FLAGS.pop(job_id, None)
        return fail(f"Could not start recording the live stream: {extract_clean_error(e)}")
    chat.start()

    # Clip window: from LIVE_PRE_SPIKE_SEC (5 s) before chat starts to surge until chat calms
    # down again (+ LIVE_POST_SPIKE_SEC), fitted to the clip-length setting: a moment shorter than
    # the shortest allowed clip gets more lead-up before the spike, a longer one is cut at the max.
    clip_duration = max(10.0, float(clip_duration or 60.0))   # longest clip
    min_len = max(5.0, min(clip_duration, float(render_settings.get("min_duration") or clip_duration)))
    # Reel format: start 1-2 s before the peak and end right after the payoff (not 8 s of lead-up
    # and the whole chat wave); a short moment is padded at the end, not with more lead-up.
    reel_live = bool((render_settings.get("render_kwargs") or {}).get("reel_format"))
    pre_moment = REEL_PRE_SEC if reel_live else LIVE_PRE_SPIKE_SEC
    post_moment = REEL_POST_SEC if reel_live else LIVE_POST_SPIKE_SEC

    detector = LiveSpikeDetector(
        rate_multiplier=LIVE_SPIKE_RATE_MULTIPLIER,
        clip_pre_sec=LIVE_PRE_SPIKE_SEC,
        clip_post_sec=post_moment,
        explosion_rate=LIVE_SPIKE_EXPLOSION_RATE,
        settle_sec=chat.delivery_delay_sec,
    )

    def fit_window(spike: Spike) -> Spike:
        length = spike.end_ts - spike.start_ts
        if length > clip_duration:
            spike.end_ts = spike.start_ts + clip_duration
        elif length < min_len:
            if reel_live:
                spike.end_ts = spike.start_ts + min_len
            else:
                spike.start_ts = spike.end_ts - min_len
        return spike

    def place_in_recording(spike: Spike) -> Spike:
        """A spike soon after recording started gets its window moved forward, not cut short."""
        rec0 = recorder.first_recorded_ts() or started
        if spike.start_ts < rec0:
            shift = rec0 - spike.start_ts
            spike.start_ts += shift
            spike.end_ts += shift
        return spike
    def find_reacted_moment(spike: Spike) -> Optional[float]:
        """Wall-clock start of the loud moment chat surged about (None if nothing stands out)."""
        from pipeline.moment_finder import find_moment
        onset = spike.onset_ts or spike.peak_ts
        try:
            db, t0 = recorder.loudness(onset - MOMENT_LOOKBACK_LIVE_SEC - 30, onset)
            if db is None:
                return None
            m = find_moment(db, onset - MOMENT_LOOKBACK_LIVE_SEC - t0, onset - t0)
        except Exception as e:
            logger.warning(f"[Live] Could not look for the moment before the chat spike: {e}")
            return None
        if m is not None:
            logger.info(f"[Live] Chat surged {onset - (t0 + m):.1f}s after the moment it reacted to")
        return None if m is None else t0 + m

    use_reactions = bool((render_settings.get("render_kwargs") or {}).get("live_reactions", LIVE_REACTIONS))
    caption_lang = (render_settings.get("render_kwargs") or {}).get("caption_language")
    react_state = {"scan_from": 0.0, "last_scan": 0.0, "handled": [], "words_tr": None}

    def scan_reactions() -> List[Spike]:
        """Streamer reactions recorded since the last scan (see reaction_detector.scan_recording)."""
        from pipeline.reaction_detector import scan_recording
        if react_state["words_tr"] is None:
            from pipeline.whisper_client import LocalTranscriber
            react_state["words_tr"] = LocalTranscriber(model_size="small")
        rec0 = recorder.first_recorded_ts() or started
        bursts, react_state["scan_from"] = scan_recording(
            recorder, max(react_state["scan_from"], rec0 + 30.0), recorder.recorded_until() - 1.0, rec0,
            job_dir, lambda wav: react_state["words_tr"].transcribe(wav, caption_language=caption_lang).get("words", []), react_state["handled"],
            log=lambda b, said: logger.info(f"[Live] Loud moment at {_hms(b.onset - started)}: score {b.score} "
                                            f"({b.reason}) '{said[:80]}'"))
        found: List[Spike] = []
        for b in bursts:
            said = " ".join(str(w.get("word", "")) for w in b.words if b.onset - 1 <= w["start"] <= b.peak + 5)
            found.append(Spike(peak_ts=b.peak, start_ts=b.onset - pre_moment, end_ts=b.end + post_moment,
                               score=round(min(10.0, b.score * 1.6), 1), label=said.strip()[:40] or b.reason,
                               reason=f"streamer reaction: {b.reason}", message_count=0, baseline_rate=0.0,
                               peak_rate=0.0, onset_ts=b.onset, calm_ts=b.end, kind="reaction"))
        return found

    def add_reaction(r: Spike) -> None:
        """Queues a reaction unless a clip already covers it (then that clip is widened to include it)."""
        from pipeline.reaction_detector import PICK_GAP_SEC
        for s in pending:
            if s.start_ts - 3 <= r.onset_ts <= s.end_ts + 3:
                s.start_ts = min(s.start_ts, r.start_ts)
                s.end_ts = max(s.end_ts, r.end_ts)
                fit_window(s)
                return
        for c in recent_windows:
            if c[0] - 3 <= r.onset_ts <= c[1] + 3:
                return                                  # already in a clip that was made
        last = [c for c in recent_windows if c[2] == "reaction"]
        if last and r.peak_ts - last[-1][3] < PICK_GAP_SEC and r.score <= last[-1][4]:
            return                                      # one reaction clip a minute, unless this one is bigger
        pending.append(place_in_recording(fit_window(r)))
        info["reactions_detected"] = info.get("reactions_detected", 0) + 1

    recent_windows: List[tuple] = []   # (start, end, kind, peak, score) of clips already queued
    pending: List[Spike] = []
    clips: List[Dict[str, Any]] = []
    failed_clips = 0
    tokens_used_total = 0
    clip_counter = 0

    def add_manual_clip(clip: Dict[str, Any]) -> None:
        # a clip the user picked on the timeline (made outside this loop, see live_timeline.py)
        clips.append(clip)
        info["clips_made"] = len(clips)
        info["clip_seconds"] = round(info["clip_seconds"] + float(clip.get("duration") or 0), 1)
        event("clip", f"Your clip from {clip.get('stream_time', '?')} is ready ({float(clip.get('duration') or 0):.0f} s)")
        update_state(status="live_recording", clips=list(clips))

    CLIP_SINKS[job_id] = add_manual_clip
    transcriber = None
    started = recorder.started_at or time.time()
    stop_reason = ""

    def pad_cut(a_ts: float, b_ts: float, dest: Path) -> float:
        # The clip's edit source: EDIT_PAD_SEC more of the recording on each side, for the trim handles.
        from core.config import EDIT_PAD_SEC
        rec_start = recorder.first_recorded_ts() or started
        s = max(rec_start, a_ts - EDIT_PAD_SEC)
        e = max(b_ts, min(recorder.recorded_until(), b_ts + EDIT_PAD_SEC))
        recorder.cut(s, e, dest)
        return a_ts - s

    async def render_spike(spike: Spike) -> None:
        nonlocal clip_counter, failed_clips, tokens_used_total, transcriber
        clip_counter += 1
        c_num = clip_counter
        stream_at = _hms((spike.onset_ts or spike.peak_ts) - started)
        is_reaction = spike.kind == "reaction"
        moment_ts = spike.onset_ts if is_reaction else await loop.run_in_executor(None, lambda: find_reacted_moment(spike))
        if moment_ts is not None:
            if reel_live:   # 1-2 s before the peak, no long build-up
                spike.start_ts = max(recorder.first_recorded_ts() or started, moment_ts - pre_moment)
            else:
                spike.start_ts = max(recorder.first_recorded_ts() or started, min(spike.start_ts, moment_ts - LIVE_PRE_SPIKE_SEC))
            if spike.end_ts - spike.start_ts > clip_duration:
                spike.end_ts = spike.start_ts + clip_duration
            elif reel_live and spike.end_ts - spike.start_ts < min_len:
                spike.end_ts = spike.start_ts + min_len
        win_len = spike.end_ts - spike.start_ts
        event("reaction" if is_reaction else "spike",
              f"{'Streamer reaction' if is_reaction else 'Chat spike'} at {stream_at}: {spike.reason}. Making clip #{c_num} "
                       f"({_hms(spike.start_ts - started)} to {_hms(spike.end_ts - started)}, {win_len:.0f} s)")
        try:
            update_state(stage=f"{'Streamer reaction' if is_reaction else 'Chat spike'} at {stream_at} ({spike.reason}). Cutting clip #{c_num}...")
            rec0 = recorder.first_recorded_ts() or started
            # Silence removal can trim up to 30 %: cut a little extra lead-up so the finished clip
            # still fills the window (the render keeps the last win_len seconds, ending at the calm).
            extra = 0.3 * win_len if render_settings.get("remove_silence") else 0.0
            cut_start = max(rec0, spike.start_ts - extra)
            src, dur = await loop.run_in_executor(
                None, lambda: recorder.cut(cut_start, spike.end_ts, job_dir / f"live_src_{c_num}.mp4"))
            wav = job_dir / f"live_src_{c_num}.wav"
            await loop.run_in_executor(None, lambda: extract_audio(str(src), str(wav)))
            if transcriber is None:
                from pipeline.whisper_client import LocalTranscriber
                transcriber = await loop.run_in_executor(None, lambda: LocalTranscriber(model_size="small"))
            update_state(stage=f"Transcribing clip #{c_num} (chat spike at {stream_at})...")
            tr = await loop.run_in_executor(None, lambda: transcriber.transcribe(str(wav), caption_language=caption_lang))
            words = tr.get("words", [])
            hl = {
                "title": (f"Streamer reaction: {spike.label}" if is_reaction else f"Chat reaction: {spike.label}")[:60],
                "score": spike.score,
                "transcript": (tr.get("full_text") or "")[:200],
                "source": "streamer_reaction" if is_reaction else "chat_reaction",
                "chat_label": spike.label,
                "chat_reason": spike.reason,
            }
            clip = await render_clip(
                job_id=job_id, job_dir=job_dir, c_num=c_num, clip_label=f"#{c_num} (live, {stream_at})",
                video_to_render=str(src), render_start=0.0, clip_dur=dur, source_h=0,
                words_for_clip=words, audio_path=str(wav), hl=hl,
                progress=50.0, render_progress=50.0, status="live_recording",
                max_duration=win_len,
                hook_anchor=max(0.0, spike.peak_ts - cut_start),
                moment_at=(max(0.0, moment_ts - cut_start) if moment_ts is not None else None),
                edit_pad_cut=lambda dest: pad_cut(cut_start, spike.end_ts, dest),
                **{**render_settings, "min_duration": win_len},
            )
            dur = clip["duration"]
            cost = token_tracker.calculate_cost(video_duration_sec=dur, words_count=len(words), clip_count=1)
            used, remaining = token_tracker.deduct(cost["total_tokens"])
            tokens_used_total += used
            clip["tokens_used"] = used
            clip["stream_time"] = stream_at
            clip["stream_window"] = [round(cut_start - rec0, 2), round(spike.end_ts - rec0, 2)]
            _remember_window(clip, rec0)
            clip["chat_spike"] = {
                "reason": spike.reason, "label": spike.label, "messages_in_10s": spike.message_count,
                "peak_rate": spike.peak_rate, "normal_rate": spike.baseline_rate,
            }
            clips.append(clip)
            info["clips_made"] = len(clips)
            info["clip_seconds"] = round(info["clip_seconds"] + float(dur or 0), 1)
            event("clip", f"Clip #{c_num} ready ({float(dur or 0):.0f} s, spike at {stream_at})")
            update_state(clips=list(clips), tokens_used=tokens_used_total, tokens_remaining=remaining)
            logger.info(f"[Live] Clip #{c_num} ready: spike at {stream_at}, {spike.reason}")
            # The raw cut and its audio are intermediates; the full recording keeps the source.
            for tmp in (src, wav, job_dir / f"clip_{c_num}_cleaned.mp4"):
                Path(tmp).unlink(missing_ok=True)
        except Exception as e:
            failed_clips += 1
            info["clips_failed"] = failed_clips
            event("error", f"Clip #{c_num} (spike at {stream_at}) failed: {extract_clean_error(e)[:120]}")
            logger.error(f"[Live] Clip #{c_num} (spike at {stream_at}) failed: {extract_clean_error(e)}")
            update_state(stage=f"Clip #{c_num} (spike at {stream_at}) failed: {extract_clean_error(e)[:120]}. Still watching chat...")

    try:
        last_status = 0.0
        while True:
            now = time.time()
            if stop_flag.is_set():
                stop_reason = "Stopped by you"
            elif recorder.ended.is_set():
                stop_reason = recorder.error or "Stream ended"
            elif now - started > LIVE_MAX_HOURS * 3600:
                stop_reason = f"Reached the {LIVE_MAX_HOURS:g} h safety limit"
            elif len(clips) >= LIVE_MAX_CLIPS:
                stop_reason = f"Reached the {LIVE_MAX_CLIPS}-clip limit"
            elif not chat.connected and now - started > 90:
                if not use_reactions:
                    stop_reason = "chat_unavailable"
                elif not info.get("chat_down_noted"):
                    info["chat_down_noted"] = True
                    event("error", f"Could not read {chat.display_name} chat ({chat.error or 'no messages'}); "
                                   "clipping the streamer's reactions only")
                    logger.warning(f"[Live] {chat.display_name} chat unavailable; clipping streamer reactions only")
            if stop_reason:
                break

            chat_window = chat.since(now - detector.settle_sec - BASELINE_SEC - 2 * WINDOW_SEC)
            fresh = detector.update(chat_window, now)
            info["spikes_detected"] += len(fresh)
            pending += [place_in_recording(fit_window(s)) for s in fresh]

            if use_reactions and now - react_state["last_scan"] >= LIVE_REACTION_SCAN_SEC:
                react_state["last_scan"] = now
                try:
                    for r in await loop.run_in_executor(None, scan_reactions):
                        add_reaction(r)
                except Exception as e:
                    logger.warning(f"[Live] Reaction check failed (chat spikes still work): {e}")

            recorded_until = recorder.recorded_until()
            for spike in [s for s in pending if recorded_until >= s.end_ts]:
                pending.remove(spike)
                recent_windows.append((spike.start_ts, spike.end_ts, spike.kind, spike.peak_ts, spike.score))
                del recent_windows[:-30]
                await render_spike(spike)

            if now - last_status >= 4:
                last_status = now
                waiting = f", {len(pending)} spike(s) waiting for video" if pending else ""
                info.update(recorded_sec=round(now - started, 1), chat_messages=chat.count(),
                            chat_rate=round(detector.current_rate, 2), chat_baseline=round(detector.current_baseline, 2),
                            spikes_waiting=len(pending))
                update_state(
                    status="live_recording", progress=50.0,
                    stage=(f"LIVE {_hms(now - started)} recorded | {chat.display_name} chat: {chat.count()} msgs, "
                           f"{detector.current_rate:.1f}/s (normal {detector.current_baseline:.1f}/s) | "
                           f"{len(clips)} clip(s){waiting}. Watching for chat spikes"
                           f"{' and streamer reactions' if use_reactions else ''}..."),
                )
            await asyncio.sleep(2.0)
    finally:
        await loop.run_in_executor(None, chat.stop)
        await loop.run_in_executor(None, recorder.stop)
        _STOP_FLAGS.pop(job_id, None)

    # Clips picked by hand on the timeline that are still being made need the segments: wait for them.
    from pipeline.live_timeline import wait_for_manual_clips
    await wait_for_manual_clips(job_id)
    RECORDERS.pop(job_id, None)
    CLIP_SINKS.pop(job_id, None)

    if stop_reason == "chat_unavailable":
        detail = chat.error or "no chat messages could be read"
        return fail(f"Could not read {chat.display_name} live chat ({detail}). "
                    "Chat may be disabled, members-only, or the platform blocked the request.")

    # Finish: judge the last settle_sec of chat too (no more messages are coming), close any
    # burst still open, and render everything whose video exists.
    end_now = time.time()
    chat_window = chat.since(end_now - detector.settle_sec - BASELINE_SEC - 2 * WINDOW_SEC)
    info["phase"], info["stop_reason"] = "finishing", stop_reason
    info["recorded_sec"] = round(end_now - started, 1)
    event("stop", f"{stop_reason}. Finishing the last clips")
    late = detector.update(chat_window, end_now + detector.settle_sec) + detector.flush()
    info["spikes_detected"] += len(late)
    pending += [place_in_recording(fit_window(s)) for s in late]
    info["spikes_waiting"] = len(pending)
    if pending:
        update_state(stage=f"{stop_reason}. Rendering {len(pending)} remaining clip(s)...")
    for spike in pending:
        # Stream over: a spike near the end is clipped from whatever video exists, if enough of it does.
        if recorder.recorded_until() - spike.start_ts >= min(10.0, clip_duration):
            await render_spike(spike)

    # All clips are cut and saved. The whole stream is kept as one recording in the session's
    # Clips folder (the user deletes it from Completed sessions), unless LIVE_KEEP_RECORDING=0.
    full = None
    if LIVE_KEEP_RECORDING:
        update_state(stage=f"{stop_reason}. Saving the full stream recording...")
        full = await loop.run_in_executor(None, lambda: recorder.merge_full_recording(job_dir / "full_recording.mp4"))
        if full:
            full = await loop.run_in_executor(None, lambda: save_recording(job_id, full)) or full
            event("cleanup", "Full stream recording saved (delete it any time from Completed sessions)")
    else:
        update_state(stage=f"{stop_reason}. Clips saved; deleting the stream recording...")
        await loop.run_in_executor(None, recorder.delete_segments)
        event("cleanup", "Stream recording deleted (clips are saved)")

    try:
        from core.clip_library import save_session_info
        info["phase"], info["ended_at"] = "done", time.time()
        await loop.run_in_executor(None, lambda: save_session_info(job_id, {
            **{k: v for k, v in info.items() if k != "events"}, "events": info["events"][-40:],
            "clip_count": len(clips), "failed_clips": failed_clips, "stop_reason": stop_reason}))
    except Exception as e_info:
        logger.warning(f"[Live] Could not save the session summary: {e_info}")

    summary = f"{stop_reason}. {len(clips)} chat-spike clip(s) from {_hms(time.time() - started)} of stream"
    if failed_clips:
        summary += f" ({failed_clips} failed)"
    if full:
        summary += ". Clips and the full stream recording are in your Clips folder"
    else:
        summary += ". Clips are in your Clips folder; the stream recording was deleted"
    return update_state(
        status="completed", progress=100.0, stage=summary, clips=list(clips),
        tokens_used=tokens_used_total,
        tokens_remaining=token_tracker.get_status().get("tokens_remaining", 50000),
    )


def _remember_window(clip: Dict[str, Any], rec0: float) -> None:
    """Stores where the clip sits in the stream recording (timeline markers after the stream)."""
    try:
        from core.clip_library import update_meta
        update_meta(clip["id"], {"stream_time": clip.get("stream_time"), "stream_window": clip.get("stream_window")})
    except Exception as e:
        logger.debug(f"[Live] Could not store the clip's stream position: {e}")


def salvage_unfinished_recordings() -> None:
    """
    Startup: a live session cut off by a backend restart / crash leaves its 10 s segments in
    output/<job>/live_segments. Clips finished before the cut-off are already in the library.
    With LIVE_KEEP_RECORDING=1 the segments are merged into a full recording in the library;
    otherwise (default) they are deleted, like at the end of a normal session.
    """
    from core.config import OUTPUT_DIR

    for seg_dir in OUTPUT_DIR.glob("*/live_segments"):
        if not any(seg_dir.glob("seg_*.ts")):
            continue
        job_id = seg_dir.parent.name
        if is_live_session(job_id):
            continue
        try:
            rec = LiveRecorder("recovered", seg_dir)
            rec.ended.set()  # no FFmpeg running: every segment on disk is complete
            if not LIVE_KEEP_RECORDING:
                rec.delete_segments()
                continue
            set_job_label(job_id, "recovered live recording")
            full = rec.merge_full_recording(seg_dir.parent / "full_recording.mp4")
            if full:
                save_recording(job_id, full)
                logger.info(f"Recovered live recording of job {job_id} after a restart.")
        except Exception as e:
            logger.warning(f"Could not recover live recording in {seg_dir}: {e}")
