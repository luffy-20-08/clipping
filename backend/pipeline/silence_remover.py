"""
Silence & Filler Word Trimming Module for AutoShorts.

1. Identifies audio silence gaps longer than 0.8 seconds using pydub.silence.
2. Identifies isolated 'um', 'uh', 'ah', 'er', 'hmm' filler words from Whisper timestamps.
3. Generates high-speed FFmpeg select/aselect filter commands to cut out dead air in a single pass.
4. Remaps Whisper word timestamps so burned-in subtitles stay frame-perfect in sync.
"""

import logging
import subprocess
import shutil
from pathlib import Path
from typing import List, Tuple, Dict, Any, Optional

# Share of a clip silence removal may cut at most (see apply_silence_trimming).
MAX_TRIM_SHARE = 0.30

logger = logging.getLogger("autoshorts.silence_remover")

FILLER_WORDS = {
    "um", "uh", "ah", "er", "umm", "uhh", "ahh", "hmm", "hm",
    "uh-huh", "mhm", "like", "you know"
}


def detect_silence_intervals(
    wav_path: str,
    min_silence_len_ms: int = 800,
    silence_thresh_db: float = -38.0,
) -> List[Tuple[float, float]]:
    """
    Detects silent gaps longer than min_silence_len_ms (default 0.8s) using pydub.
    Returns list of (start_sec, end_sec) for dead air intervals.
    """
    try:
        from pydub import AudioSegment
        from pydub.silence import detect_silence

        sound = AudioSegment.from_file(wav_path)
        # Adjust threshold relative to sound dBFS if needed
        thresh = min(silence_thresh_db, sound.dBFS - 12.0)
        silent_ms_ranges = detect_silence(sound, min_silence_len=min_silence_len_ms, silence_thresh=thresh)

        silent_sec_ranges: List[Tuple[float, float]] = []
        for start_ms, end_ms in silent_ms_ranges:
            start_sec = start_ms / 1000.0
            end_sec = end_ms / 1000.0
            # Leave a small 0.10s natural breathing cushion on each side
            padded_start = start_sec + 0.10
            padded_end = end_sec - 0.10
            if padded_end - padded_start >= 0.5:
                silent_sec_ranges.append((round(padded_start, 2), round(padded_end, 2)))

        logger.info(f"Detected {len(silent_sec_ranges)} silence gaps (>0.8s) in {Path(wav_path).name}")
        return silent_sec_ranges

    except Exception as e:
        logger.warning(f"pydub silence detection error: {e}")
        return []


def detect_filler_word_intervals(
    words: List[Dict[str, Any]],
    min_filler_duration: float = 0.20,
) -> List[Tuple[float, float]]:
    """
    Finds isolated 'um', 'uh', 'ah', 'er' filler words from Whisper word timestamps.
    Returns list of (start_sec, end_sec) to remove.
    """
    filler_ranges: List[Tuple[float, float]] = []

    for i, w in enumerate(words):
        clean_w = str(w.get("word", "")).strip().lower().strip(".,?!:;\"'")
        w_start = float(w.get("start", 0.0))
        w_end = float(w.get("end", 0.0))
        dur = w_end - w_start

        if clean_w in FILLER_WORDS and dur >= min_filler_duration:
            # Check if isolated (gap before or after)
            is_isolated = False
            if i > 0:
                prev_end = float(words[i - 1].get("end", 0.0))
                if w_start - prev_end >= 0.15:
                    is_isolated = True
            else:
                is_isolated = True

            if i < len(words) - 1:
                next_start = float(words[i + 1].get("start", 0.0))
                if next_start - w_end >= 0.15:
                    is_isolated = True
            else:
                is_isolated = True

            if is_isolated:
                filler_ranges.append((round(w_start, 2), round(w_end, 2)))

    logger.info(f"Detected {len(filler_ranges)} isolated filler words ('um', 'uh', 'ah').")
    return filler_ranges


def compute_keep_intervals(
    total_duration: float,
    cut_intervals: List[Tuple[float, float]],
    min_keep_duration: float = 0.25,
) -> List[Tuple[float, float]]:
    """
    Merges cut intervals and inverts them to compute the active content segments to keep.
    """
    if not cut_intervals:
        return [(0.0, total_duration)]

    # 1. Sort and merge overlapping or adjacent cut intervals
    cut_intervals.sort(key=lambda x: x[0])
    merged_cuts: List[Tuple[float, float]] = []

    for start, end in cut_intervals:
        start = max(0.0, min(total_duration, start))
        end = max(0.0, min(total_duration, end))
        if end <= start:
            continue

        if not merged_cuts:
            merged_cuts.append((start, end))
        else:
            prev_start, prev_end = merged_cuts[-1]
            if start <= prev_end + 0.10:  # merge close cuts
                merged_cuts[-1] = (prev_start, max(prev_end, end))
            else:
                merged_cuts.append((start, end))

    # 2. Invert cuts to get keep intervals
    keep_intervals: List[Tuple[float, float]] = []
    current_pos = 0.0

    for cut_start, cut_end in merged_cuts:
        if cut_start - current_pos >= min_keep_duration:
            keep_intervals.append((round(current_pos, 2), round(cut_start, 2)))
        current_pos = cut_end

    if total_duration - current_pos >= min_keep_duration:
        keep_intervals.append((round(current_pos, 2), round(total_duration, 2)))

    if not keep_intervals:
        return [(0.0, total_duration)]

    return keep_intervals


def remap_words_timestamps(
    words: List[Dict[str, Any]],
    keep_intervals: List[Tuple[float, float]],
) -> List[Dict[str, Any]]:
    """
    Remaps Whisper word timestamps according to the keep intervals so that subtitles
    remain 100% synchronized after silence and filler words are trimmed.
    """
    remapped_words: List[Dict[str, Any]] = []

    for w in words:
        w_start = float(w.get("start", 0.0))
        w_end = float(w.get("end", 0.0))
        w_mid = (w_start + w_end) / 2.0

        # Check which keep interval contains this word
        accumulated_time = 0.0
        word_kept = False

        for k_start, k_end in keep_intervals:
            k_dur = k_end - k_start
            if k_start <= w_mid <= k_end:
                new_start = accumulated_time + max(0.0, w_start - k_start)
                new_end = accumulated_time + min(k_dur, w_end - k_start)
                remapped_words.append({
                    **w,  # keep extra tags (speaker, hook anchor)
                    "word": w.get("word", ""),
                    "start": round(new_start, 2),
                    "end": round(max(new_start + 0.08, new_end), 2),
                })
                word_kept = True
                break
            accumulated_time += k_dur

        if not word_kept:
            # Word fell completely into a trimmed cut (e.g. an 'um' or dead air); drop it
            continue

    return remapped_words


def apply_silence_trimming(
    video_path: str,
    wav_path: str,
    output_trimmed_video: str,
    whisper_words: List[Dict[str, Any]],
    total_duration: float,
    cut_points_out: Optional[List[float]] = None,
) -> Tuple[str, List[Dict[str, Any]], float]:
    """
    Full silence and filler trimming pipeline.

    video_path and wav_path must be the clip itself (starting at 0), not the full source.
    If cut_points_out is given, it is filled with the output-timeline times where two kept
    segments are joined (used for "Cut Sound FX").
    
    1. Detects silence gaps >0.8s
    2. Detects filler words ('um', 'uh', 'ah')
    3. Runs single-pass FFmpeg select/aselect filter
    4. Remaps subtitle word timestamps
    
    Returns:
        (trimmed_video_path, remapped_words, new_duration)
    """
    ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
    out_file = Path(output_trimmed_video).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)

    # 1. Detect silence & fillers
    silence_cuts = detect_silence_intervals(wav_path, min_silence_len_ms=800, silence_thresh_db=-36.0)
    filler_cuts = detect_filler_word_intervals(whisper_words)
    all_cuts = silence_cuts + filler_cuts

    # Never trim more than 30% of a clip, longest gaps first. On streams with quiet stretches
    # (random-chat calls, music, gameplay ambience) "silence" can be most of the clip: trimming it
    # all left 27 jump cuts in a 28 s clip, which looks broken.
    max_trim = total_duration * MAX_TRIM_SHARE
    kept_cuts, trimmed = [], 0.0
    for c in sorted(all_cuts, key=lambda c: c[1] - c[0], reverse=True):
        if trimmed + (c[1] - c[0]) > max_trim:
            continue
        kept_cuts.append(c)
        trimmed += c[1] - c[0]
    if len(kept_cuts) < len(all_cuts):
        logger.info(f"Trimming capped at {MAX_TRIM_SHARE:.0%} of the clip: keeping the {len(kept_cuts)} longest "
                    f"of {len(all_cuts)} silent gaps.")
    all_cuts = sorted(kept_cuts)

    total_cut_duration = sum(end - start for start, end in all_cuts)
    logger.info(f"Total dead air & filler duration to trim: {total_cut_duration:.2f}s across {len(all_cuts)} segments.")

    # If cuts are minimal (<0.9s), skip re-encoding to save processing time
    if total_cut_duration < 0.9 or not all_cuts:
        logger.info("Silence duration is minimal (<0.9s). Skipping trimming.")
        return str(video_path), whisper_words, total_duration

    # 2. Invert to keep intervals
    keep_intervals = compute_keep_intervals(total_duration, all_cuts)
    new_duration = sum(k_end - k_start for k_start, k_end in keep_intervals)
    logger.info(f"Trimming video from {total_duration:.1f}s down to {new_duration:.1f}s ({len(keep_intervals)} keep segments).")
    if cut_points_out is not None:
        acc = 0.0
        for k_start, k_end in keep_intervals[:-1]:
            acc += k_end - k_start
            cut_points_out.append(round(acc, 3))

    # 3. Construct FFmpeg select / aselect expression
    # select='between(t,0,5.2)+between(t,6.1,14.8)',setpts=N/FRAME_RATE/TB
    select_parts = [f"between(t,{k_start},{k_end})" for k_start, k_end in keep_intervals]
    select_expr = "+".join(select_parts)

    timeout = max(180, int(total_duration * 3))

    # Encoder choice: hardware acceleration via h264_nvenc when available, fallback to libx264
    from pipeline.video_processor import get_best_video_encoder
    codec, encoder_args = get_best_video_encoder()

    cmd = [
        ffmpeg_bin, "-y",
        "-i", str(video_path),
        "-vf", f"select='{select_expr}',setpts=N/FRAME_RATE/TB",
        "-af", f"aselect='{select_expr}',asetpts=N/SR/TB",
        "-c:v", codec,
        *encoder_args,
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(out_file),
    ]

    try:
        logger.info(
            f"Executing silence trimming with {codec} (timeout={timeout}s, clip_duration={total_duration:.1f}s)..."
        )
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if res.returncode != 0 and codec == "h264_nvenc":
            logger.warning(
                f"NVENC silence trimming failed (code {res.returncode}: {res.stderr[-200:].strip() if res.stderr else ''}). "
                "Retrying with libx264 CPU fallback..."
            )
            fallback_cmd = [
                ffmpeg_bin, "-y",
                "-i", str(video_path),
                "-vf", f"select='{select_expr}',setpts=N/FRAME_RATE/TB",
                "-af", f"aselect='{select_expr}',asetpts=N/SR/TB",
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "20",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-b:a", "192k",
                "-movflags", "+faststart",
                str(out_file),
            ]
            res = subprocess.run(fallback_cmd, capture_output=True, text=True, timeout=timeout)

        if res.returncode == 0 and out_file.exists() and out_file.stat().st_size > 0:
            logger.info(f"Silence trimming successful: {out_file.name} ({out_file.stat().st_size / (1024*1024):.2f} MB)")
            # 4. Remap word timestamps
            remapped_words = remap_words_timestamps(whisper_words, keep_intervals)
            return str(out_file), remapped_words, new_duration
        else:
            err_msg = res.stderr[-200:].strip() if res.stderr else "Unknown error"
            logger.warning(f"FFmpeg silence trimming failed with code {res.returncode}: {err_msg}. Silence trimming was skipped for this clip.")
            raise RuntimeError(f"FFmpeg silence trimming failed (code {res.returncode}): {err_msg}")
    except subprocess.TimeoutExpired:
        logger.warning(
            f"Silence trimming subprocess timed out after {timeout}s for {Path(video_path).name}. "
            "Silence trimming was skipped for this clip."
        )
        raise RuntimeError(f"Silence trimming timed out after {timeout}s")
    except Exception as e:
        logger.warning(
            f"Error during silence trimming execution ({type(e).__name__}: {e}). "
            "Silence trimming was skipped for this clip."
        )
        raise
