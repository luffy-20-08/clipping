"""
Test suite for Chat-Reaction Clipping Engine & Local SaaS Token System.
"""
import unittest
import json
import sys
import tempfile
from pathlib import Path

# Add backend directory to sys.path
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from pipeline.chat_analyzer import (
    parse_chat_messages,
    detect_chat_reaction_spikes,
    score_message_hype,
    parse_timestamp_string,
)
from core.token_tracker import TokenTracker


class TestChatAnalyzerAndTokens(unittest.TestCase):
    def test_01_timestamp_parsing(self):
        self.assertEqual(parse_timestamp_string("01:24:05"), 5045.0)
        self.assertEqual(parse_timestamp_string("24:05"), 1445.0)
        self.assertEqual(parse_timestamp_string("124.5"), 124.5)
        self.assertEqual(parse_timestamp_string("[00:01:30]"), 90.0)

    def test_02_parse_json_twitch_format(self):
        sample_twitch = {
            "comments": [
                {"content_offset_seconds": 10.0, "message": {"body": "hello chat"}, "commenter": {"display_name": "User1"}},
                {"content_offset_seconds": 45.0, "message": {"body": "LMAO THAT WAS INSANE OMEGALUL"}, "commenter": {"display_name": "User2"}},
                {"content_offset_seconds": 46.0, "message": {"body": "KEKW W W W"}, "commenter": {"display_name": "User3"}},
                {"content_offset_seconds": 47.0, "message": {"body": "POGGERS CLIP IT"}, "commenter": {"display_name": "User4"}},
            ]
        }
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            f.write(json.dumps(sample_twitch))
            tmp_path = f.name

        try:
            msgs = parse_chat_messages(tmp_path)
            self.assertEqual(len(msgs), 4)
            self.assertEqual(msgs[0]["timestamp"], 10.0)
            self.assertIn("LMAO", msgs[1]["text"])

            # Test reaction spike detection & time-shift window
            clips = detect_chat_reaction_spikes(msgs, total_video_duration=120.0, clip_count=1)
            self.assertEqual(len(clips), 1)
            clip = clips[0]

            # Spike is around T=45-47s.
            # Time shift rule: start = max(0, T - 25s), end = T + 5s
            # For T=46: start should be around 21s, end around 51s
            self.assertAlmostEqual(clip["start"], 46.0 - 25.0, delta=2.0)
            self.assertAlmostEqual(clip["end"], 46.0 + 5.0, delta=2.0)
            self.assertEqual(clip["source"], "chat_reaction")
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_03_parse_raw_text_format(self):
        sample_text = """
[00:00:10] Player1: gl hf
[00:00:55] Viewer1: wait what is he doing
[00:01:00] Viewer2: OMEGALUL LMAO HE MISSED
[00:01:01] Viewer3: KEKW KEKW KEKW
[00:01:02] Viewer4: W PLAY POGGERS
[00:01:03] Viewer5: NO WAY BROOO CLIP IT
"""
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(sample_text)
            tmp_path = f.name

        try:
            msgs = parse_chat_messages(tmp_path)
            self.assertEqual(len(msgs), 6)
            clips = detect_chat_reaction_spikes(msgs, total_video_duration=180.0, clip_count=1)
            self.assertEqual(len(clips), 1)
            self.assertTrue(clips[0]["score"] >= 6.0)
            # Peak at ~60s: start should be ~35s, end ~65s
            self.assertAlmostEqual(clips[0]["start"], 60.0 - 25.0, delta=3.0)
            self.assertAlmostEqual(clips[0]["end"], 60.0 + 5.0, delta=3.0)
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_04_token_tracker(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            tmp_token_file = Path(f.name)

        try:
            tracker = TokenTracker(token_file=tmp_token_file, default_quota=50000)
            status = tracker.get_status()
            self.assertEqual(status["tokens_remaining"], 50000)

            # Test cost calculation
            costs = tracker.calculate_cost(video_duration_sec=120.0, words_count=300, clip_count=3)
            # dur: 120*5 = 600
            # words: 300*2 = 600
            # clips: 3*350 = 1050
            # total = 2250
            self.assertEqual(costs["total_tokens"], 2250)

            # Deduct
            used, remaining = tracker.deduct(costs["total_tokens"])
            self.assertEqual(used, 2250)
            self.assertEqual(remaining, 47750)

            # Refill
            refilled = tracker.refill(50000)
            self.assertEqual(refilled["tokens_remaining"], 97750)
        finally:
            tmp_token_file.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
