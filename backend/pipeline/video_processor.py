"""
Video Processor module for AutoShorts pipeline.
Executes FFmpeg template rendering (Auto Crop, Blurred Background, Split Screen)
with strict NVIDIA NVENC hardware acceleration (h264_nvenc -preset p4),
fast seeking (-ss and -to before -i), SubStation Alpha subtitle burning,
and Active Speaker Face Tracking using OpenCV.
Fully asynchronous execution via asyncio.create_subprocess_exec.
"""

import os
import sys
import json
import asyncio
import subprocess
import logging
from pathlib import Path
from typing import Optional, Dict, Any, Tuple, List

from pipeline.face_tracker import face_tracker
from pipeline.template_registry import (
    build_composite_filtergraph,
    TEMPLATE_REGISTRY,
    resolve_effective_template,
)

logger = logging.getLogger("autoshorts.video_processor")

# Cached encoder result
_CACHED_ENCODER: Optional[Tuple[str, List[str]]] = None


def escape_ffmpeg_filter_path(path_str: str) -> str:
    """
    Escapes a file path for safe usage inside FFmpeg filter complex on Windows and Linux.
    Replaces backslashes with forward slashes and escapes colons.
    """
    posix_path = Path(path_str).resolve().as_posix()
    escaped = posix_path.replace(":", r"\:")
    return escaped


def get_video_dimensions(video_path: str) -> Tuple[int, int, float]:
    """
    Probes video dimensions (width, height) and duration using ffprobe.
    Returns (width, height, duration).
    """
    p = Path(video_path).resolve()
    if not p.exists():
        return 0, 0, 0.0

    cmd = [
        "ffprobe",
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,duration:format=duration",
        "-of", "json",
        str(p),
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=15)
        if res.returncode == 0:
            data = json.loads(res.stdout)
            streams = data.get("streams", [])
            w = int(streams[0].get("width", 0)) if streams else 0
            h = int(streams[0].get("height", 0)) if streams else 0
            dur = 0.0
            if streams and streams[0].get("duration"):
                try:
                    dur = float(streams[0]["duration"])
                except Exception:
                    pass
            if dur == 0.0 and data.get("format", {}).get("duration"):
                try:
                    dur = float(data["format"]["duration"])
                except Exception:
                    pass
            return w, h, dur
    except Exception as e:
        logger.warning(f"Failed to probe video dimensions for {video_path}: {e}")
    return 0, 0, 0.0


def verify_rendered_video(video_path: str) -> Dict[str, Any]:
    """
    Runs ffprobe on the rendered video and logs width, height, fps, bitrate.
    Strictly verifies that output resolution is 1080x1920.
    Fails the job with a clear error if not 1080x1920.
    """
    p = Path(video_path).resolve()
    if not p.exists() or p.stat().st_size == 0:
        raise RuntimeError(f"Rendered video does not exist or is empty: {video_path}")

    cmd = [
        "ffprobe",
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate,bit_rate:format=bit_rate",
        "-of", "json",
        str(p)
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=15)
        if res.returncode != 0:
            raise RuntimeError(f"ffprobe verification failed for {p.name}: {res.stderr.strip()}")
        data = json.loads(res.stdout)
    except Exception as e:
        logger.error(f"Error running ffprobe on {video_path}: {e}")
        raise RuntimeError(f"Failed to probe rendered video {p.name}: {e}")

    streams = data.get("streams", [])
    if not streams:
        raise RuntimeError(f"No video stream found in rendered output: {p.name}")

    vstream = streams[0]
    width = int(vstream.get("width", 0))
    height = int(vstream.get("height", 0))

    # FPS calculation
    fps = 30.0
    fps_str = vstream.get("r_frame_rate") or vstream.get("avg_frame_rate") or "30/1"
    if "/" in fps_str:
        parts = fps_str.split("/")
        den_f = float(parts[1]) if len(parts) > 1 and float(parts[1]) != 0 else 1.0
        fps = round(float(parts[0]) / den_f, 2)
    else:
        try:
            fps = round(float(fps_str), 2)
        except Exception:
            fps = 30.0

    # Bitrate calculation
    bitrate = vstream.get("bit_rate") or data.get("format", {}).get("bit_rate") or 0
    try:
        bitrate_int = int(bitrate)
        bitrate_kbps = f"{bitrate_int // 1000} kbps"
    except Exception:
        bitrate_kbps = "unknown"

    logger.info(
        f"Output verification for {p.name}: resolution={width}x{height}, fps={fps}, bitrate={bitrate_kbps}"
    )

    if width != 1080 or height != 1920:
        raise RuntimeError(
            f"Rendered video dimension mismatch: expected strictly 1080x1920 (9:16 vertical), but got {width}x{height} for {p.name}"
        )

    return {
        "width": width,
        "height": height,
        "fps": fps,
        "bitrate": bitrate_kbps,
    }


def get_best_video_encoder() -> Tuple[str, List[str]]:
    """
    Strictly probes and enforces NVIDIA NVENC (h264_nvenc -preset p5 -cq 19 -b:v 0 -maxrate 12M -bufsize 24M)
    hardware acceleration with libx264 (-crf 18 -preset medium) fallback.
    """
    global _CACHED_ENCODER
    if _CACHED_ENCODER is not None:
        return _CACHED_ENCODER

    # Probe 1080x1920 (valid dimensions for NVENC)
    test_cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=0.1",
        "-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19", "-b:v", "0", "-maxrate", "12M", "-bufsize", "24M",
        "-f", "null", "-"
    ]
    try:
        res = subprocess.run(
            test_cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
        )
        if res.returncode == 0:
            logger.info("Hardware acceleration verified: strictly using h264_nvenc with preset p5 on NVIDIA GPU")
            _CACHED_ENCODER = (
                "h264_nvenc",
                ["-preset", "p5", "-cq", "19", "-b:v", "0", "-maxrate", "12M", "-bufsize", "24M"],
            )
            return _CACHED_ENCODER
        else:
            logger.warning(f"NVENC probe failed (code {res.returncode}): {res.stderr[:120]}")
    except Exception as e:
        logger.debug(f"NVENC probe exception: {e}")

    logger.warning("NVIDIA NVENC unavailable. Falling back to CPU libx264 (-crf 18 -preset medium)")
    _CACHED_ENCODER = ("libx264", ["-preset", "medium", "-crf", "18"])
    return _CACHED_ENCODER


def _has_audio(path: str) -> bool:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=20).stdout
        return bool(out.strip())
    except Exception:
        return False


def _with_audio_options(filtergraph: str, video_path: str, duration: float, opts: dict) -> Tuple[str, str]:
    """
    Appends the audio graph for Background Music / Cut Sound FX / Profanity Censor when any is on.
    Returns (filtergraph, audio map target): "[outa]" with options, else the untouched "0:a?".
    """
    from pipeline.audio_fx import build_audio_graph
    audio_graph = build_audio_graph(
        duration,
        bg_music=bool(opts.get("bg_music")),
        bg_music_path=opts.get("bg_music_path"),
        sfx_cuts=bool(opts.get("sfx_cuts")),
        cut_points=opts.get("cut_points") or (),
        profanity_intervals=opts.get("profanity_intervals") or (),
        music_file=opts.get("music_file"),
        sfx_events=opts.get("sfx_events"),
        music_volume=float(opts.get("music_volume") if opts.get("music_volume") is not None else 0.25),
    )
    if not audio_graph:
        return filtergraph, "0:a?"
    if not _has_audio(video_path):
        logger.warning("Source has no audio track; skipping music / sound FX / bleep.")
        return filtergraph, "0:a?"
    return f"{filtergraph};{audio_graph}", "[outa]"


def build_filter_graph(
    template: str,
    subtitle_ass_path: Optional[str] = None,
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    enable_face_tracking: bool = True,
    **kwargs,
) -> str:
    """
    Builds the FFmpeg complex filtergraph using the registry-based visual template engine.
    Guarantees strict 1080x1920 [outv] output.
    """
    return build_composite_filtergraph(
        template=template,
        subtitle_ass_path=subtitle_ass_path,
        video_path=video_path,
        start_time=start_time,
        duration=duration,
        enable_face_tracking=enable_face_tracking,
        **kwargs,
    )


async def render_short(
    video_path: str,
    start_time: float,
    duration: float,
    template: str = "auto_crop",
    subtitle_ass_path: Optional[str] = None,
    output_path: Optional[str] = None,
    enable_face_tracking: bool = True,
    **kwargs,
) -> str:
    """
    Asynchronously renders a vertical 9:16 short MP4 clip using FFmpeg filter complex,
    fast seeking (-ss and -to placed strictly before -i), and NVIDIA NVENC hardware acceleration.
    Uses asyncio.create_subprocess_exec to ensure the main thread is never blocked.
    """
    input_video = Path(video_path).resolve()
    if not input_video.exists():
        raise FileNotFoundError(f"Source video not found: {video_path}")

    if not output_path:
        stem = input_video.stem
        output_path = str(input_video.parent / f"{stem}_short_{int(start_time)}_{template}.mp4")

    out_file = Path(output_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)

    resolved_template = resolve_effective_template(
        template=template,
        video_path=str(input_video),
        start_time=start_time,
        duration=duration,
        enable_face_tracking=enable_face_tracking,
    )

    filtergraph = build_filter_graph(
        template=resolved_template,
        subtitle_ass_path=subtitle_ass_path,
        video_path=str(input_video),
        start_time=start_time,
        duration=duration,
        enable_face_tracking=enable_face_tracking,
        **kwargs,
    )
    filtergraph, audio_map = _with_audio_options(filtergraph, str(input_video), duration, kwargs)
    codec, encoder_args = get_best_video_encoder()

    start_str = f"{start_time:.3f}"
    end_str = f"{(start_time + duration):.3f}"

    # Fast Seek Optimization: -ss and -to placed strictly BEFORE -i
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-ss", start_str,
        "-to", end_str,
        "-i", str(input_video),
        "-filter_complex", filtergraph,
        "-map", "[outv]",
        "-map", audio_map,
        "-c:v", codec,
        *encoder_args,
        "-pix_fmt", "yuv420p",
        "-r", "30",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "48000",
        "-ac", "2",
        "-movflags", "+faststart",
        str(out_file),
    ]

    logger.info(
        f"Rendering short (anti-deadlock async NVENC): {input_video.name} [{start_str}s -> {end_str}s] -> {out_file.name} "
        f"(template={resolved_template}, face_tracking={enable_face_tracking}, codec={codec})"
    )

    try:
        loop = asyncio.get_running_loop()
        # Pipe stdout to DEVNULL to avoid OS pipe buffer deadlocks; drain stderr with strict timeout
        res = await loop.run_in_executor(
            None,
            lambda: subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=300,
            )
        )
        if res.returncode != 0:
            err = res.stderr.decode(errors="replace").strip() if res.stderr else "Unknown FFmpeg error"
            if codec == "h264_nvenc":
                logger.warning(f"NVENC execution failed ({err[-150:]}). Retrying with libx264 fallback...")
                fallback_cmd = [
                    "ffmpeg", "-y",
                    "-hide_banner",
                    "-loglevel", "error",
                    "-ss", start_str,
                    "-to", end_str,
                    "-i", str(input_video),
                    "-filter_complex", filtergraph,
                    "-map", "[outv]", "-map", audio_map,
                    "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                    "-pix_fmt", "yuv420p", "-r", "30",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                    "-movflags", "+faststart",
                    str(out_file),
                ]
                res_fb = await loop.run_in_executor(
                    None,
                    lambda: subprocess.run(
                        fallback_cmd,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        timeout=300,
                    )
                )
                if res_fb.returncode != 0:
                    fb_err = res_fb.stderr.decode(errors="replace").strip() if res_fb.stderr else "Unknown error"
                    raise RuntimeError(f"libx264 fallback also failed: {fb_err}")
            else:
                raise RuntimeError(f"FFmpeg failed to render short: {err}")

    except subprocess.TimeoutExpired:
        logger.error(f"FFmpeg render timed out after 300s for {out_file.name}")
        raise RuntimeError(f"FFmpeg render timed out after 300 seconds for {out_file.name}")
    except Exception as e:
        logger.error(f"Render process error: {e}")
        raise

    if not out_file.exists() or out_file.stat().st_size == 0:
        raise RuntimeError(f"Render output file missing or empty: {out_file}")

    # Verification: ffprobe width, height, fps, bitrate; strictly check 1080x1920
    verify_rendered_video(str(out_file))

    logger.info(f"Successfully rendered and verified: {out_file.name} ({out_file.stat().st_size / 1024 / 1024:.2f} MB)")
    return str(out_file)


def render_short_sync(
    video_path: str,
    start_time: float,
    duration: float,
    template: str = "auto_crop",
    subtitle_ass_path: Optional[str] = None,
    output_path: Optional[str] = None,
    enable_face_tracking: bool = True,
    **kwargs,
) -> str:
    """
    Synchronous rendering directly using subprocess.run with NVENC acceleration.
    """
    input_video = Path(video_path).resolve()
    if not input_video.exists():
        raise FileNotFoundError(f"Source video not found: {video_path}")

    if not output_path:
        stem = input_video.stem
        output_path = str(input_video.parent / f"{stem}_short_{int(start_time)}_{template}.mp4")

    out_file = Path(output_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)

    resolved_template = resolve_effective_template(
        template=template,
        video_path=str(input_video),
        start_time=start_time,
        duration=duration,
        enable_face_tracking=enable_face_tracking,
    )

    filtergraph = build_filter_graph(
        template=resolved_template,
        subtitle_ass_path=subtitle_ass_path,
        video_path=str(input_video),
        start_time=start_time,
        duration=duration,
        enable_face_tracking=enable_face_tracking,
        **kwargs,
    )
    codec, encoder_args = get_best_video_encoder()

    start_str = f"{start_time:.3f}"
    end_str = f"{(start_time + duration):.3f}"

    logger.info(
        f"Rendering short (sync NVENC): {input_video.name} [{start_str}s -> {end_str}s] -> {out_file.name} "
        f"(template={resolved_template}, face_tracking={enable_face_tracking}, codec={codec})"
    )

    cmd = [
        "ffmpeg", "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-ss", start_str,
        "-to", end_str,
        "-i", str(input_video),
        "-filter_complex", filtergraph,
        "-map", "[outv]",
        "-map", "0:a?",
        "-c:v", codec,
        *encoder_args,
        "-pix_fmt", "yuv420p",
        "-r", "30",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "48000",
        "-ac", "2",
        "-movflags", "+faststart",
        str(out_file),
    ]

    try:
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=300)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"FFmpeg sync render timed out after 300 seconds for {out_file.name}")

    if res.returncode != 0:
        err = res.stderr.decode(errors="replace").strip() if res.stderr else "Unknown error"
        if codec == "h264_nvenc":
            fallback_cmd = [
                "ffmpeg", "-y",
                "-hide_banner",
                "-loglevel", "error",
                "-ss", start_str,
                "-to", end_str,
                "-i", str(input_video),
                "-filter_complex", filtergraph,
                "-map", "[outv]", "-map", "0:a?",
                "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                "-pix_fmt", "yuv420p", "-r", "30",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-movflags", "+faststart",
                str(out_file),
            ]
            try:
                res_fb = subprocess.run(fallback_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=300)
            except subprocess.TimeoutExpired:
                raise RuntimeError(f"FFmpeg sync fallback render timed out after 300 seconds for {out_file.name}")
            if res_fb.returncode != 0:
                fb_err = res_fb.stderr.decode(errors="replace").strip() if res_fb.stderr else "Unknown error"
                raise RuntimeError(f"libx264 fallback also failed: {fb_err}")
        else:
            raise RuntimeError(f"FFmpeg failed: {err}")

    # Verification: ffprobe width, height, fps, bitrate; strictly check 1080x1920
    verify_rendered_video(str(out_file))

    return str(out_file)
