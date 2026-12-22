"""
Comprehensive Test Suite for Hookline & Video Processing Pipeline.
Tests:
1. Audio Extractor (16kHz mono WAV extraction)
2. Subtitle Generator (Hormozi, Minimalist, Bold Neon ASS styling and word highlights)
3. Video Processor (Auto Crop, Blurred BG, Split Screen + NVENC hardware acceleration)
4. Highlight Detector (RMS peak analysis, hook heuristics, candidate ranking)
5. Orchestrator End-to-End Pipeline
"""

import json
import logging
import os
import shutil
import subprocess
import sys
import unittest
import tempfile
from pathlib import Path

# Ensure pipeline dir is in sys.path
pipeline_dir = Path(__file__).resolve().parent
if str(pipeline_dir) not in sys.path:
    sys.path.insert(0, str(pipeline_dir))
sys.path.insert(0, str(pipeline_dir.parent))  # for "from pipeline.x" / "from core.x"

# Setup logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("test_pipeline")

# Import pipeline modules
from audio_extractor import extract_audio, get_media_duration
from subtitle_generator import generate_ass_subtitles, STYLE_CONFIGS
from video_processor import render_short_sync as render_short, get_best_video_encoder, build_filter_graph, escape_ffmpeg_filter_path
from highlight_detector import compute_audio_rms_profile, evaluate_transcript_heuristics, find_highlights
from orchestrator import process_video_job


def create_synthetic_test_video(output_mp4: str, duration: float = 6.0) -> str:
    """
    Creates a synthetic 16:9 test video (1920x1080) with audio tones that vary in volume
    to simulate quiet speech and energetic peaks.
    """
    out_path = Path(output_mp4).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # Video: test pattern 1920x1080
    # Audio: combination of 440Hz and 880Hz tones with volume modulation to create RMS peaks
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"testsrc=size=1920x1080:rate=30:duration={duration}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
        "-filter_complex", "[1:a]volume=eval=frame:volume='0.2+0.8*sin(2*PI*t/2)'[aout]",
        "-map", "0:v",
        "-map", "[aout]",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        str(out_path)
    ]
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    return str(out_path)


class TestPipeline(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.test_dir = (Path(__file__).resolve().parent.parent / "test_artifacts").resolve()
        cls.test_dir.mkdir(parents=True, exist_ok=True)
        cls.synthetic_video = str(cls.test_dir / "synthetic_source_16x9.mp4")
        logger.info(f"Creating synthetic source video: {cls.synthetic_video}")
        create_synthetic_test_video(cls.synthetic_video, duration=8.0)

    @classmethod
    def tearDownClass(cls):
        # Keep artifacts if needed, or cleanup
        pass

    def test_01_audio_extractor(self):
        logger.info("--- Testing Audio Extractor ---")
        wav_out = str(self.test_dir / "extracted_audio.wav")
        result_path = extract_audio(self.synthetic_video, wav_out)
        self.assertTrue(os.path.exists(result_path))
        self.assertGreater(os.path.getsize(result_path), 1000)

        # Verify WAV properties via ffprobe
        probe_cmd = [
            "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_name,sample_rate,channels",
            "-of", "json", result_path
        ]
        res = subprocess.run(probe_cmd, capture_output=True, text=True, check=True)
        data = json.loads(res.stdout)
        stream = data["streams"][0]
        self.assertEqual(stream["codec_name"], "pcm_s16le")
        self.assertEqual(stream["sample_rate"], "16000")
        self.assertEqual(stream["channels"], 1)
        logger.info("Audio Extractor passed: 16kHz mono PCM verified.")

    def test_02_subtitle_generator(self):
        logger.info("--- Testing Subtitle Generator ---")
        dummy_words = [
            {"word": "LOOK", "start": 0.2, "end": 0.5},
            {"word": "AT", "start": 0.55, "end": 0.75},
            {"word": "THIS", "start": 0.8, "end": 1.1},
            {"word": "SECRET", "start": 1.15, "end": 1.6},
            {"word": "NEVER", "start": 1.8, "end": 2.2},
            {"word": "MAKE", "start": 2.25, "end": 2.5},
            {"word": "THIS", "start": 2.55, "end": 2.8},
            {"word": "MISTAKE", "start": 2.85, "end": 3.4},
        ]

        styles_to_test = ["hormozi", "minimalist", "bold_neon"]
        for style in styles_to_test:
            ass_out = str(self.test_dir / f"test_subs_{style}.ass")
            res_ass = generate_ass_subtitles(dummy_words, ass_out, style=style)
            self.assertTrue(os.path.exists(res_ass))

            with open(res_ass, "r", encoding="utf-8") as f:
                content = f.read()

            self.assertIn("[Script Info]", content)
            self.assertIn("[V4+ Styles]", content)
            self.assertIn("[Events]", content)
            self.assertIn("Dialogue:", content)
            # Verify highlight tag presence
            self.assertIn(r"\c&H", content)

            # Test that FFmpeg can parse and render this .ass file without errors
            escaped_sub = escape_ffmpeg_filter_path(res_ass)
            ffmpeg_check = [
                "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=0.5",
                "-vf", f"subtitles=filename='{escaped_sub}'",
                "-f", "null", "-"
            ]
            check_res = subprocess.run(ffmpeg_check, capture_output=True, text=True)
            self.assertEqual(check_res.returncode, 0, f"FFmpeg subtitle syntax failed for style {style}: {check_res.stderr}")
            logger.info(f"Subtitle style '{style}' passed: parsed and verified by FFmpeg.")

    def test_03_video_processor_templates(self):
        logger.info("--- Testing Video Processor Templates & Encoders ---")
        codec, encoder_args = get_best_video_encoder()
        logger.info(f"Detected video encoder: {codec} {encoder_args}")

        templates = ["auto_crop", "blurred_bg", "split_screen"]
        ass_path = str(self.test_dir / "test_subs_hormozi.ass")

        for tmpl in templates:
            out_mp4 = str(self.test_dir / f"render_test_{tmpl}.mp4")
            render_result = render_short(
                video_path=self.synthetic_video,
                start_time=1.0,
                duration=3.0,
                template=tmpl,
                subtitle_ass_path=ass_path,
                output_path=out_mp4,
            )
            self.assertTrue(os.path.exists(render_result))
            self.assertGreater(os.path.getsize(render_result), 50000)

            # Probe resolution to verify 1080x1920 vertical 9:16
            probe_cmd = [
                "ffprobe", "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height,codec_name",
                "-of", "json", render_result
            ]
            res = subprocess.run(probe_cmd, capture_output=True, text=True, check=True)
            v_info = json.loads(res.stdout)["streams"][0]
            self.assertEqual(v_info["width"], 1080)
            self.assertEqual(v_info["height"], 1920)
            logger.info(f"Template '{tmpl}' passed: 1080x1920 vertical short generated ({v_info['codec_name']}).")

    def test_04_highlight_detector(self):
        logger.info("--- Testing Highlight Detector ---")
        wav_path = str(self.test_dir / "extracted_audio.wav")
        rms_profile, dur = compute_audio_rms_profile(wav_path)
        self.assertGreater(len(rms_profile), 0)
        self.assertGreater(dur, 0.0)

        # Test hook heuristics
        hook_words = [
            {"word": "Look", "start": 0.0, "end": 0.3},
            {"word": "at", "start": 0.3, "end": 0.5},
            {"word": "this", "start": 0.5, "end": 0.8},
            {"word": "crazy", "start": 0.8, "end": 1.2},
            {"word": "secret", "start": 1.2, "end": 1.6},
        ]
        hook_score, density_score, hook_phrase = evaluate_transcript_heuristics(hook_words, window_duration=2.0)
        self.assertGreater(hook_score, 0.5)
        self.assertIsNotNone(hook_phrase)

        # Test find_highlights on structured transcript
        dummy_transcript = {
            "segments": [
                {
                    "id": 0,
                    "start": 0.5,
                    "end": 3.5,
                    "text": "Look at this crazy secret! You should never make this mistake.",
                    "words": [
                        {"word": "Look", "start": 0.5, "end": 0.8},
                        {"word": "at", "start": 0.8, "end": 1.0},
                        {"word": "this", "start": 1.0, "end": 1.3},
                        {"word": "crazy", "start": 1.3, "end": 1.7},
                        {"word": "secret!", "start": 1.7, "end": 2.1},
                        {"word": "You", "start": 2.2, "end": 2.4},
                        {"word": "should", "start": 2.4, "end": 2.7},
                        {"word": "never", "start": 2.7, "end": 3.0},
                        {"word": "make", "start": 3.0, "end": 3.2},
                        {"word": "this", "start": 3.2, "end": 3.4},
                        {"word": "mistake.", "start": 3.4, "end": 3.8},
                    ]
                },
                {
                    "id": 1,
                    "start": 4.0,
                    "end": 7.5,
                    "text": "Why you should pay attention to this unbelievable trick.",
                    "words": [
                        {"word": "Why", "start": 4.0, "end": 4.2},
                        {"word": "you", "start": 4.2, "end": 4.4},
                        {"word": "should", "start": 4.4, "end": 4.7},
                        {"word": "pay", "start": 4.7, "end": 5.0},
                        {"word": "attention", "start": 5.0, "end": 5.4},
                        {"word": "to", "start": 5.4, "end": 5.6},
                        {"word": "this", "start": 5.6, "end": 5.9},
                        {"word": "unbelievable", "start": 5.9, "end": 6.5},
                        {"word": "trick.", "start": 6.5, "end": 7.0},
                    ]
                }
            ],
            "full_text": "Look at this crazy secret! You should never make this mistake. Why you should pay attention to this unbelievable trick.",
            "duration": 8.0,
        }

        highlights = find_highlights(
            audio_path=wav_path,
            transcript=dummy_transcript,
            clip_count=2,
            target_duration=4.0,
            use_ollama=False,
            min_duration=2.0,
            max_duration=6.0,
        )

        self.assertGreaterEqual(len(highlights), 1)
        first_clip = highlights[0]
        self.assertIn("start", first_clip)
        self.assertIn("end", first_clip)
        self.assertIn("title", first_clip)
        self.assertIn("words", first_clip)
        # Verify relative words timestamps start at or near 0
        self.assertGreaterEqual(first_clip["words"][0]["start"], 0.0)
        logger.info(f"Highlight detector passed: {len(highlights)} clips found (top: '{first_clip['title']}').")

    def test_05_orchestrator_pipeline(self):
        logger.info("--- Testing End-to-End Orchestrator ---")
        job_out_dir = str(self.test_dir / "job_run")
        progress_events = []

        def on_progress(p: float, msg: str):
            progress_events.append((p, msg))
            logger.info(f"Progress Callback: {int(p * 100)}% - {msg}")

        # Run process_video_job with target duration fitting our test video
        clips = process_video_job(
            video_path=self.synthetic_video,
            output_dir=job_out_dir,
            clip_count=1,
            target_duration=4.0,
            template="auto_crop",
            subtitle_style="hormozi",
            model_size="base",
            use_ollama=False,
            progress_callback=on_progress,
        )

        self.assertGreaterEqual(len(clips), 1)
        first_clip = clips[0]
        self.assertTrue(os.path.exists(first_clip["video_path"]))
        self.assertTrue(os.path.exists(first_clip["subtitle_path"]))
        self.assertGreater(first_clip["file_size_mb"], 0.05)

        # Check manifest
        manifest_path = Path(job_out_dir) / "manifest.json"
        self.assertTrue(manifest_path.exists())
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
        self.assertEqual(manifest["total_clips"], len(clips))

        # Check progress events covered from ~5% to 100%
        percentages = [p for p, _ in progress_events]
        self.assertTrue(any(p <= 0.10 for p in percentages))
        self.assertTrue(any(p >= 0.95 for p in percentages))
        logger.info("End-to-End Orchestrator passed completely!")


if __name__ == "__main__":
    unittest.main()
