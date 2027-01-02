"""Host decisions at time, consent and playback boundaries."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import studio
from presenter import Presenter
from rundown import fits, plan, stage_lease, window_bounds
from showboard import Surface
from test_program import Link, event, show
from showcase import UMBRELLA


class AdmissionTests(unittest.TestCase):
    def test_colab_requires_explicit_mode_and_never_allocates_for_fixtures(self):
        args = SimpleNamespace(demo=None, fixture=False)
        with patch.dict(os.environ, BLUE_STAGE_COLAB="0"):
            self.assertFalse(studio.colab_enabled(args))
        with patch.dict(os.environ, BLUE_STAGE_COLAB="1"):
            self.assertTrue(studio.colab_enabled(args))
            args.fixture = True
            self.assertFalse(studio.colab_enabled(args))
            args.demo, args.fixture = "demo", False
            self.assertFalse(studio.colab_enabled(args))

    def test_before_window_never_opens_transport_or_gl(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = SimpleNamespace(
                out=Path(tmp) / "stage",
                demo=None,
                calls=6,
                seconds=60,
                window=("2000-05-01T11:00:00+08:00", "2000-05-01T12:00:00+08:00"),
            )
            with (
                patch.object(studio, "StageLink") as link,
                patch.object(studio, "Blue") as blue,
            ):
                studio.run(args)
            link.assert_not_called()
            blue.assert_not_called()
            self.assertEqual(
                json.loads((args.out / "decision.json").read_text())["reason"],
                "outside_window",
            )

    def test_busy_release_and_no_stale_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with stage_lease(tmp):
                with self.assertRaises(RuntimeError):
                    with stage_lease(tmp):
                        self.fail()
            with stage_lease(tmp):
                pass

    def test_timezone_and_cutoff(self):
        with self.assertRaises(ValueError):
            window_bounds(("2026-12-01T12:00", "2026-12-01T13:00"))
        start, end = window_bounds(("2026-12-01T12:00+08:00", "2026-12-01T04:01Z"))
        with patch("rundown.time.time", return_value=start):
            self.assertTrue(fits((start, end), 60, 1))
            self.assertFalse(fits((start, end), 61, 1))

    def test_decline_preserves_call_usage(self):
        worker = SimpleNamespace(
            request=lambda **kwargs: dict(
                text='{"go":false}', usage={"input_tokens": 40}
            )
        )
        rows = []
        self.assertIsNone(plan(worker, 300, [], 6, record=rows))
        self.assertEqual(rows[0]["usage"]["input_tokens"], 40)
        self.assertEqual(rows[0]["outcome"], "declined")
        self.assertNotIn("text", rows[0])


class PlaybackTests(unittest.TestCase):
    def make(self, p):
        link = Link()
        host = Presenter(p, {"01-50": {"emotion": "开心"}}, link)
        host.hold_preview = True
        self.addCleanup(host.close)
        board = Surface(p)
        host.check(board)
        host.job.result(1)
        host.check(board)
        self.assertTrue(p.awaiting_play)
        return link, host, board

    def test_resume_alone_is_not_permission_to_speak(self):
        p = show()
        link, host, board = self.make(p)
        p.control("resume")
        host.check(board)
        self.assertEqual(len(link.data), 1)
        p.control("play")
        host.check(board)
        host.job.result(1)
        self.assertEqual(link.data[-1]["op"], "voice")

    def test_reveal_disposes_unplayed_hints_without_locking_next_line(self):
        p = show()
        link, host, board = self.make(p)
        p.ingest(event("我猜是黑猫"))
        p.control("hold")
        host.check(board)
        self.assertFalse(p.awaiting_play)
        self.assertEqual(host.metrics[-1]["outcome"], "cancelled")
        self.assertEqual(len(link.data), 1)
        p.control("play")
        self.assertIsNotNone(p.select())

    def test_updated_drawing_revokes_old_guess_before_synthesis(self):
        p = show("reverse")
        p.ingest(event("我来画"))
        r = p.reverse
        r.submit(r.ticket, 0, UMBRELLA[:2], 0)
        p.control("approve 1")
        link, host, board = self.make(p)
        r.submit(r.ticket, 0.5, UMBRELLA[2:], 1)
        p.advance(0.5)
        host.check(board)
        self.assertEqual(host.metrics[-1]["outcome"], "cancelled")
        self.assertEqual(len(link.data), 1)
        self.assertEqual(r.status, "等待预览")
        self.assertEqual(len(r.visible), 2)
        self.assertIsNone(p.select())
        self.assertEqual(p.stats["host_failure"], 0)


@unittest.skipUnless(
    os.getenv("BLUE_TEST_SESSIONS") == "1",
    "needs packaged work directory, GL and FFmpeg",
)
class SameProcessTests(unittest.TestCase):
    def test_final_call_then_second_recording(self):
        from simulate import run

        attention = Path(os.environ.get("BLUE_TEST_ATTENTION", "attention.json"))
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp) / "two", attention, calls=2)
            run(Path(tmp) / "one", attention, limit=1)
