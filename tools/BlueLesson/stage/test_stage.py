"""Run with PYTHONPATH including BlueLesson and its stage directory."""

import unittest
from copy import deepcopy
from unittest.mock import patch

import numpy as np
from idle_v3 import DIGEST
from motion import Rig, anchor, rect
from performer import checked_track
from PIL import Image
from record import FPS, finish_blink, speech
from sketchpad import Canvas


class TestEyelids(unittest.TestCase):
    def setUp(self):
        # Hold a wink through the entire take. The right eye is deliberately
        # half open so that replacing both eyes with one signal would fail.
        self.library = {
            "wink": {
                "idle_sha256": DIGEST,
                "duration_ms": 1000,
                "plan": {
                    "keys": [{"ms": 0, "EyeLOpen": 0, "EyeROpen": 0.56, "Cheek": 0.8}]
                },
            }
        }
        self.keys = [{"t": 0, "look": "rest"}, {"t": 100, "look": "rest"}]
        with patch("motion.active_model", return_value=({}, 1)):
            self.rig = Rig("talk", None, self.library)

    def sample(self, t):
        return self.rig.pose(t, None, {})[0]

    def test_expression_weight_does_not_reopen_eyelids(self):
        original = deepcopy(self.library)
        for t, weight in enumerate((0.75, 0.7, 1, 0)):
            self.rig.cue(t, 1, self.keys, "wink", weight)
            pose = self.sample(t + 0.5)
            self.assertEqual(pose["EyeLOpen"], 0 if weight else 1)
            self.assertEqual(pose["EyeROpen"], 0.56 if weight else 1)
            self.assertAlmostEqual(pose["Cheek"], 0.8 * weight)
        self.assertEqual(self.library, original)

    def test_live_override_and_idle_blink(self):
        self.keys[0]["EyeLOpen"] = 0.72
        self.rig.cue(0, 1, self.keys, "wink", 0.75)
        pose = self.sample(0.5)
        self.assertEqual((pose["EyeLOpen"], pose["EyeROpen"]), (0.72, 0.56))
        self.rig.idle = ({"EyeLOpen": ([0, 1], [0.351, 0.351])}, 1)
        pose = self.sample(0.75)
        self.assertEqual((pose["EyeLOpen"], pose["EyeROpen"]), (0.351, 0.56))

    def test_archived_stage_trace_uses_saved_mixer(self):
        with patch("motion.active_model", return_value=({}, 1)):
            legacy = Rig("talk", None, self.library, revision=6)
        legacy.cue(0, 1, self.keys, "wink", 0.75)
        pose, _ = legacy.pose(0.5, None, {})
        self.assertEqual(pose["EyeLOpen"], 0.25)
        self.assertEqual(pose["_revision"], 6)

    def test_tail_finishes_idle_blink_but_never_edits_an_authored_wink(self):
        self.rig.cue(0, 1, self.keys, "wink", 0.75)
        self.assertEqual(self.sample(0.5)["EyeLOpen"], 0)
        self.assertEqual(finish_blink(self.rig, FPS), FPS)
        self.rig.idle = ({"EyeROpen": ([0, 2, 2.1, 2.2, 3], [1, 1, .351, 1, 1])}, 3)
        self.assertEqual(finish_blink(self.rig, FPS), FPS + 7)
        self.assertEqual(self.sample(1.25)["EyeLOpen"], 0)
        self.rig.idle = ({"EyeROpen": ([0, 1], [.351, .351])}, 1)
        self.assertEqual(finish_blink(self.rig, FPS), FPS + FPS // 2)

    def test_direct_eyes_are_resolved_only_for_display(self):
        self.keys[0].update(EyeLOpen=0.2, EyeROpen=0.31)
        self.rig.cue(0, 1, self.keys)
        pose = self.sample(0.5)
        self.assertEqual((pose["EyeLOpen"], pose["EyeROpen"]), (0.15, 0.35))
        self.assertAlmostEqual(self.rig.last["EyeLOpen"], 0.2)
        self.assertAlmostEqual(self.rig.last["EyeROpen"], 0.31)

    def test_interrupted_crossfade_never_holds_two_lash_lines(self):
        self.rig.cue(0, 1, self.keys, "wink", 0.75)
        samples = [self.sample(i / 120)["EyeLOpen"] for i in range(25)]
        self.rig.cue(0.20, 1, self.keys)
        samples.extend(self.sample(0.20 + i / 120)["EyeLOpen"] for i in range(34))
        self.assertEqual(samples[24], samples[25])
        self.assertLessEqual(min(samples), 0.15)
        self.assertEqual(samples[-1], 1)
        self.assertFalse(any(0.15 < x < 0.35 for x in samples))


class TestStage(unittest.TestCase):
    def test_geometry(self):
        self.assertEqual(rect("talk", "chat"), (0, 0, 320, 600))
        self.assertEqual(rect("talk", "gift"), (1280, 0, 320, 600))
        self.assertEqual(rect("talk", "avatar"), (320, 0, 960, 900))
        self.assertEqual(rect("desktop", "avatar"), (1280, 600, 320, 300))
        self.assertEqual(rect("desktop", "banner"), (0, 810, 1280, 90))

    def test_attention_is_layout_local(self):
        self.assertLess(anchor("talk", "chat", (0.5, 0.5))[0], 0)
        self.assertGreater(anchor("talk", "gift", (0.5, 0.5))[0], 0)
        self.assertGreater(anchor("desktop", "chat", (0.5, 0.5))[0], 0)
        self.assertGreater(anchor("desktop", "chat", (0.5, 0.5))[1], 0)
        self.assertLess(anchor("desktop", "pen", (0.9, 0.3))[0], 0)
        with self.assertRaises(ValueError):
            anchor("desktop", "gift", (0.5, 0.5))

    def test_track(self):
        for field in [
            {"eyes": 1.1},
            {"AngleZ": float("nan")},
            {"command": "exec"},
            {"look": "finger"},
            {"look": "gift"},
            {"t": 0},
        ]:
            rows = [{"t": 0, "look": "chat"}, {"t": 95, "look": "pen", **field}]
            with self.assertRaises(ValueError):
                checked_track(rows, "desktop")

    def test_same_strokes_at_different_frame_rates(self):
        def fixture(n):
            page = Canvas(Image.new("RGB", (1280, 810), "white"))
            page.start(0, ["base", "bow", "game", "spark"], 1)
            for i in range(n):
                page.paint(3 * i / n)
            image, point, active = page.paint(3)
            self.assertFalse(active)
            return (image.tobytes(), point)

        self.assertEqual(fixture(7), fixture(64))

    def test_mouth(self):
        pcm = (np.sin(np.arange(24201) * 0.19) * 15000).astype("<i2").tobytes()
        signal, lip = speech(pcm)
        self.assertEqual(len(lip) * 1000, len(signal))
        self.assertTrue(np.max(lip) > 0.6)
        self.assertTrue(np.all((lip >= 0) & (lip <= 1.000001)))


if __name__ == "__main__":
    unittest.main()
