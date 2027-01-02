import unittest
from unittest.mock import patch

import lesson
from rig import REST, compile_frames, sample


class DirectControlTests(unittest.TestCase):
    def setUp(self):
        self.plan = dict(emotion="test", intensity=62, intent="AngleX=20",
                         keys=[dict(ms=100, AngleX=20), dict(ms=300, BrowLY=-1),
                               dict(ms=2400, AngleX=-15)])

    def test_metadata_never_drives_pose(self):
        frames = compile_frames(self.plan)
        self.assertEqual(frames, compile_frames(dict(self.plan, intensity=1, emotion="other")))
        self.assertEqual(sample(frames, 0), REST)
        self.assertEqual(sample(frames, 200)["AngleX"], 20)
        self.assertEqual(sample(frames, 200)["BrowLY"], -.5)
        self.assertEqual(sample(frames, 2400)["AngleX"], -15)
        self.assertEqual(sample(frames, 3000), REST)

    def test_rejects_invalid_inputs(self):
        for edits in (dict(ms=90), dict(AngleY=35), dict(BrowLY=float("nan")),
                      dict(BodyAngleZ=True), dict(gesture="wave")):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                keys = list(self.plan["keys"])
                keys[1] = keys[1] | edits
                compile_frames(dict(self.plan, keys=keys))

    @patch("lesson.read")
    @patch("lesson.ask")
    def test_review_uses_movie_not_keys(self, ask, read):
        read.return_value = {"answer": self.plan}
        ask.return_value = {"seen": False, "appropriate": True}
        with self.assertRaises(ValueError):
            lesson.review("turn")
        _, prompt, videos = ask.call_args.args
        self.assertEqual(videos, ["turn.mp4"])
        self.assertNotIn("AngleX", prompt)

    @patch("lesson.read")
    @patch("lesson.ask")
    def test_no_moving_goalposts(self, ask, read):
        read.return_value = {"answer": self.plan}
        ask.return_value = dict(self.plan, intensity=2)
        with self.assertRaisesRegex(ValueError, "target changed"):
            lesson.practice(None, "test", {"appropriate":False})

    def test_extended_timing_is_explicit(self):
        self.plan["keys"][-1]["ms"] = 6780
        with self.assertRaises(ValueError):
            compile_frames(self.plan)
        frames = compile_frames(dict(self.plan, duration_ms=7000))
        self.assertEqual(sample(frames, 6780)["AngleX"], -15)
        self.assertEqual(sample(frames, 7000), REST)
        self.assertIn("6800ms", lesson.instructions(7))
        self.assertIn("2800ms", lesson.instructions())
