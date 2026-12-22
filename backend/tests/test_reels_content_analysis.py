"""Offline & mocked acceptance tests for R2:
- Local FFmpeg + Whisper extraction of all 8 content features (including no-audio & -inf LUFS)
- Offline WhisperClient local_files_only=True / HF_HUB_OFFLINE=1 enforcement
- 6-step local-first media-ID matching + official-API-only verified own-account fallback
- SQLite reels_content_analysis persistence, incremental/skip behavior, feature_insights & CSV
- Fail-closed RULES.md parsing, approve/reject endpoints, and re-sync deduplication
- Training readiness checklist (5 counts, targets, progress_percent, samples/ drop instructions, .gitignore)

Run: .\\backend\\venv\\Scripts\\python.exe -m unittest backend.tests.test_reels_content_analysis -v
"""
from __future__ import annotations

import atexit
import csv
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

TMP_ROOT = Path(tempfile.mkdtemp(prefix="reels_ca_test_"))
atexit.register(lambda: shutil.rmtree(TMP_ROOT, ignore_errors=True))

DOTENV_PATH = TMP_ROOT / ".env"
DOTENV_PATH.write_text(
    "IG_GRAPH_VERSION=v27.0\n"
    "IG_GRAPH_HOST=graph.instagram.com\n"
    "IG_USER_ID=111222333\n"
    "IG_ACCESS_TOKEN=IGAA_TEST_OFFLINE_TOKEN_987654321\n"
    "IG_DRAFT_MODE_DEFAULT=1\n",
    encoding="utf-8",
)

os.environ["BACKEND_BASE_DIR"] = str(TMP_ROOT / "backend")
os.environ["CLIPS_DIR"] = str(TMP_ROOT / "Clips")
os.environ["SAMPLES_DIR"] = str(TMP_ROOT / "samples")
os.environ["RULES_MD_PATH"] = str(TMP_ROOT / "RULES.md")
os.environ["AUTOSHORTS_DOTENV_PATH"] = str(DOTENV_PATH)

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import core.config as cfg  # noqa: E402
cfg.load_dotenv(DOTENV_PATH, override=True)

from fastapi.testclient import TestClient  # noqa: E402
import main as app_main  # noqa: E402
import core.clip_library as clip_lib  # noqa: E402
import core.post_queue as pq  # noqa: E402
import pipeline.reels_analytics as ra  # noqa: E402
import pipeline.reels_content_analyzer as rca  # noqa: E402
import pipeline.reels_publisher as rp  # noqa: E402
import pipeline.social_post as sp  # noqa: E402
from pipeline.whisper_client import WhisperClient  # noqa: E402


def _make_multiscene_tone_video(dest: Path) -> Path:
    """Generates a 6s local MP4 with 3 sharp scene cuts (red -> blue -> green) and a rich harmonic tone."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=red:s=320x568:d=2:r=24",
        "-f",
        "lavfi",
        "-i",
        "color=c=blue:s=320x568:d=2:r=24",
        "-f",
        "lavfi",
        "-i",
        "color=c=green:s=320x568:d=2:r=24",
        "-f",
        "lavfi",
        "-i",
        "aevalsrc=0.25*sin(2*PI*110*t)+0.20*sin(2*PI*220*t)+0.15*sin(2*PI*440*t):s=16000:d=6",
        "-filter_complex",
        "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
        "-map",
        "[v]",
        "-map",
        "3:a",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-shortest",
        str(dest),
    ]
    subprocess.run(cmd, check=True, timeout=60)
    return dest


def _make_silent_no_audio_video(dest: Path) -> Path:
    """Generates a 3s local MP4 with NO audio stream."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=320x568:d=3:r=24",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        str(dest),
    ]
    subprocess.run(cmd, check=True, timeout=60)
    return dest


def _block_external_socket(address, *args, **kwargs):
    host = address[0] if isinstance(address, (tuple, list)) and address else str(address)
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise AssertionError(f"Blocked unexpected outbound socket connection to {host!r}")
    raise OSError("Local test socket blocked")


def _block_httpx(*args, **kwargs):
    raise AssertionError(f"Blocked unexpected outbound HTTP call: args={args} kwargs={kwargs}")


class FakeHttpResponse:
    def __init__(self, status_code: int, payload=None, text: str = ""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text or json.dumps(self._payload)

    def json(self):
        return self._payload


class TestReelsContentAnalysis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.media_dir = TMP_ROOT / "synth_media"
        cls.tone_video = _make_multiscene_tone_video(cls.media_dir / "tone_cuts.mp4")
        cls.silent_video = _make_silent_no_audio_video(cls.media_dir / "silent_no_audio.mp4")
        cls.client = TestClient(app_main.app)

    def setUp(self):
        # Reset isolated storage between tests so state never leaks
        for path in (ra._db_path(), ra._csv_path(), rp._db_path(), rp._log_csv_path(), pq.QUEUE_FILE):
            path.unlink(missing_ok=True)
        for d in (cfg.SAMPLES_DIR, cfg.CLIPS_DIR, cfg.STORAGE_DIR / "cache", cfg.STORAGE_DIR / "edit_sources", cfg.OUTPUT_DIR):
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True, exist_ok=True)
        cfg.ensure_samples_dirs()
        Path(os.environ["RULES_MD_PATH"]).unlink(missing_ok=True)
        sp._save({})
        WhisperClient._models.clear()

    def test_01_local_8_features_zero_network_and_edge_cases(self):
        fake_transcript = {
            "full_text": "Wait look at this crazy drift right now",
            "language": "en",
            "words": [
                {"word": "Wait", "start": 0.2, "end": 0.5},
                {"word": "look", "start": 0.7, "end": 1.0},
                {"word": "at", "start": 1.2, "end": 1.4},
                {"word": "this", "start": 2.4, "end": 2.8},
                {"word": "crazy", "start": 3.2, "end": 3.6},
                {"word": "drift", "start": 3.9, "end": 4.3},
                {"word": "right", "start": 4.5, "end": 4.8},
                {"word": "now", "start": 5.0, "end": 5.4},
            ],
        }

        with (
            patch("socket.create_connection", side_effect=_block_external_socket),
            patch("httpx.get", side_effect=_block_httpx),
            patch("httpx.post", side_effect=_block_httpx),
            patch.object(WhisperClient, "transcribe", return_value=fake_transcript) as mock_tr,
        ):
            feats = rca.analyze_video_file(self.tone_video, model_size="base", local_files_only=True)
            silent_feats = rca.analyze_video_file(self.silent_video, model_size="base", local_files_only=True)

        self.assertEqual(mock_tr.call_count, 1)
        self.assertTrue(mock_tr.call_args.kwargs.get("local_files_only"))

        # Verify all 8 features on the tone+cuts video
        self.assertEqual(feats["hook_text"], "Wait look at this")
        self.assertEqual(feats["transcript"], fake_transcript["full_text"])
        self.assertGreater(feats["cuts_per_minute"], 10.0)
        self.assertGreaterEqual(feats["length_seconds"], 5.5)
        self.assertLessEqual(feats["length_seconds"], 6.5)
        self.assertAlmostEqual(feats["caption_density"], round(8 / feats["length_seconds"], 3), places=3)
        self.assertIsNotNone(feats["loudness_lufs"])
        self.assertTrue(math.isfinite(feats["loudness_lufs"]))
        self.assertTrue(feats["music_present"])
        self.assertGreaterEqual(feats["music_confidence"], 0.5)
        self.assertLess(feats["silence_ratio"], 0.25)

        # Verify silent / no-audio clip does not crash and returns safe deterministic values
        self.assertEqual(silent_feats["hook_text"], "")
        self.assertEqual(silent_feats["transcript"], "")
        self.assertEqual(silent_feats["caption_density"], 0.0)
        self.assertIsNone(silent_feats["loudness_lufs"])
        self.assertFalse(silent_feats["music_present"])
        self.assertEqual(silent_feats["silence_ratio"], 1.0)
        self.assertGreaterEqual(silent_feats["length_seconds"], 2.5)

        # Verify -inf / nan loudnorm outputs become None (JSON-safe)
        inf_stderr = 'Parsed_loudnorm_0 {\n"input_i" : "-inf",\n"input_tp" : "-inf"\n}'
        with patch("subprocess.run", return_value=SimpleNamespace(returncode=0, stderr=inf_stderr, stdout="")):
            self.assertIsNone(rca.measure_loudness_lufs(self.tone_video))
        nan_stderr = 'Parsed_loudnorm_0 {\n"input_i" : "nan"\n}'
        with patch("subprocess.run", return_value=SimpleNamespace(returncode=0, stderr=nan_stderr, stdout="")):
            self.assertIsNone(rca.measure_loudness_lufs(self.tone_video))

    def test_01b_music_detector_tells_speech_from_music(self):
        """Speech-like audio (gliding harmonics with pauses) and noise are not music; held notes under speech are."""
        sr, n = 16000, 16000 * 15
        t = np.arange(n) / sr
        rng = np.random.default_rng(1)
        f0 = 140 + 35 * np.sin(2 * np.pi * 0.7 * t) + 18 * np.sin(2 * np.pi * 2.3 * t + 1)
        phase = 2 * np.pi * np.cumsum(f0) / sr
        syllables = np.clip(np.sin(2 * np.pi * 3.5 * t), 0, 1) * (np.sin(2 * np.pi * 0.25 * t) > -0.6)
        speech = 0.3 * syllables * sum(np.sin(k * phase) / k for k in range(1, 16))
        chords = [(220, 277, 330), (196, 247, 294), (174, 220, 262)]
        music = sum(np.sin(2 * np.pi * f * h * t) / h * ((t // 2.5) % 3 == c)
                    for c, ch in enumerate(chords) for f in ch for h in (1, 2, 3))
        music *= np.sqrt(np.mean(speech ** 2)) / np.sqrt(np.mean(music ** 2))
        noise = rng.normal(0, 0.1, n)

        def present(x):
            return rca.analyze_audio_signal(x.astype(np.float32))["music_present"]

        self.assertFalse(present(speech), "speech alone")
        self.assertFalse(present(noise), "noise alone")
        self.assertFalse(present(speech + 0.4 * noise), "speech over noise")
        self.assertTrue(present(music), "music alone")
        self.assertTrue(present(speech + music * 10 ** (-12 / 20)), "music 12 dB under speech")

    def test_02_whisper_offline_local_files_only_and_hf_hub_offline(self):
        seen_calls = []

        def fake_whisper_model(model_size, **kwargs):
            seen_calls.append((model_size, kwargs, os.environ.get("HF_HUB_OFFLINE")))
            return object()

        with (
            patch("socket.create_connection", side_effect=_block_external_socket),
            patch("pipeline.whisper_client.WhisperModel", side_effect=fake_whisper_model),
        ):
            m = WhisperClient.get_model("base", device="cpu", compute_type="int8", local_files_only=True)
            self.assertIsNotNone(m)

        self.assertEqual(len(seen_calls), 1)
        self.assertTrue(seen_calls[0][1].get("local_files_only"))
        self.assertEqual(seen_calls[0][2], "1")

        # Missing cached weights in offline mode raises a clear RuntimeError without network
        WhisperClient._models.clear()
        with (
            patch("socket.create_connection", side_effect=_block_external_socket),
            patch("pipeline.whisper_client.WhisperModel", side_effect=FileNotFoundError("model.bin missing locally")),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                WhisperClient.get_model("small", device="cpu", compute_type="int8", local_files_only=True)
            self.assertIn("not cached locally", str(ctx.exception).lower())

    def test_03_media_id_matching_6_steps_and_official_api_fallback(self):
        # Step 2: reels_publish.db match (zero network)
        p_pub = TMP_ROOT / "pub_reel.mp4"
        shutil.copyfile(self.tone_video, p_pub)
        conn = rp._connect()
        try:
            conn.execute(
                "INSERT INTO publish_log (draft_id, clip_id, reel_path, post_id, permalink, result_status, logged_at) "
                "VALUES ('d1', 'c_pub', ?, 'POST_PUB', 'https://www.instagram.com/reel/PUB1/', 'published', '2026-12-01T12:00:00Z')",
                (str(p_pub),),
            )
            conn.commit()
        finally:
            conn.close()

        # Step 3: post_queue.json -> clip_library.find match
        p_q = TMP_ROOT / "queue_reel.mp4"
        shutil.copyfile(self.tone_video, p_q)
        pq._save({
            "items": [{
                "id": "qi_1",
                "clip_id": "clip_q1",
                "status": "posted",
                "results": {"ig_env": {"status": "posted", "platform": "instagram", "post_id": "POST_Q", "url": "https://www.instagram.com/reel/QUE1/"}},
            }]
        })

        # Step 4: samples/metadata manifest -> samples/exports
        p_meta = cfg.SAMPLES_DIR / "exports" / "custom_export_name.mp4"
        shutil.copyfile(self.tone_video, p_meta)
        (cfg.SAMPLES_DIR / "sources" / "raw_vod_meta.mp4").write_bytes(b"\x00" * 64)
        (cfg.SAMPLES_DIR / "metadata" / "reels.json").write_text(
            json.dumps([{"post_id": "POST_META", "file": "custom_export_name.mp4", "source_video": "raw_vod_meta.mp4"}]),
            encoding="utf-8",
        )

        # Step 5: samples/exports filename match
        p_exp = cfg.SAMPLES_DIR / "exports" / "POST_EXP.mp4"
        shutil.copyfile(self.tone_video, p_exp)

        # Step 6: Clips library match
        p_clip = cfg.CLIPS_DIR / "job1" / "clip_lib1.mp4"
        p_clip.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.tone_video, p_clip)
        fake_clips = {
            "clip_q1": {"id": "clip_q1", "file_path": str(p_q)},
            "clip_lib1": {"id": "clip_lib1", "file_path": str(p_clip)},
        }

        with (
            patch("socket.create_connection", side_effect=_block_external_socket),
            patch("httpx.get", side_effect=_block_httpx),
            patch.object(clip_lib, "find", side_effect=lambda cid: fake_clips.get(cid)),
            patch.object(clip_lib, "list_clips", return_value=list(fake_clips.values())),
        ):
            lp2, _, org2 = rca.resolve_reel_media("POST_PUB")
            lp3, _, org3 = rca.resolve_reel_media("POST_Q")
            lp4, src4, org4 = rca.resolve_reel_media("POST_META")
            lp5, _, org5 = rca.resolve_reel_media("POST_EXP")
            lp6, _, org6 = rca.resolve_reel_media("POST_LIB", {"clip_id": "clip_lib1"})

            # Step 1: cached analysis path
            ra.save_content_analysis({"post_id": "POST_CACHE", "local_file_path": str(p_exp), "file_origin": "samples_exports"})
            lp1, _, org1 = rca.resolve_reel_media("POST_CACHE")

        self.assertEqual((Path(lp1).resolve(), org1), (p_exp.resolve(), "samples_exports"))
        self.assertEqual((Path(lp2).resolve(), org2), (p_pub.resolve(), "publish_log"))
        self.assertEqual((Path(lp3).resolve(), org3), (p_q.resolve(), "post_queue"))
        self.assertEqual((Path(lp4).resolve(), org4), (p_meta.resolve(), "samples_metadata"))
        self.assertIsNotNone(src4)
        self.assertEqual((Path(lp5).resolve(), org5), (p_exp.resolve(), "samples_exports"))
        self.assertEqual((Path(lp6).resolve(), org6), (p_clip.resolve(), "clips_library"))

        # Official-API-only fallback tests
        # 1. Rejects non-official IG_GRAPH_HOST
        with patch.dict(os.environ, {"IG_GRAPH_HOST": "scraper.evil.com"}):
            with self.assertRaises(ValueError):
                rca.download_own_reel_media("17999001")

        # 2. Rejects foreign post_id (owner mismatch)
        with patch("httpx.get", return_value=FakeHttpResponse(200, {"id": "17999002", "owner": {"id": "999999999"}, "media_url": "https://cdn.example.com/v.mp4"})):
            with self.assertRaises(PermissionError):
                rca.download_own_reel_media("17999002")

        # 3. Rejects non-https media_url
        with patch("httpx.get", return_value=FakeHttpResponse(200, {"id": "17999003", "owner": {"id": "111222333"}, "media_url": "http://insecure.example.com/v.mp4"})):
            with self.assertRaises(ValueError):
                rca.download_own_reel_media("17999003")

        # 4. Verified own-account download via graph.instagram.com writes atomically without leaving .part
        video_bytes = self.tone_video.read_bytes()
        seen_urls = []

        class FakeStream:
            status_code = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def iter_bytes(self, chunk_size=65536):
                yield video_bytes[:1024]
                yield video_bytes[1024:]

        class FakeHttpxClient:
            def __init__(self, *a, **kw): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def stream(self, method, url):
                seen_urls.append(url)
                return FakeStream()

        def fake_meta_get(url, params=None, timeout=25):
            seen_urls.append(url)
            return FakeHttpResponse(200, {
                "id": "17999004",
                "owner": {"id": "111222333"},
                "media_url": "https://scontent.cdninstagram.com/v/own_reel.mp4",
            })

        with (
            patch("httpx.get", side_effect=fake_meta_get),
            patch("httpx.Client", FakeHttpxClient),
        ):
            dest = rca.download_own_reel_media("17999004")

        self.assertTrue(dest.is_file())
        self.assertEqual(dest.read_bytes(), video_bytes)
        self.assertFalse(dest.with_suffix(".mp4.part").exists())
        self.assertTrue(seen_urls[0].startswith("https://graph.instagram.com/"))

    def test_04_sqlite_incremental_skip_feature_insights_and_csv(self):
        now = datetime.now(timezone.utc)
        p_top = cfg.SAMPLES_DIR / "exports" / "R_TOP.mp4"
        p_bot = cfg.SAMPLES_DIR / "exports" / "R_BOT.mp4"
        shutil.copyfile(self.tone_video, p_top)
        shutil.copyfile(self.silent_video, p_bot)

        ra.save_analytics([
            {
                "post_id": "R_TOP",
                "views": 12000,
                "reach": 9500,
                "avg_view_sec": 15.0,
                "shares": 40,
                "saved": 60,
                "likes": 800,
                "comments": 35,
                "duration_sec": 6.0,
                "published_at": (now - timedelta(hours=72)).isoformat(timespec="seconds"),
                "caption": "Wait for the crash! #gta6",
            },
            {
                "post_id": "R_BOT",
                "views": 150,
                "reach": 120,
                "avg_view_sec": 2.0,
                "shares": 0,
                "saved": 0,
                "likes": 5,
                "comments": 0,
                "duration_sec": 3.0,
                "published_at": (now - timedelta(hours=72)).isoformat(timespec="seconds"),
                "caption": "Clip #clip",
            },
        ], now=now)

        fake_tr = {
            "full_text": "Wait look at that insane save",
            "language": "en",
            "words": [
                {"word": "Wait", "start": 0.2, "end": 0.5},
                {"word": "look", "start": 0.8, "end": 1.1},
                {"word": "at", "start": 1.3, "end": 1.5},
                {"word": "that", "start": 2.0, "end": 2.4},
                {"word": "insane", "start": 3.4, "end": 3.9},
                {"word": "save", "start": 4.1, "end": 4.5},
            ],
        }

        with (
            patch("socket.create_connection", side_effect=_block_external_socket),
            patch.object(WhisperClient, "transcribe", return_value=fake_tr),
        ):
            summary1 = rca.run_analysis(force=False)
            summary2 = rca.run_analysis(force=False)
            summary3 = rca.run_analysis(force=True)

        self.assertEqual(summary1["analyzed"], 2)
        self.assertEqual(summary1["skipped"], 0)
        self.assertEqual(summary2["analyzed"], 0)
        self.assertEqual(summary2["skipped"], 2)
        self.assertEqual(summary3["analyzed"], 2)

        rep = ra.generate_report(now=now)
        fi = rep["feature_insights"]
        self.assertEqual(fi["analyzed_count"], 2)
        comps = fi["comparisons"]
        for key in (
            "hook_text",
            "transcript",
            "cuts_per_minute",
            "length_seconds",
            "caption_density",
            "loudness_lufs",
            "music_present",
            "silence_ratio",
        ):
            self.assertIn(key, comps)

        # CSV export includes content columns
        csv_path = ra.export_csv(ra.load_saved_reels(now=now))
        with csv_path.open("r", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            headers = reader.fieldnames or []
            rows = list(reader)
        for col in ra.CONTENT_CSV_COLUMNS:
            self.assertIn(col, headers)
        top_csv = next(r for r in rows if r["post_id"] == "R_TOP")
        self.assertEqual(top_csv["hook_text"], "Wait look at that")

        # HTTP GET /api/reels/analysis returns joined data + feature_insights
        resp = self.client.get("/api/reels/analysis")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["count"], 2)
        self.assertIn("feature_insights", data)

    def test_05_rules_md_fail_closed_approval_reject_and_dedup(self):
        rules_path = Path(os.environ["RULES_MD_PATH"])

        # Hand-written RULES.md WITHOUT '## Approved Rules' heading
        rules_path.write_text("# Studio Rules\n\n- Always open with a clear reaction.\n", encoding="utf-8")

        # Seed 10 eligible 48h+ reels + 2 analyzed reels so suggestions unlock
        now = datetime.now(timezone.utc)
        items = []
        for i in range(10):
            views = 8000 - i * 700
            items.append({
                "post_id": f"RULE_R{i}",
                "views": views,
                "reach": int(views * 0.8),
                "avg_view_sec": 12.0 if i < 4 else 4.0,
                "shares": 20 if i < 4 else 1,
                "saved": 30 if i < 4 else 2,
                "likes": 200 if i < 4 else 10,
                "comments": 15 if i < 4 else 1,
                "duration_sec": 16.0 if i < 4 else 35.0,
                "published_at": (now - timedelta(hours=72)).replace(hour=19 if i < 4 else 10).isoformat(timespec="seconds"),
                "caption": "Wait for the ending! #gta6 #reels" if i < 4 else "Clip #c1 #c2 #c3 #c4 #c5 #c6",
                "hook": "Wait for this!" if i < 4 else "Clip",
            })
        ra.save_analytics(items, now=now)
        ra.save_content_analysis({
            "post_id": "RULE_R0",
            "hook_text": "Wait for this",
            "transcript": "Wait for this insane moment",
            "word_count": 5,
            "cuts_per_minute": 22.0,
            "length_seconds": 16.0,
            "caption_density": 0.31,
            "loudness_lufs": -14.1,
            "music_present": True,
            "music_confidence": 0.85,
            "silence_ratio": 0.05,
        })
        ra.save_content_analysis({
            "post_id": "RULE_R9",
            "hook_text": "",
            "transcript": "Slow clip",
            "word_count": 2,
            "cuts_per_minute": 4.0,
            "length_seconds": 35.0,
            "caption_density": 0.06,
            "loudness_lufs": -24.0,
            "music_present": False,
            "music_confidence": 0.1,
            "silence_ratio": 0.45,
        })

        rep = ra.generate_report(now=now)
        self.assertTrue(rep["rule_gate"]["unlocked"])
        ra.update_rules_md(rep, rules_path=rules_path)

        raw = rules_path.read_text(encoding="utf-8")
        self.assertIn("- Always open with a clear reaction.", raw)
        self.assertIn(ra.SUGGESTED_START, raw)
        self.assertIn(ra.SUGGESTED_END, raw)

        # Fail-closed check: even if END_SUGGESTED_RULES is missing/truncated, load_approved_rules strips to EOF!
        truncated = raw.replace(ra.SUGGESTED_END, "")
        rules_path.write_text(truncated, encoding="utf-8")
        approved_only = ra.load_approved_rules(rules_path)
        self.assertIn("Always open with a clear reaction.", approved_only)
        self.assertNotIn("Suggested (needs approval)", approved_only)
        self.assertNotIn("Prioritize", approved_only)

        # Restore closing marker and inspect parsed lists via FastAPI endpoint
        ra.update_rules_md(rep, rules_path=rules_path)
        r_get = self.client.get("/api/reels/rules")
        self.assertEqual(r_get.status_code, 200)
        body = r_get.json()
        self.assertGreaterEqual(len(body["suggested_list"]), 2)
        first_sug = body["suggested_list"][0]
        second_sug = body["suggested_list"][1]

        # Approve first rule via API (works even without '## Approved Rules' heading!)
        r_app = self.client.post("/api/reels/rules/approve", json={"id": first_sug["id"]})
        self.assertEqual(r_app.status_code, 200)
        app_data = r_app.json()
        self.assertTrue(any(a["text"] == first_sug["text"] for a in app_data["approved_list"]))
        self.assertFalse(any(s["id"] == first_sug["id"] for s in app_data["suggested_list"]))
        self.assertIn("Always open with a clear reaction.", ra.load_approved_rules(rules_path))

        # Reject second rule via API
        r_rej = self.client.post("/api/reels/rules/reject", json={"id": second_sug["id"]})
        self.assertEqual(r_rej.status_code, 200)
        rej_data = r_rej.json()
        self.assertFalse(any(a["text"] == second_sug["text"] for a in rej_data["approved_list"]))
        self.assertFalse(any(s["id"] == second_sug["id"] for s in rej_data["suggested_list"]))

        # Placeholder / missing error handling
        self.assertEqual(self.client.post("/api/reels/rules/approve", json={"rule": "Pending data threshold"}).status_code, 400)
        self.assertEqual(self.client.post("/api/reels/rules/reject", json={"id": "nonexistent_id"}).status_code, 404)

        # Re-sync deduplicates already-approved rules (first_sug is NOT re-suggested)
        ra.update_rules_md(rep, rules_path=rules_path)
        after_resync = ra.parse_rules_sections(rules_path)
        self.assertFalse(any(s["id"] == first_sug["id"] for s in after_resync["suggested_list"]))
        self.assertTrue(any(a["id"] == first_sug["id"] for a in after_resync["approved_list"]))
        # ... and a rejected topic stays away, even when a later sync finds slightly other numbers
        topic = ra._rule_topic(second_sug["text"])
        self.assertIn(topic, ra._load_rejected_topics())
        self.assertFalse(any(ra._rule_topic(s["text"]) == topic for s in after_resync["suggested_list"]))

    def test_06_training_readiness_and_samples_gitignore(self):
        # Verify samples/ is gitignored
        gi_lines = {
            ln.strip()
            for ln in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        }
        self.assertIn("samples/", gi_lines)

        now = datetime.now(timezone.utc)
        # 2 posted reels in metrics (1 eligible 48h+, 1 <48h, 1 local export, 1 missing local/source/transcript)
        ra.save_analytics([
            {
                "post_id": "TR_1",
                "views": 4000,
                "reach": 3000,
                "published_at": (now - timedelta(hours=72)).isoformat(timespec="seconds"),
                "caption": "Great clip",
            },
            {
                "post_id": "TR_2",
                "views": 400,
                "reach": 300,
                "published_at": (now - timedelta(hours=10)).isoformat(timespec="seconds"),
                "caption": "Recent clip",
            },
        ], now=now)
        shutil.copyfile(self.tone_video, cfg.SAMPLES_DIR / "exports" / "TR_1.mp4")
        shutil.copyfile(self.tone_video, cfg.SAMPLES_DIR / "exports" / "unlinked_sample.mp4")
        shutil.copyfile(self.silent_video, cfg.SAMPLES_DIR / "sources" / "TR_1.mp4")
        ra.save_content_analysis({
            "post_id": "TR_1",
            "local_file_path": str(cfg.SAMPLES_DIR / "exports" / "TR_1.mp4"),
            "source_video_path": str(cfg.SAMPLES_DIR / "sources" / "TR_1.mp4"),
            "transcript": "Hello world",
            "hook_text": "Hello",
        })

        resp = self.client.get("/api/reels/training-readiness")
        self.assertEqual(resp.status_code, 200)
        tr = resp.json()

        counts = tr["counts"]
        self.assertEqual(counts["posted_reels"], 2)
        self.assertEqual(counts["local_reels"], 2)  # TR_1 + unlinked_sample
        self.assertEqual(counts["reels_with_48h_metrics"], 1)
        self.assertEqual(counts["reels_missing_source_video"], 2)  # TR_2 + unlinked_sample
        self.assertEqual(counts["reels_missing_transcript"], 2)  # TR_2 + unlinked_sample

        self.assertGreaterEqual(tr["progress_percent"], 0)
        self.assertLessEqual(tr["progress_percent"], 100)
        target_ids = {t["id"] for t in tr["targets"]}
        self.assertEqual(target_ids, {"metrics_48h", "performer_mix", "exports_and_sources", "captions_and_times"})
        self.assertIn("samples", tr["drop_instructions"].lower())
        self.assertIn("exports", tr["samples_folders"])
        self.assertIn("sources", tr["samples_folders"])
        self.assertIn("metadata", tr["samples_folders"])


if __name__ == "__main__":
    unittest.main()
