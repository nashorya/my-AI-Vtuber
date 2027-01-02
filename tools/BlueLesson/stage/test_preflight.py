"""Private studio A/V, opening ballot, status freshness and hand-off."""

import io
import json
import queue
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

import studio
from air_drill import Drill, Sample, exercise
from obs_check import measure, packets
from obs_pipe import ObsInput
from program import Program, schedule
from record import BLOCK
from rundown import AirCheck, Status, plan
from test_program import event

GOOD = dict(mode="local_recording", passed=True, public_broadcast=False)


class CalibrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows = [(list(frame[:3]), pcm) for frame, pcm in packets()]
        cls.colors = np.array([color for color, _ in rows])
        cls.samples = np.frombuffer(b"".join(p for _, p in rows), dtype="<i2")

    def test_leader_allowed(self):
        info = measure(
            np.pad(self.colors, ((13, 7), (0, 0))),
            np.pad(self.samples, (14 * BLOCK, 6 * BLOCK)),
        )
        self.assertEqual(info["pattern_frames"], 60)
        self.assertEqual(info["offset_ms"], [42, 42, 42, 42])

    def test_frozen_or_black_video(self):
        for screen in (
            self.colors * 0,
            np.tile(self.colors[30], (60, 1)),
            self.colors[:20],
        ):
            with self.assertRaises(ValueError):
                measure(screen, self.samples)

    def test_silence(self):
        with self.assertRaises(ValueError):
            measure(self.colors, self.samples * 0)

    def test_noise_or_permanent_signal(self):
        for buf in (np.tile(self.samples[16000:17000], 60), np.full(60000, 2200)):
            with self.assertRaises(ValueError):
                measure(self.colors, buf)

    def test_audio_desync(self):
        with self.assertRaises(ValueError):
            measure(self.colors, np.pad(self.samples, (BLOCK * 6, 0)))

    def test_short_final_block_never_shifts_pixel_data(self):
        sink = ObsInput(None)
        sink.write = Mock()
        sink.send(
            np.zeros((1, 1), dtype=np.uint8),
            SimpleNamespace(n=1, sounds=[(0, np.ones(25))]),
        )
        block = sink.write.call_args.args[1]
        self.assertEqual(len(block), 2000)
        self.assertEqual(block[50:], bytes(1950))

    def test_failed_check_before_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = SimpleNamespace(
                out=Path(tmp) / "take",
                obs=Path("fake"),
                demo=None,
                ready="",
                monitor=False,
                attention="",
                library="",
                calls=4,
                seconds=60,
            )
            with (
                patch.object(studio, "Blue"),
                patch.object(studio, "read", return_value={"decision": {}}),
                patch.object(studio, "load_room"),
                patch.object(studio, "preflight"),
                patch.object(
                    studio, "check_obs", side_effect=RuntimeError("obs failed")
                ),
                patch.object(studio, "StageLink") as worker,
                patch.object(studio, "operator"),
            ):
                with self.assertRaisesRegex(RuntimeError, "obs failed"):
                    studio.run(args)
                worker.assert_not_called()

    def test_supervised_eof_or_stop(self):
        for line in ("", "/stop\n"):
            event = threading.Event()
            with patch("sys.stdin", io.StringIO(line)):
                studio.operator(queue.Queue(), queue.Queue(), True, event)
            self.assertTrue(event.is_set())


class OpeningTests(unittest.TestCase):
    def test_reorder_one_program_and_preserve_total(self):
        slots = schedule(900)
        p = Program(slots, None)
        p.ingest(event("画室"))
        p.ingest(event("２"))
        p.advance(p.poll.deadline)
        p.ingest(event("猜画", "28"))
        self.assertEqual(p.context()["结果"], "探险")
        self.assertEqual(p.slots[1].scene, "trip")
        self.assertCountEqual(slots, p.slots)
        self.assertEqual(slots[1].scene, "draw")
        p.switch()
        self.assertEqual(p.scene, "trip")
        self.assertEqual(p.stats["opening_result"], 1)

    def test_tie_or_no_votes(self):
        for rows in ([], [event("探险"), event("猜画", "2")], [event("探险", "0")]):
            p = Program(schedule(60), None)
            for row in rows:
                p.ingest(row)
            p.advance(p.until)
            self.assertEqual(p.scene, "draw")

    def test_early_spoken_transition(self):
        p = Program(schedule(300), None)
        p.begin_line("next")
        p.ingest(event("猜画"))
        p.finish_line()
        self.assertEqual(p.scene, "reverse")

    def test_category_is_only_local_proposal(self):
        worker = Mock()

        def propose(value):
            worker.request.return_value = dict(
                text=json.dumps(
                    dict(
                        go=True,
                        title="一只猫",
                        category=value,
                        order=["trip", "draw", "portrait", "reverse"],
                        topics=["cat", "rabbit"],
                    )
                )
            )
            return plan(worker, 300, [], 12)

        self.assertEqual(propose("单机游戏")[2]["category"], "单机游戏")
        with self.assertRaises(ValueError):
            propose("12345")


class MonitoringTests(unittest.TestCase):
    def setUp(self):
        self.gate = AirCheck("3", "a", True)
        self.row = Status("3", "a", 1, 1, True, 1, 100, True, True)
        self.d = Drill("3", "a", 0, GOOD)

    def test_only_consecutive_valid_samples(self):
        for bad in [
            dict(video=False),
            dict(platform=2),
            dict(audio=False),
            dict(obs=False),
            dict(frames=-1),
            dict(audio=1),
        ]:
            gate = AirCheck("3", "a", True)
            gate.observe(replace(self.row, **bad), 1)
            self.assertNotEqual(
                gate.observe(replace(self.row, stamp=2, frames=6, sent=400), 2),
                "verified",
            )

    def test_stale_pair(self):
        self.gate.observe(self.row, 1)
        self.assertNotEqual(
            self.gate.observe(replace(self.row, stamp=10, frames=5, sent=900), 10),
            "verified",
        )

    def test_duplicate_invalidates_pair(self):
        self.gate.observe(self.row, 1)
        self.assertEqual(self.gate.observe(self.row, 1), "unknown")
        self.assertNotEqual(
            self.gate.observe(replace(self.row, stamp=2, frames=6, sent=400), 2),
            "verified",
        )

    def test_preflight_and_authorization(self):
        self.assertEqual(Drill("3", "a", 0, {}).confirm(1, "a", True), "blocked")
        self.assertEqual(self.d.confirm(1, "wrong", True), "blocked")
        self.assertEqual(Drill("3", "a", 0, GOOD).confirm(1, "a", False), "blocked")

    def test_expiry_and_missing_receipts(self):
        self.assertEqual(self.d.confirm(30, "a", True), "expired")
        d = Drill("3", "a", 0, GOOD)
        d.confirm(1, "a", True)
        self.assertEqual(d.tick(16), "manual_check")

    def test_operator_keeps_control(self):
        self.d.confirm(1, "a", True)
        s = Sample("obs", 3, "3", "a", (True, 6, 40), True)
        self.assertEqual(self.d.feed(s, 3), "handoff")
        self.assertEqual(self.d.feed(replace(s, takeover=False), 4), "handoff")

    def test_pre_confirmation_samples_not_reused(self):
        self.d.confirm(4, "a", True)
        for t in (2, 4):
            for name, data in [
                ("room", (1,)),
                ("playback", (True, True)),
                ("obs", (True, 4 * t, 500 * t)),
            ]:
                self.d.feed(Sample(name, t, "3", "a", data), 4)
        self.assertEqual(self.d.phase, "checking")

    def test_local_full_drill(self):
        self.assertEqual(
            [r["state"] for r in exercise(GOOD)["history"]],
            [
                "confirm",
                "checking",
                "verified",
                "intermission",
                "verified",
                "intermission",
                "verified",
                "closing",
                "closed",
            ],
        )


class RecordingTests(unittest.TestCase):
    def setUp(self):
        from obs_audit import check

        self.check = check
        self.summary = dict(
            fixture=True,
            public_broadcast=False,
            turns=[],
            frames=24 * 10,
            events=dict(finished=1),
            timeline=[dict(event="play_start", frame=i * 24) for i in (1, 4, 7)],
        )
        self.notes = [np.random.default_rng(i).uniform(0.01, 0.1, 85) for i in range(3)]
        self.track = np.zeros(500)
        for i, s in enumerate(self.notes):
            start = (1 + 3 * i) * 50
            self.track[start : start + len(s)] = s
        self.video = np.full(40, 124)

    def result(self):
        return self.check(self.video, self.track, self.notes, self.summary)

    def test_archive_matches_all_segments(self):
        self.assertTrue(self.result()["passed"])

    def test_missing_middle_phrase(self):
        self.track[200:285] = 0
        self.assertIn("voice_2", self.result()["issues"])

    def test_extra_audio(self):
        self.track[450:460] = 0.09
        self.assertIn("unexpected_sound", self.result()["issues"])

    def test_black_gap_and_truncated_media(self):
        self.video[12:17] = 0
        self.assertIn("black_frame", self.result()["issues"])
        self.video = self.video[:-10]
        self.assertIn("duration", self.result()["issues"])

    def test_recorded_live_conversation_is_not_a_demo(self):
        self.summary["turns"] = [{}]
        with self.assertRaises(ValueError):
            self.result()

    def test_long_run_outro_and_required_events(self):
        from endurance import lineup, review

        total = sum(slot.duration for slot in lineup())
        self.assertEqual(total, 1800)
        self.assertFalse(review(dict(events=dict(finished=1), frames=43200))["passed"])
