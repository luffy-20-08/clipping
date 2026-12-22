"""
Local Posted-Reels Content Analyzer (FFmpeg + Whisper + numpy/scipy/OpenCV).

Analyzes posted Instagram Reels and local sample exports 100% locally with zero
third-party network calls. Uses local-first media lookup (SQLite/publish log/
post_queue/samples/Clips) before optional official Graph API download strictly for
the user's own verified Instagram account.
"""
from __future__ import annotations

import csv
import json
import logging
import math
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import httpx
import numpy as np
from scipy.io import wavfile
from scipy.ndimage import uniform_filter1d
from scipy.signal import resample_poly

from core.config import (
    CLIPS_DIR,
    OUTPUT_DIR,
    SAMPLES_DIR,
    STORAGE_DIR,
    ensure_samples_dirs,
    get_ig_graph_host,
    get_ig_graph_version,
    redact_secrets,
)

logger = logging.getLogger("autoshorts.reels_content_analyzer")

_SAFE_POST_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_PTS_TIME_RE = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")
_IG_SHORTCODE_RE = re.compile(r"instagram\.com/(?:[^/]+/)?(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)")
_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}


def _cache_media_dir() -> Path:
    d = STORAGE_DIR / "cache" / "reels_media"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ig_shortcode(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    m = _IG_SHORTCODE_RE.search(str(url))
    return m.group(1) if m else None


def _is_valid_post_id(post_id: str) -> bool:
    return bool(post_id and _SAFE_POST_ID_RE.fullmatch(str(post_id).strip()))


# ------------------------------------------------------------------------------
# Local FFprobe / FFmpeg / OpenCV / Audio DSP Feature Extractors (Zero Network)
# ------------------------------------------------------------------------------
def has_audio_stream(video_path: str | Path) -> bool:
    """Checks via ffprobe whether the media file has at least one audio stream."""
    p = Path(video_path)
    if not p.is_file():
        return False
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "a",
        "-show_entries",
        "stream=codec_type",
        "-of",
        "csv=p=0",
        str(p),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if res.returncode != 0:
            return False
        lines = [ln.strip().lower() for ln in (res.stdout or "").splitlines() if ln.strip()]
        return any("audio" in ln for ln in lines)
    except Exception as e:
        logger.debug(f"ffprobe audio stream check failed for {p}: {e}")
        return False


def probe_duration_seconds(video_path: str | Path) -> float:
    """Exact duration in seconds via ffprobe, rounded to 2 decimals."""
    p = Path(video_path)
    if not p.is_file():
        return 0.0
    for entries in ("format=duration", "stream=duration"):
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            entries,
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(p),
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            for line in (res.stdout or "").splitlines():
                line = line.strip()
                if not line or line.upper() == "N/A":
                    continue
                val = float(line)
                if math.isfinite(val) and val > 0:
                    return round(val, 2)
        except Exception:
            continue
    # OpenCV fallback if ffprobe failed
    try:
        cap = cv2.VideoCapture(str(p))
        if cap.isOpened():
            fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
            frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0
            cap.release()
            if fps > 0 and frames > 0:
                return round(float(frames / fps), 2)
        cap.release()
    except Exception:
        pass
    return 0.0


def _dedupe_cut_times(times: Sequence[float], min_gap: float = 0.4) -> List[float]:
    deduped: List[float] = []
    for t in sorted(float(x) for x in times if math.isfinite(x) and x > 0.0):
        if not deduped or (t - deduped[-1]) >= min_gap:
            deduped.append(t)
    return deduped


def _detect_cuts_opencv(video_path: Path, sample_step_sec: float = 0.2, threshold: float = 0.55) -> List[float]:
    """Fallback scene-cut detector using OpenCV HSV histogram correlation."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return []
    cuts: List[float] = []
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        if fps <= 0:
            fps = 30.0
        frame_step = max(1, int(round(fps * sample_step_sec)))
        prev_hist = None
        frame_idx = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if frame_idx % frame_step == 0:
                hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
                hist = cv2.calcHist([hsv], [0, 1], None, [32, 32], [0, 180, 0, 256])
                cv2.normalize(hist, hist)
                if prev_hist is not None:
                    corr = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL))
                    if corr < threshold:
                        cuts.append(frame_idx / fps)
                prev_hist = hist
            frame_idx += 1
    finally:
        cap.release()
    return _dedupe_cut_times(cuts, min_gap=0.4)


def detect_cuts_per_minute(video_path: str | Path, duration_sec: float) -> float:
    """Computes scene cuts per minute via FFmpeg scene filter with OpenCV HSV fallback."""
    if duration_sec <= 0:
        return 0.0
    p = Path(video_path)
    if not p.is_file():
        return 0.0

    cuts: Optional[List[float]] = None
    cmd = [
        "ffmpeg",
        "-v",
        "info",
        "-i",
        str(p),
        "-vf",
        "select='gt(scene,0.35)',showinfo",
        "-f",
        "null",
        "-",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if res.returncode == 0:
            raw_times = [float(m.group(1)) for m in _PTS_TIME_RE.finditer(res.stderr or "")]
            cuts = _dedupe_cut_times(raw_times, min_gap=0.4)
    except Exception as e:
        logger.debug(f"FFmpeg scene-cut detection failed for {p}: {e}")

    if not cuts:
        cuts = _detect_cuts_opencv(p)

    return round((len(cuts) / duration_sec) * 60.0, 2)


def measure_loudness_lufs(media_path: str | Path) -> Optional[float]:
    """Measures integrated loudness (LUFS) via FFmpeg loudnorm; non-finite values become None."""
    p = Path(media_path)
    if not p.is_file():
        return None
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(p),
        "-af",
        "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
        "-f",
        "null",
        "-",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        stderr = res.stderr or ""
        end_idx = stderr.rfind("}")
        start_idx = stderr.rfind("{", 0, end_idx + 1) if end_idx != -1 else -1
        if start_idx == -1 or end_idx == -1:
            return None
        payload = json.loads(stderr[start_idx : end_idx + 1])
        raw_i = payload.get("input_i")
        if raw_i is None:
            return None
        val = float(raw_i)
        if not math.isfinite(val):
            return None
        return round(val, 2)
    except Exception as e:
        logger.debug(f"FFmpeg loudnorm failed for {p}: {e}")
        return None


def _load_wav_mono_16k(wav_path: str | Path) -> np.ndarray:
    sr, data = wavfile.read(str(wav_path))
    if data.ndim > 1:
        data = data.mean(axis=1)
    if data.dtype == np.int16:
        arr = data.astype(np.float32) / 32768.0
    elif data.dtype == np.int32:
        arr = data.astype(np.float32) / 2147483648.0
    elif data.dtype == np.uint8:
        arr = (data.astype(np.float32) - 128.0) / 128.0
    else:
        arr = data.astype(np.float32)
    if sr != 16000 and len(arr) > 0:
        gcd = math.gcd(16000, int(sr))
        arr = resample_poly(arr, 16000 // gcd, int(sr) // gcd).astype(np.float32)
    return arr


MUSIC_CFA_THRESHOLD = 1.8


def _continuous_frequency_activation(waveform: np.ndarray, sample_rate: int = 16000, max_seconds: int = 180) -> float:
    """
    Median "continuous frequency activation" over 2.5 s blocks (Seyerlehner et al., 2007).

    Music holds notes, so the same frequency bins stay lit for a whole block, even quietly under
    speech. Voices glide and engines or crowds are broadband, so neither leaves steady lines.
    """
    n_fft, hop, block = 1024, max(1, int(sample_rate * 0.02)), 125
    x = np.asarray(waveform[: sample_rate * max_seconds], dtype=np.float32)
    if len(x) < n_fft:
        x = np.pad(x, (0, n_fft - len(x)))
    top_bin = int(5000 / (sample_rate / n_fft))
    window = np.hanning(n_fft).astype(np.float32)
    starts = np.arange(1 + (len(x) - n_fft) // hop) * hop
    scores: List[float] = []
    for b in range(0, max(1, len(starts) - block // 2), block):
        frames = x[starts[b : b + block][:, None] + np.arange(n_fft)[None, :]]
        if 20.0 * math.log10(float(np.sqrt(np.mean(np.square(frames), axis=1)).max()) + 1e-9) < -50.0:
            continue  # silent block says nothing about music
        db = 20.0 * np.log10(np.abs(np.fft.rfft(frames * window, axis=1))[:, :top_bin] + 1e-6)
        activation = ((db - uniform_filter1d(db, 21, axis=1)) > 4.0).mean(axis=0)
        peaks: List[float] = []
        for i in range(1, top_bin - 1):
            if activation[i] >= activation[i - 1] and activation[i] > activation[i + 1]:
                lo = hi = i
                while lo > 0 and activation[lo - 1] <= activation[lo]:
                    lo -= 1
                while hi < top_bin - 1 and activation[hi + 1] <= activation[hi]:
                    hi += 1
                peaks.append(float(activation[i] - max(activation[lo], activation[hi])))
        scores.append(sum(sorted(peaks)[-5:]))
    return float(np.median(scores)) if scores else 0.0


def analyze_audio_signal(waveform: np.ndarray, sample_rate: int = 16000) -> Dict[str, Any]:
    """
    Computes silence_ratio (-38 dBFS, 200ms windows) and music_present + music_confidence
    using steady-note detection (see _continuous_frequency_activation).
    """
    if waveform is None or len(waveform) == 0:
        return {"silence_ratio": 1.0, "music_present": False, "music_confidence": 0.0}

    win = max(1, int(round(sample_rate * 0.2)))  # 200ms windows
    n_wins = max(1, len(waveform) // win)
    if len(waveform) < win:
        rms = float(np.sqrt(np.mean(np.square(waveform)) + 1e-12))
        db = 20.0 * math.log10(max(rms, 1e-9))
        silence_ratio = 1.0 if db < -38.0 else 0.0
        frame_dbs = np.array([db], dtype=np.float32)
    else:
        trimmed = waveform[: n_wins * win].reshape(n_wins, win)
        rms_vals = np.sqrt(np.mean(np.square(trimmed), axis=1) + 1e-12)
        frame_dbs = 20.0 * np.log10(np.maximum(rms_vals, 1e-9))
        silence_ratio = round(float(np.mean(frame_dbs < -38.0)), 3)

    # Silence/near-silent clip -> no music
    active_frac = float(np.mean(frame_dbs > -50.0))
    if float(np.max(frame_dbs)) < -48.0 or active_frac < 0.08:
        return {
            "silence_ratio": silence_ratio,
            "music_present": False,
            "music_confidence": 0.0,
        }

    score = _continuous_frequency_activation(waveform, sample_rate)
    # Measured medians: speech 1.1-1.2, noise 0.7, music under speech at -18 dB 1.9-3.4, music alone 3.7-5.0.
    confidence = round(max(0.0, min(1.0, 0.5 + (score - MUSIC_CFA_THRESHOLD) / 1.8)), 3)
    return {
        "silence_ratio": silence_ratio,
        "music_present": bool(score >= MUSIC_CFA_THRESHOLD),
        "music_confidence": confidence,
    }


def analyze_video_file(
    video_path: str | Path,
    *,
    model_size: str = "base",
    local_files_only: bool = True,
) -> Dict[str, Any]:
    """
    Extracts all 8 content features from a local video file with zero network calls:
    hook_text, transcript, cuts_per_minute, length_seconds, caption_density,
    loudness_lufs, music_present (+ music_confidence), silence_ratio.
    """
    p = Path(video_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    length_seconds = probe_duration_seconds(p)
    cuts_per_minute = detect_cuts_per_minute(p, length_seconds)

    if not has_audio_stream(p):
        return {
            "hook_text": "",
            "transcript": "",
            "word_count": 0,
            "cuts_per_minute": cuts_per_minute,
            "length_seconds": length_seconds,
            "caption_density": 0.0,
            "loudness_lufs": None,
            "music_present": False,
            "music_confidence": 0.0,
            "silence_ratio": 1.0,
            "language": None,
        }

    from pipeline.audio_extractor import extract_audio
    from pipeline.whisper_client import WhisperClient

    with tempfile.TemporaryDirectory(prefix="reel_ana_") as td:
        wav_path = Path(td) / "audio.wav"
        extract_audio(str(p), str(wav_path))
        waveform = _load_wav_mono_16k(wav_path)
        if len(waveform) == 0:
            return {
                "hook_text": "",
                "transcript": "",
                "word_count": 0,
                "cuts_per_minute": cuts_per_minute,
                "length_seconds": length_seconds,
                "caption_density": 0.0,
                "loudness_lufs": None,
                "music_present": False,
                "music_confidence": 0.0,
                "silence_ratio": 1.0,
                "language": None,
            }

        audio_stats = analyze_audio_signal(waveform, sample_rate=16000)
        loudness_lufs = measure_loudness_lufs(wav_path)
        tr = WhisperClient.transcribe(
            str(wav_path),
            model_size=model_size,
            local_files_only=local_files_only,
        )

    words = tr.get("words") or []
    transcript = str(tr.get("full_text") or "").strip()
    if not transcript and words:
        transcript = " ".join(str(w.get("word") or "").strip() for w in words if str(w.get("word") or "").strip())

    hook_words = [
        str(w.get("word") or "").strip()
        for w in words
        if str(w.get("word") or "").strip() and float(w.get("start") or 0.0) < 3.0
    ]
    hook_text = " ".join(hook_words).strip()

    word_count = len(words) if words else len(transcript.split())
    caption_density = round(word_count / max(length_seconds, 0.1), 3) if word_count > 0 else 0.0

    return {
        "hook_text": hook_text,
        "transcript": transcript,
        "word_count": word_count,
        "cuts_per_minute": cuts_per_minute,
        "length_seconds": length_seconds,
        "caption_density": caption_density,
        "loudness_lufs": loudness_lufs,
        "music_present": bool(audio_stats["music_present"]),
        "music_confidence": float(audio_stats["music_confidence"]),
        "silence_ratio": float(audio_stats["silence_ratio"]),
        "language": tr.get("language"),
    }


# ------------------------------------------------------------------------------
# Local-First Media & Source Lookup (6 Steps, Zero Network Calls)
# ------------------------------------------------------------------------------
def _load_samples_manifests() -> List[Dict[str, Any]]:
    meta_dir = SAMPLES_DIR / "metadata"
    if not meta_dir.is_dir():
        return []
    entries: List[Dict[str, Any]] = []
    for f in sorted(meta_dir.iterdir()):
        if not f.is_file():
            continue
        try:
            if f.suffix.lower() == ".json":
                raw = json.loads(f.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    entries.extend(x for x in raw if isinstance(x, dict))
                elif isinstance(raw, dict):
                    if isinstance(raw.get("items"), list):
                        entries.extend(x for x in raw["items"] if isinstance(x, dict))
                    else:
                        entries.append(raw)
            elif f.suffix.lower() == ".csv":
                with f.open("r", encoding="utf-8", newline="") as fh:
                    entries.extend(dict(r) for r in csv.DictReader(fh))
        except Exception as e:
            logger.debug(f"Skipping unreadable metadata manifest {f}: {e}")
    return entries


def _find_source_video(
    *,
    clip_id: Optional[str] = None,
    post_id: Optional[str] = None,
    shortcode: Optional[str] = None,
    manifest_entry: Optional[Dict[str, Any]] = None,
    clip_meta: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    # 1. Explicit clip edit.source
    if clip_meta:
        ed_src = (clip_meta.get("edit") or {}).get("source")
        if ed_src and Path(ed_src).is_file():
            return str(Path(ed_src).resolve())
        folder = clip_meta.get("folder")
        if folder:
            full_rec = Path(folder) / "full_recording.mp4"
            if full_rec.is_file():
                return str(full_rec.resolve())

    # 2. storage/edit_sources/{clip_id}.mp4
    if clip_id:
        safe_cid = re.sub(r"[^A-Za-z0-9_-]", "_", clip_id)
        cand = STORAGE_DIR / "edit_sources" / f"{safe_cid}.mp4"
        if cand.is_file():
            return str(cand.resolve())

    # 3. Manifest entry source_video
    sources_dir = SAMPLES_DIR / "sources"
    if manifest_entry and manifest_entry.get("source_video"):
        sv = Path(str(manifest_entry["source_video"]))
        if sv.is_file():
            return str(sv.resolve())
        if sources_dir.is_dir():
            cand = sources_dir / sv.name
            if cand.is_file():
                return str(cand.resolve())

    # 4. samples/sources/ filename match
    if sources_dir.is_dir():
        keys = [k for k in (post_id, shortcode, clip_id) if k]
        for f in sorted(sources_dir.iterdir()):
            if f.is_file() and f.suffix.lower() in _VIDEO_EXTS:
                if any(f.stem == k or k in f.stem for k in keys):
                    return str(f.resolve())
    return None


def resolve_reel_media(
    post_id: str,
    row: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    6-step local-first media lookup (zero network calls).
    Returns (local_file_path, source_video_path, file_origin).
    """
    from core.clip_library import find as find_clip, list_clips
    from core.post_queue import get_state as get_queue_state
    from pipeline.reels_analytics import get_content_analysis
    from pipeline.reels_publisher import _db_path as publish_db_path

    row = row or {}
    url = row.get("url") or row.get("permalink")
    shortcode = _ig_shortcode(url)
    clip_id = row.get("clip_id")

    # Step 1: Existing reels_content_analysis.local_file_path on disk
    existing = get_content_analysis(post_id)
    if existing and existing.get("local_file_path") and Path(existing["local_file_path"]).is_file():
        src = existing.get("source_video_path")
        if src and not Path(src).is_file():
            src = None
        if not src and clip_id:
            src = _find_source_video(clip_id=clip_id, post_id=post_id, shortcode=shortcode, clip_meta=find_clip(clip_id))
        return str(Path(existing["local_file_path"]).resolve()), src, existing.get("file_origin") or "cached_analysis"

    # Step 2: reels_publish.db (publish_log / reel_drafts)
    pub_db = publish_db_path()
    if pub_db.is_file():
        import sqlite3

        conn = sqlite3.connect(str(pub_db))
        conn.row_factory = sqlite3.Row
        try:
            for table in ("publish_log", "reel_drafts"):
                rows_p = conn.execute(f"SELECT clip_id, reel_path, post_id, permalink FROM {table}").fetchall()
                for pr in rows_p:
                    p_match = str(pr["post_id"] or "") == str(post_id)
                    sc_match = bool(shortcode and _ig_shortcode(pr["permalink"]) == shortcode)
                    if p_match or sc_match:
                        cid = clip_id or pr["clip_id"]
                        rp = pr["reel_path"]
                        if rp and Path(rp).is_file():
                            cmeta = find_clip(cid) if cid else None
                            src = _find_source_video(clip_id=cid, post_id=post_id, shortcode=shortcode, clip_meta=cmeta)
                            return str(Path(rp).resolve()), src, "publish_log"
                        if cid:
                            cmeta = find_clip(cid)
                            if cmeta and cmeta.get("file_path") and Path(cmeta["file_path"]).is_file():
                                src = _find_source_video(clip_id=cid, post_id=post_id, shortcode=shortcode, clip_meta=cmeta)
                                return str(Path(cmeta["file_path"]).resolve()), src, "publish_log"
        except Exception as e:
            logger.debug(f"Publish DB lookup failed for {post_id}: {e}")
        finally:
            conn.close()

    # Step 3: post_queue.json -> clip_library.find(clip_id)
    try:
        q_items = get_queue_state().get("items") or []
        for qi in q_items:
            for res in (qi.get("results") or {}).values():
                if not isinstance(res, dict):
                    continue
                if str(res.get("post_id") or "") == str(post_id) or (
                    shortcode and _ig_shortcode(res.get("url")) == shortcode
                ):
                    cid = clip_id or qi.get("clip_id")
                    if cid:
                        cmeta = find_clip(cid)
                        if cmeta and cmeta.get("file_path") and Path(cmeta["file_path"]).is_file():
                            src = _find_source_video(clip_id=cid, post_id=post_id, shortcode=shortcode, clip_meta=cmeta)
                            return str(Path(cmeta["file_path"]).resolve()), src, "post_queue"
    except Exception as e:
        logger.debug(f"post_queue lookup failed for {post_id}: {e}")

    # Step 4: samples/metadata/ manifests -> samples/exports/
    manifests = _load_samples_manifests()
    exports_dir = SAMPLES_DIR / "exports"
    for entry in manifests:
        m_pid = str(entry.get("post_id") or "").strip()
        m_sc = str(entry.get("shortcode") or _ig_shortcode(entry.get("url") or entry.get("permalink")) or "").strip()
        m_cid = str(entry.get("clip_id") or "").strip()
        if (m_pid and m_pid == str(post_id)) or (shortcode and m_sc == shortcode) or (clip_id and m_cid == str(clip_id)):
            fname = entry.get("file") or entry.get("filename") or entry.get("export_file") or entry.get("file_path")
            if fname:
                fp = Path(str(fname))
                cand = fp if fp.is_file() else (exports_dir / fp.name)
                if cand.is_file():
                    src = _find_source_video(
                        clip_id=clip_id or m_cid or None,
                        post_id=post_id,
                        shortcode=shortcode,
                        manifest_entry=entry,
                    )
                    return str(cand.resolve()), src, "samples_metadata"

    # Step 5: samples/exports/ filename match on post_id, shortcode, or clip_id
    if exports_dir.is_dir():
        keys = [k for k in (post_id, shortcode, clip_id) if k]
        for f in sorted(exports_dir.iterdir()):
            if f.is_file() and f.suffix.lower() in _VIDEO_EXTS:
                if any(f.stem == k or f.stem.startswith(f"{k}_") or f.stem.startswith(f"{k}-") for k in keys):
                    src = _find_source_video(clip_id=clip_id, post_id=post_id, shortcode=shortcode)
                    return str(f.resolve()), src, "samples_exports"

    # Step 6: Clips/ or backend/storage/output/
    if clip_id:
        cmeta = find_clip(clip_id)
        if cmeta and cmeta.get("file_path") and Path(cmeta["file_path"]).is_file():
            src = _find_source_video(clip_id=clip_id, post_id=post_id, shortcode=shortcode, clip_meta=cmeta)
            return str(Path(cmeta["file_path"]).resolve()), src, "clips_library"
    for cmeta in list_clips():
        if str(cmeta.get("post_id") or "") == str(post_id) or (
            shortcode and _ig_shortcode(cmeta.get("permalink")) == shortcode
        ):
            fp = cmeta.get("file_path")
            if fp and Path(fp).is_file():
                src = _find_source_video(clip_id=cmeta.get("id"), post_id=post_id, shortcode=shortcode, clip_meta=cmeta)
                return str(Path(fp).resolve()), src, "clips_library"

    if OUTPUT_DIR.is_dir():
        keys = [k for k in (clip_id, post_id, shortcode) if k]
        for k in keys:
            for mp4 in OUTPUT_DIR.glob(f"*{k}*/*.mp4"):
                if mp4.is_file():
                    return str(mp4.resolve()), None, "storage_output"

    # Check already downloaded official cache file on disk
    if _is_valid_post_id(post_id):
        cached_mp4 = _cache_media_dir() / f"{post_id}.mp4"
        if cached_mp4.is_file():
            src = _find_source_video(clip_id=clip_id, post_id=post_id, shortcode=shortcode)
            return str(cached_mp4.resolve()), src, "ig_api_cache"

    return None, None, None


# ------------------------------------------------------------------------------
# Official-API-Only Missing Reel Download (Own Verified Account Only)
# ------------------------------------------------------------------------------
def download_own_reel_media(
    post_id: str,
    *,
    account_id: Optional[str] = None,
) -> Path:
    """
    Downloads a posted Reel via official Instagram Graph API ONLY when:
    - post_id matches ^[A-Za-z0-9_-]+$
    - post_id belongs to the user's own connected Instagram account
    - IG_GRAPH_HOST is in ALLOWED_IG_GRAPH_HOSTS
    - Returned media_url starts with https://
    Writes atomically via .part file to backend/storage/cache/reels_media/{post_id}.mp4.
    """
    if not _is_valid_post_id(post_id):
        raise ValueError(f"Invalid Instagram post_id format: {post_id!r}")

    from pipeline import social_post as sp

    accounts = sp.list_accounts("instagram")
    if not accounts:
        raise RuntimeError("Instagram is not connected; cannot download missing reel.")

    selected_acc: Optional[Dict[str, Any]] = None
    if account_id:
        selected_acc = next(
            (a for a in accounts if str(a.get("id")) == str(account_id) or str(a.get("user_id")) == str(account_id)),
            None,
        )
        if selected_acc is None:
            raise PermissionError(
                f"Refused download: reel {post_id} belongs to account {account_id}, which is not a connected Instagram account."
            )
    else:
        selected_acc = accounts[0]

    # Resolve full credential record (includes .env resolution if needed)
    try:
        ig = sp._instagram_account(selected_acc.get("id"))
    except Exception:
        ig = selected_acc

    token = (ig.get("access_token") or "").strip()
    uid = str(ig.get("user_id") or "").strip()
    uname = str(ig.get("name") or "").strip().lstrip("@").lower()
    if not token or not uid:
        raise RuntimeError("Connected Instagram account is missing access_token or user_id.")

    host = get_ig_graph_host(ig.get("host"))
    ver = get_ig_graph_version()
    base = f"https://{host}/{ver}"

    # Verify own-account ownership via Graph API media query + /{uid}/media fallback
    try:
        r_meta = httpx.get(
            f"{base}/{post_id}",
            params={"fields": "id,media_url,username,owner", "access_token": token},
            timeout=25,
        )
    except Exception as e:
        raise RuntimeError(f"Instagram Graph API request failed: {redact_secrets(str(e))}") from e

    if r_meta.status_code != 200:
        raise RuntimeError(
            f"Instagram Graph API refused media lookup for {post_id} (HTTP {r_meta.status_code}): "
            f"{redact_secrets(r_meta.text[:250])}"
        )

    payload = r_meta.json()
    owner_id = str(((payload.get("owner") or {}).get("id")) or "").strip()
    resp_user = str(payload.get("username") or "").strip().lstrip("@").lower()

    verified_owner = False
    if owner_id:
        if owner_id != uid:
            raise PermissionError(f"Refused download: reel {post_id} owner ({owner_id}) does not match connected account ({uid}).")
        verified_owner = True
    if resp_user:
        if uname and uname != "instagram (.env)" and resp_user != uname:
            raise PermissionError(f"Refused download: reel {post_id} username (@{resp_user}) does not match connected account (@{uname}).")
        if uname and resp_user == uname:
            verified_owner = True

    if not verified_owner:
        # Confirm post_id appears in /{uid}/media for the connected account
        try:
            r_list = httpx.get(
                f"{base}/{uid}/media",
                params={"fields": "id", "limit": 100, "access_token": token},
                timeout=25,
            )
            if r_list.status_code == 200:
                owned_ids = {str(item.get("id")) for item in (r_list.json().get("data") or []) if item.get("id")}
                if str(post_id) in owned_ids:
                    verified_owner = True
        except Exception as e:
            logger.debug(f"/{uid}/media ownership check failed: {redact_secrets(str(e))}")

    if not verified_owner:
        raise PermissionError(
            f"Refused download: could not verify that reel {post_id} belongs to your connected Instagram account ({uid})."
        )

    media_url = str(payload.get("media_url") or "").strip()
    if not media_url.startswith("https://"):
        raise ValueError(f"Refused download: Graph API returned invalid or missing https media_url for {post_id}.")

    dest = _cache_media_dir() / f"{post_id}.mp4"
    part = dest.with_suffix(".mp4.part")
    try:
        with httpx.Client(timeout=httpx.Timeout(60, read=180), follow_redirects=True) as client:
            with client.stream("GET", media_url) as stream:
                if stream.status_code != 200:
                    raise RuntimeError(
                        f"Media download failed for {post_id} (HTTP {stream.status_code})."
                    )
                with part.open("wb") as out:
                    for chunk in stream.iter_bytes(chunk_size=1 << 16):
                        if chunk:
                            out.write(chunk)
        if not part.exists() or part.stat().st_size == 0:
            raise RuntimeError(f"Downloaded media file was empty for {post_id}.")
        part.replace(dest)
        return dest
    except Exception as e:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"Failed downloading reel {post_id}: {redact_secrets(str(e))}") from e


# ------------------------------------------------------------------------------
# Batch Runner (Synced Reels + Unlinked samples/exports/ Files)
# ------------------------------------------------------------------------------
def _discover_unlinked_sample_exports(
    known_rows: Sequence[Dict[str, Any]],
    resolved_paths: set[str],
) -> List[Dict[str, Any]]:
    """Finds .mp4 files in samples/exports/ not already linked to a synced reels_metrics row."""
    exports_dir = SAMPLES_DIR / "exports"
    if not exports_dir.is_dir():
        return []
    manifests = _load_samples_manifests()
    known_ids = {str(r["post_id"]) for r in known_rows if r.get("post_id")}
    out: List[Dict[str, Any]] = []
    for f in sorted(exports_dir.iterdir()):
        if not f.is_file() or f.suffix.lower() not in _VIDEO_EXTS:
            continue
        resolved_str = str(f.resolve())
        if resolved_str in resolved_paths:
            continue
        matched_entry = next(
            (
                e
                for e in manifests
                if Path(str(e.get("file") or e.get("filename") or e.get("export_file") or "")).name == f.name
            ),
            None,
        )
        pid = str((matched_entry or {}).get("post_id") or "").strip() or f"sample:{f.stem}"
        if pid in known_ids:
            continue
        src = _find_source_video(
            clip_id=(matched_entry or {}).get("clip_id"),
            post_id=pid,
            shortcode=(matched_entry or {}).get("shortcode"),
            manifest_entry=matched_entry,
        )
        out.append(
            {
                "post_id": pid,
                "clip_id": (matched_entry or {}).get("clip_id"),
                "local_file_path": resolved_str,
                "source_video_path": src,
                "file_origin": "samples_exports",
            }
        )
    return out


def run_analysis(
    *,
    post_ids: Optional[Sequence[str]] = None,
    download_missing: bool = False,
    force: bool = False,
    model_size: str = "base",
) -> Dict[str, Any]:
    """
    Runs local FFmpeg + Whisper content analysis on posted reels and/or samples/exports/ files.
    Persists each reel incrementally to SQLite and returns summary + feature_insights.
    """
    ensure_samples_dirs()
    from pipeline.reels_analytics import (
        generate_report,
        get_content_analysis,
        load_saved_reels,
        save_content_analysis,
    )

    saved_rows = load_saved_reels()
    filter_ids = {str(pid) for pid in post_ids} if post_ids else None

    targets: List[Dict[str, Any]] = []
    resolved_export_paths: set[str] = set()

    for r in saved_rows:
        pid = str(r["post_id"])
        local_path, src_path, origin = resolve_reel_media(pid, r)
        if local_path:
            resolved_export_paths.add(str(Path(local_path).resolve()))
        if filter_ids is not None and pid not in filter_ids:
            continue
        targets.append(
            {
                "post_id": pid,
                "clip_id": r.get("clip_id"),
                "account_id": r.get("account_id"),
                "local_file_path": local_path,
                "source_video_path": src_path,
                "file_origin": origin,
            }
        )

    unlinked = _discover_unlinked_sample_exports(saved_rows, resolved_export_paths)
    for u in unlinked:
        if filter_ids is not None and u["post_id"] not in filter_ids and Path(u["local_file_path"]).stem not in filter_ids:
            continue
        targets.append(u)

    analyzed = 0
    skipped = 0
    downloaded = 0
    failed = 0
    missing_media = 0
    results: List[Dict[str, Any]] = []

    for tgt in targets:
        pid = tgt["post_id"]
        local_path = tgt.get("local_file_path")
        src_path = tgt.get("source_video_path")
        origin = tgt.get("file_origin")

        if not local_path and download_missing and not pid.startswith("sample:"):
            try:
                dl = download_own_reel_media(pid, account_id=tgt.get("account_id"))
                local_path = str(dl.resolve())
                origin = "ig_api_download"
                downloaded += 1
            except Exception as e:
                err_msg = redact_secrets(str(e))
                rec = save_content_analysis(
                    {
                        "post_id": pid,
                        "clip_id": tgt.get("clip_id"),
                        "local_file_path": None,
                        "source_video_path": src_path,
                        "file_origin": "missing",
                        "analyzed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        "error": err_msg,
                    }
                )
                failed += 1
                results.append(rec)
                continue

        if not local_path or not Path(local_path).is_file():
            missing_media += 1
            continue

        if not force:
            prev = get_content_analysis(pid)
            if (
                prev
                and not prev.get("error")
                and prev.get("analyzed_at")
                and prev.get("local_file_path") == local_path
            ):
                skipped += 1
                results.append(prev)
                continue

        try:
            feats = analyze_video_file(
                local_path,
                model_size=model_size,
                local_files_only=True,
            )
            rec = save_content_analysis(
                {
                    "post_id": pid,
                    "clip_id": tgt.get("clip_id"),
                    "local_file_path": local_path,
                    "source_video_path": src_path,
                    "file_origin": origin or "local",
                    **feats,
                    "analyzed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "error": None,
                }
            )
            analyzed += 1
            results.append(rec)
        except Exception as e:
            err_msg = redact_secrets(str(e))
            logger.warning(f"Local reel analysis failed for {pid}: {err_msg}")
            rec = save_content_analysis(
                {
                    "post_id": pid,
                    "clip_id": tgt.get("clip_id"),
                    "local_file_path": local_path,
                    "source_video_path": src_path,
                    "file_origin": origin or "local",
                    "analyzed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "error": err_msg,
                }
            )
            failed += 1
            results.append(rec)

    report = generate_report()
    return {
        "total_targets": len(targets),
        "analyzed": analyzed,
        "skipped": skipped,
        "downloaded": downloaded,
        "failed": failed,
        "missing_media": missing_media,
        "results": results,
        "feature_insights": report.get("feature_insights"),
    }
