"""
Unit test suite for Active Speaker Face Tracking and Silence & Filler Trimming.
"""
import unittest
import sys
import tempfile
import numpy as np
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from pipeline.face_tracker import FaceTracker
from pipeline.silence_remover import (
    compute_keep_intervals,
    remap_words_timestamps,
    detect_filler_word_intervals,
)


class TestReframingAndSilence(unittest.TestCase):
    def test_01_face_tracker_initialization(self):
        tracker = FaceTracker()
        # Verify tracker initializes without crashing
        dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
        res = tracker.detect_face_in_frame(dummy_frame)
        # On a completely black frame, no face should be detected
        self.assertIsNone(res)

    def test_02_detect_filler_words(self):
        words = [
            {"word": "Hey", "start": 0.0, "end": 0.4},
            {"word": "um", "start": 0.8, "end": 1.2},
            {"word": "look", "start": 1.5, "end": 1.8},
            {"word": "at", "start": 1.85, "end": 2.0},
            {"word": "uh", "start": 2.4, "end": 2.8},
            {"word": "this", "start": 3.0, "end": 3.3},
        ]
        fillers = detect_filler_word_intervals(words, min_filler_duration=0.2)
        # Should detect 'um' (0.8-1.2) and 'uh' (2.4-2.8)
        self.assertEqual(len(fillers), 2)
        self.assertEqual(fillers[0], (0.8, 1.2))
        self.assertEqual(fillers[1], (2.4, 2.8))

    def test_03_compute_keep_intervals(self):
        # 10s video with dead air cuts at (2.0-3.5) and (6.0-7.0)
        cuts = [(2.0, 3.5), (6.0, 7.0)]
        keeps = compute_keep_intervals(total_duration=10.0, cut_intervals=cuts)
        # Keep intervals should be: [0.0, 2.0], [3.5, 6.0], [7.0, 10.0]
        self.assertEqual(len(keeps), 3)
        self.assertEqual(keeps[0], (0.0, 2.0))
        self.assertEqual(keeps[1], (3.5, 6.0))
        self.assertEqual(keeps[2], (7.0, 10.0))

    def test_04_remap_words_timestamps(self):
        words = [
            {"word": "HELLO", "start": 0.5, "end": 1.0},
            {"word": "WORLD", "start": 4.0, "end": 4.5},
        ]
        # Video with cut between 2.0 and 3.5 (1.5s trimmed)
        keeps = [(0.0, 2.0), (3.5, 6.0)]
        remapped = remap_words_timestamps(words, keeps)

        self.assertEqual(len(remapped), 2)
        # "HELLO" was in first keep segment [0, 2.0] -> unchanged start=0.5
        self.assertEqual(remapped[0]["word"], "HELLO")
        self.assertEqual(remapped[0]["start"], 0.5)

        # "WORLD" was at 4.0s (0.5s after 3.5s). First segment was 2.0s long.
        # New timestamp should be 2.0 + (4.0 - 3.5) = 2.5s!
        self.assertEqual(remapped[1]["word"], "WORLD")
        self.assertAlmostEqual(remapped[1]["start"], 2.5, places=1)


if __name__ == "__main__":
    unittest.main()
