"""
Audio Extractor module for AutoShorts pipeline.
Extracts 16kHz mono PCM WAV audio from video files using FFmpeg.
"""

import os
import subprocess
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger("autoshorts.audio_extractor")


def extract_audio(video_path: str, output_wav_path: str) -> str:
    """
    Extracts high-quality 16kHz mono PCM WAV audio from a video file using FFmpeg.

    Args:
        video_path: Absolute or relative path to the input video file.
        output_wav_path: Target path for the output .wav file.

    Returns:
        str: Absolute path of the extracted .wav file.

    Raises:
        FileNotFoundError: If the input video file does not exist.
        RuntimeError: If FFmpeg fails to extract audio.
    """
    input_file = Path(video_path).resolve()
    if not input_file.exists():
        raise FileNotFoundError(f"Input video file not found: {video_path}")

    out_file = Path(output_wav_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)

    # Command: ffmpeg -y -i <video_path> -vn -acodec pcm_s16le -ar 16000 -ac 1 <output_wav_path>
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_file),
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        "16000",
        "-ac",
        "1",
        str(out_file),
    ]

    logger.info(f"Extracting audio from {input_file.name} -> {out_file.name}")
    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
            check=True,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"FFmpeg audio extraction timed out after 120s for {input_file.name}")
    except subprocess.CalledProcessError as e:
        err_msg = e.stderr.strip() if e.stderr else str(e)
        logger.error(f"FFmpeg audio extraction failed: {err_msg}")
        raise RuntimeError(f"FFmpeg failed to extract audio: {err_msg}") from e

    if not out_file.exists() or out_file.stat().st_size == 0:
        raise RuntimeError(f"Audio extraction produced empty or missing file: {out_file}")

    return str(out_file)


def get_media_duration(media_path: str) -> float:
    """
    Gets duration in seconds of an audio or video file using ffprobe.
    """
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(Path(media_path).resolve()),
    ]
    try:
        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            check=True,
            timeout=15,
        )
        return float(res.stdout.strip())
    except Exception as e:
        logger.warning(f"Failed to get duration via ffprobe for {media_path}: {e}")
        return 0.0


# ==============================================================================
# Silence & Filler Word Trimming Integration
# ==============================================================================
from pipeline.silence_remover import (
    detect_silence_intervals,
    detect_filler_word_intervals,
    compute_keep_intervals,
    remap_words_timestamps,
    apply_silence_trimming,
)
