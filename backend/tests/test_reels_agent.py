"""Unit tests for the Reels Editing Agent (offline planner, validation, and sanitization)."""

import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from pipeline.reels_agent import (
    _extract_json_object,
    _sanitize_sound_layer,
    _sanitize_style_patch,
    _sanitize_text_layer,
    plan_auto_reel_edit,
    run_studio_agent,
)


class TestReelsAgent(unittest.TestCase):
    def test_extract_json_object_with_markdown_fence(self):
        raw = '```json\n{"reply": "ok", "summary": ["trimmed"], "style": {"template": "split_screen"}}\n```'
        parsed = _extract_json_object(raw)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["reply"], "ok")

    def test_sanitizers_clamp_and_filter_invalid_values(self):
        txt = _sanitize_text_layer(
            {"text": "BRO WHAT", "start": -5, "end": 999, "x": 2.0, "y": -1.0, "size": 999, "color": "bad"},
            clip_len=12.0,
            z_idx=1,
        )
        self.assertIsNotNone(txt)
        self.assertEqual(txt["start"], 0.0)
        self.assertEqual(txt["end"], 12.0)
        self.assertEqual(txt["x"], 0.9)
        self.assertEqual(txt["y"], 0.06)
        self.assertEqual(txt["size"], 180)
        self.assertEqual(txt["color"], "#FFFFFF")

        sfx_alias = _sanitize_sound_layer({"kind": "vine_boom", "at": 50.0, "volume": 5.0}, clip_len=10.0)
        self.assertIsNotNone(sfx_alias)
        self.assertEqual(sfx_alias["kind"], "bass_drop")
        self.assertEqual(sfx_alias["at"], 9.9)
        self.assertEqual(sfx_alias["volume"], 1.5)

        self.assertIsNone(_sanitize_sound_layer({"kind": "nonexistent_sfx", "at": 1.0}, clip_len=10.0))

        style_patch = _sanitize_style_patch(
            {
                "template": "invalid_tpl",
                "subtitle_style": "hormozi",
                "music_mood": "hype",
                "bg_music": True,
                "highlight_color": "#FFE600",
            }
        )
        self.assertNotIn("template", style_patch)
        self.assertEqual(style_patch["subtitle_style"], "hormozi")
        self.assertEqual(style_patch["music_mood"], "hype")
        self.assertTrue(style_patch["bg_music"])

    def test_auto_reel_polish_offline_adds_sfx_and_hook(self):
        words = [
            {"word": "WAIT", "start": 0.2, "end": 0.5},
            {"word": "WHAT", "start": 0.6, "end": 1.0},
            {"word": "CRASHED!", "start": 4.2, "end": 4.9},
        ]
        plan = plan_auto_reel_edit(
            video_path="",
            start_time=0.0,
            duration=10.0,
            words=words,
            hl={"source": "ai_highlight", "title": "Huge crash"},
            reel_format=False,
            has_hook_title=False,
            ai_provider="local",
        )
        self.assertEqual(plan["provider_used"], "offline")
        self.assertTrue(len(plan["sounds"]) >= 2)
        self.assertTrue(len(plan["texts"]) == 1)

    def test_studio_agent_offline_instruction_builds_patch(self):
        state = {
            "trim": [0.0, 12.0],
            "source_dur": 20.0,
            "style": {"template": "blurred_bg", "subtitle_style": "minimalist", "bg_music": False, "reel_format": False},
            "music_volume": 0.25,
            "texts": [],
            "pictures": [],
            "sounds": [],
            "words": [
                {"word": "Look", "start": 1.4, "end": 1.7},
                {"word": "at", "start": 1.8, "end": 2.0},
                {"word": "this", "start": 2.1, "end": 2.4},
                {"word": "boom!", "start": 6.0, "end": 6.5},
            ],
        }
        res = run_studio_agent(
            clip_id="demo_clip",
            instruction='Tighten dead air, add "BRO WHAT" at top, add boom at 6s, switch to hormozi and hype music',
            state=state,
            ai_provider="local",
        )
        self.assertEqual(res["provider_used"], "offline")
        patch = res["patch"]
        self.assertEqual(patch["style"]["subtitle_style"], "hormozi")
        self.assertTrue(patch["style"]["bg_music"])
        self.assertEqual(patch["style"]["music_mood"], "hype")
        self.assertTrue(any(s["kind"] == "bass_drop" and abs(s["at"] - 6.0) < 0.2 for s in patch["sounds"]))
        self.assertTrue(any(t["text"] == "BRO WHAT" for t in patch["texts"]))


if __name__ == "__main__":
    unittest.main()
