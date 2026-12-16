"""
AutoShorts AI & Video Processing Pipeline Package.
"""

from .audio_extractor import extract_audio, get_media_duration
from .whisper_client import WhisperClient, transcribe_audio, LocalTranscriber
from .highlight_detector import find_highlights
from .subtitle_generator import generate_ass_subtitles, STYLE_CONFIGS
from .video_processor import render_short, render_short_sync, build_filter_graph, get_best_video_encoder
from .template_registry import TEMPLATE_REGISTRY, build_composite_filtergraph
from .downloader import download_audio_only, download_video_section, download_stream_video
from .orchestrator import process_video_job

__all__ = [
    "extract_audio",
    "get_media_duration",
    "WhisperClient",
    "LocalTranscriber",
    "transcribe_audio",
    "find_highlights",
    "generate_ass_subtitles",
    "STYLE_CONFIGS",
    "render_short",
    "render_short_sync",
    "build_filter_graph",
    "get_best_video_encoder",
    "download_audio_only",
    "download_video_section",
    "download_stream_video",
    "process_video_job",
]
