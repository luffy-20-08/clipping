"""
Orchestrator module for AutoShorts pipeline.
Coordinates the end-to-end video processing workflow:
Audio extraction -> Whisper transcription -> Highlight detection -> Subtitle generation -> FFmpeg rendering.
"""

import json
import logging
import os
import time
from pathlib import Path
from typing import Callable, Dict, Any, List, Optional

try:
    from .audio_extractor import extract_audio, get_media_duration
    from .whisper_client import WhisperClient
    from .highlight_detector import find_highlights
    from .subtitle_generator import generate_ass_subtitles
    from .video_processor import render_short_sync as render_short
except (ImportError, ValueError):
    from audio_extractor import extract_audio, get_media_duration
    from whisper_client import WhisperClient
    from highlight_detector import find_highlights
    from subtitle_generator import generate_ass_subtitles
    from video_processor import render_short_sync as render_short

logger = logging.getLogger("autoshorts.orchestrator")


def process_video_job(
    video_path: str,
    output_dir: str,
    clip_count: int = 3,
    target_duration: float = 60.0,
    template: str = "auto_crop",
    subtitle_style: str = "hormozi",
    model_size: str = "base",
    use_ollama: bool = True,
    progress_callback: Optional[Callable[[float, str], None]] = None,
) -> List[Dict[str, Any]]:
    """
    Executes the complete AI video repurposing workflow from long-form video to viral vertical shorts.

    Args:
        video_path: Absolute or relative path to input long-form video.
        output_dir: Base directory where output artifacts (audio, transcripts, subs, clips) are stored.
        clip_count: Number of highlight shorts to generate.
        target_duration: Target duration in seconds for each short (e.g. 30.0 - 60.0).
        template: Visual template ('auto_crop', 'blurred_bg', 'split_screen').
        subtitle_style: Subtitle aesthetic ('hormozi', 'minimalist', 'bold_neon').
        model_size: Whisper model size ('base', 'small', etc.).
        use_ollama: Whether to attempt local Ollama LLM virality analysis.
        progress_callback: Optional callable accepting (progress_percent: float, message: str).

    Returns:
        List of dicts representing generated clips and their metadata.
    """
    def report(progress: float, message: str):
        logger.info(f"[{int(progress * 100)}%] {message}")
        if progress_callback:
            try:
                progress_callback(round(progress, 3), message)
            except Exception as cb_err:
                logger.warning(f"Error in progress callback: {cb_err}")

    input_file = Path(video_path).resolve()
    if not input_file.exists():
        raise FileNotFoundError(f"Input video does not exist: {video_path}")

    base_out = Path(output_dir).resolve()
    audio_dir = base_out / "audio"
    transcripts_dir = base_out / "transcripts"
    subs_dir = base_out / "subtitles"
    clips_dir = base_out / "clips"

    for d in (audio_dir, transcripts_dir, subs_dir, clips_dir):
        d.mkdir(parents=True, exist_ok=True)

    job_start_time = time.time()
    report(0.05, f"Initializing pipeline for {input_file.name}...")

    # Stage 1: Audio Extraction (10%)
    wav_path = str(audio_dir / f"{input_file.stem}_16k.wav")
    report(0.10, "Extracting high-quality 16kHz mono audio...")
    extracted_wav = extract_audio(str(input_file), wav_path)

    # Stage 2: Whisper Transcription (20% - 50%)
    report(0.20, f"Transcribing speech with faster-whisper (model={model_size})...")
    transcript = WhisperClient.transcribe(extracted_wav, model_size=model_size)

    # Save full transcript
    transcript_file = transcripts_dir / f"{input_file.stem}_transcript.json"
    with open(transcript_file, "w", encoding="utf-8") as f:
        json.dump(transcript, f, indent=2, ensure_ascii=False)
    report(0.50, f"Transcription complete ({len(transcript.get('segments', []))} speech segments).")

    # Stage 3: Highlight Detection (50% - 65%)
    report(0.52, "Analyzing audio peak energy and transcript hooks...")
    highlights = find_highlights(
        audio_path=extracted_wav,
        transcript=transcript,
        clip_count=clip_count,
        target_duration=target_duration,
        use_ollama=use_ollama,
    )

    if not highlights:
        logger.warning("No highlights detected; creating fallback full clip.")
        total_dur = transcript.get("duration", 30.0)
        highlights = [{
            "clip_index": 1,
            "start": 0.0,
            "end": total_dur,
            "duration": total_dur,
            "score": 0.5,
            "title": "Highlight Clip #1",
            "transcript": transcript.get("full_text", ""),
            "words": [],
        }]

    report(0.65, f"Detected {len(highlights)} viral highlight moments.")

    # Stage 4: Subtitle Generation & FFmpeg Rendering (65% - 95%)
    rendered_clips: List[Dict[str, Any]] = []
    total_clips = len(highlights)

    for i, clip in enumerate(highlights):
        clip_num = clip.get("clip_index", i + 1)
        clip_title = clip.get("title", f"Clip #{clip_num}")
        clip_start = clip["start"]
        clip_duration = clip["duration"]

        progress_share = 0.30 / max(1, total_clips)
        current_progress = 0.65 + i * progress_share
        report(current_progress, f"Processing Clip {clip_num}/{total_clips}: '{clip_title}'...")

        # 4A: Generate ASS Subtitles
        ass_path = str(subs_dir / f"clip_{clip_num}_{subtitle_style}.ass")
        clip_words = clip.get("words", [])
        generate_ass_subtitles(
            words=clip_words,
            output_ass_path=ass_path,
            style=subtitle_style,
            video_width=1080,
            video_height=1920,
        )

        # 4B: Render Short MP4 with Template and Subtitle Burn
        out_mp4 = str(clips_dir / f"clip_{clip_num}_{template}.mp4")
        render_short(
            video_path=str(input_file),
            start_time=clip_start,
            duration=clip_duration,
            template=template,
            subtitle_ass_path=ass_path,
            output_path=out_mp4,
        )

        file_size_mb = round(Path(out_mp4).stat().st_size / (1024 * 1024), 2)

        rendered_clips.append({
            "clip_index": clip_num,
            "video_path": out_mp4,
            "subtitle_path": ass_path,
            "start_time": clip_start,
            "end_time": clip["end"],
            "duration": clip_duration,
            "score": clip.get("score", 0.0),
            "title": clip_title,
            "transcript": clip.get("transcript", ""),
            "template": template,
            "subtitle_style": subtitle_style,
            "file_size_mb": file_size_mb,
        })

    # Stage 5: Finalize & Save Metadata (98% - 100%)
    report(0.98, "Writing job manifest and summary...")
    elapsed_time = round(time.time() - job_start_time, 2)
    job_manifest = {
        "source_video": str(input_file),
        "total_clips": len(rendered_clips),
        "template": template,
        "subtitle_style": subtitle_style,
        "model_size": model_size,
        "elapsed_seconds": elapsed_time,
        "clips": rendered_clips,
    }

    manifest_file = base_out / "manifest.json"
    with open(manifest_file, "w", encoding="utf-8") as f:
        json.dump(job_manifest, f, indent=2, ensure_ascii=False)

    report(1.00, f"Pipeline complete in {elapsed_time}s! Generated {len(rendered_clips)} shorts.")
    return rendered_clips
