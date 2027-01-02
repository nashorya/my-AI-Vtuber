"""Host and operator decisions, calibrated scene timing and public-mode isolation."""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import numpy as np

from directing import profile
from obs_pipe import ObsInput
from obs_check import packets, measure
from on_air import AirSession, require_air
from program import Program, Slot
from rundown import plan


def outline(programs, seconds=90, **kw):
    model = Mock()
    model.request.return_value = {
        "text": json.dumps(
            {
                "go": True,
                "title": "小双的星星",
                "category": "虚拟聊天",
                "order": programs,
                "seconds": seconds,
                **kw,
            }
        )
    }
    return plan(model, 120, [], 16)


def show():
    p = Program([Slot("talk", 40), Slot("trip", 20), Slot("outro", 10)], None)
    p.flexible = True
    p.director.layouts = profile(Path(__file__).with_name("obs-layouts.json"))
    p.director.layouts["talk"]["source"] = "local"
    return p


class HostChoice(unittest.TestCase):
    def test_local_station_limits(self):
        from rundown import configure_station

        a = SimpleNamespace(supervised=True, model=True, seconds=300, calls=36)
        configure_station(
            a, {"HER_STAGE_MAX_SECONDS": "1800", "HER_STAGE_MAX_CALLS": "140"}
        )
        self.assertEqual((a.seconds, a.calls), (1800, 140))
        with self.assertRaises(ValueError):
            configure_station(a, {"HER_STAGE_MAX_SECONDS": "3601"})

    def test_talk_only_and_free_order(self):
        _, slots, _ = outline(["talk"])
        self.assertEqual([s.scene for s in slots], ["talk", "outro"])
        self.assertEqual(sum(s.duration for s in slots), 90)
        _, slots, _ = outline(["portrait", "draw", "draw"], topics=["apple", "cat"])
        self.assertEqual(
            [s.scene for s in slots], ["talk", "portrait", "draw", "draw", "outro"]
        )
        self.assertEqual([s.topic for s in slots[2:4]], ["apple", "cat"])
        self.assertAlmostEqual(sum(s.duration for s in slots), 90)
        for seq, n in [
            (["trip"], 121),
            (["portrait"], False),
            (["private"], 90),
            ([], 90),
            (["draw"], 90),
        ]:
            with self.assertRaises(ValueError):
                outline(seq, n)

    def test_new_program_preserves_deadline(self):
        p = show()
        p.advance(4)
        p.begin_line("go:portrait")
        self.assertEqual(p.scene, "talk")
        p.finish_line()
        self.assertEqual(p.scene, "portrait")
        self.assertLessEqual(p.now + sum(s.duration for s in p.slots[p.index :]), 70)
        p.begin_line("finish")
        p.finish_line()
        self.assertEqual(p.scene, "outro")
        p.advance(p.until)
        self.assertTrue(p.stopped)

    def test_scene_and_program_are_independent(self):
        p = show()
        p.apply({"director": {"set_source": True}})
        self.assertEqual(p.director.target(p), ("talk", True))
        p.apply({"director": {"switch_scene": "trip"}})
        self.assertEqual(p.scene, "talk")
        self.assertEqual(p.director.target(p), ("trip", False))
        self.assertIsNone(p.context()["get_live_state"]["当前OBS回执"])
        p.director.acknowledge(4)
        self.assertEqual(p.context()["get_live_state"]["当前OBS回执"]["layout"], "trip")
        p.control("takeover")
        self.assertEqual(p.director.target(p), ("rest", False))
        p.control("resume")
        p.apply(
            {"director": {"set_title": {"category": "单机游戏", "title": "寻找黑猫"}}}
        )
        self.assertEqual(p.title, "寻找黑猫")
        for cmd in [
            {"switch_scene": "hidden"},
            {"set_source": 1},
            {"set_source": True},
            {"start_stream": True},
            {"set_title": {"category": "单机游戏", "title": "私聊我"}},
        ]:
            with self.assertRaises(ValueError):
                p.apply({"director": cmd})

    def test_compensate_media_buffer_except_immediate_pause(self):
        screen = SimpleNamespace(p=show(), sounds=[], n=1)
        obs = ObsInput(None, delay=3)
        obs.write = Mock()
        frame = np.zeros((1, 1))
        obs.send(frame, screen)
        screen.p.apply({"director": {"switch_scene": "draw"}})
        for i in range(2, 6):
            screen.n = i
            obs.send(frame, screen)
        self.assertEqual(obs.requests, [0, 2])
        screen.p.control("pause")
        obs.send(frame, screen)
        self.assertEqual(obs.requests, [0, 2, 10])
        obs.routes.put(3)
        with self.assertRaises(RuntimeError):
            obs.feedback()

    def test_calibration_tone_independent_of_packet_phase(self):
        colors, audio = zip(*[(list(rgb[:3]), pcm) for rgb, pcm in packets()])
        samples = np.frombuffer(b"".join(audio), dtype="<i2")
        for offset in range(0, 1000, 83):
            self.assertEqual(
                measure(np.array(colors), np.pad(samples, (offset, 0)))[
                    "pattern_frames"
                ],
                60,
            )


class BroadcastBoundaries(unittest.TestCase):
    def test_air_only_by_armed_workstation(self):
        args = {
            "supervised": True,
            "model": True,
            "autoplan": True,
            "events": True,
            "obs": True,
            "preview": False,
            "demo": False,
            "fast": False,
            "public_live": True,
            "fixture": False,
        }
        env = {
            "HER_AIR_ARMED": "one-show",
            "HER_BILI_ROOM_FILE": "settings",
            "HER_STAGE_LAYOUTS": "layouts",
            "HER_ROOM": "42",
        }
        self.assertTrue(require_air(SimpleNamespace(**args), env))
        self.assertFalse(require_air(SimpleNamespace(), env))
        for k in env:
            with self.assertRaises(ValueError):
                require_air(
                    SimpleNamespace(**args), {i: v for i, v in env.items() if i != k}
                )
        for k in args.keys() - {"public_live"}:
            with self.assertRaises(ValueError):
                require_air(SimpleNamespace(**{**args, k: not args[k]}), env)

    def test_air_serialized_and_closed(self):
        p = show()
        room = Mock()
        air = AirSession(room, lambda: False)
        self.addCleanup(air.close)
        air.begin(p)
        with self.assertRaises(RuntimeError):
            air.begin(p)
        air.verify()
        air.pending.result(2)
        p.title = "换个节目"
        air.tick(p)
        air.pending.result(2)
        air.close()
        air.close()
        self.assertEqual(
            [m[0] for m in room.mock_calls], ["start", "check", "update", "stop"]
        )

    def test_start_rejection_or_uncertainty(self):
        room = Mock()
        room.start.side_effect = RuntimeError()
        air = AirSession(room, lambda: False)
        with self.assertRaises(RuntimeError):
            air.begin(show())
        air.close()
        room.start.assert_called_once()
        room.stop.assert_called_once()


class DesktopReturn(unittest.TestCase):
    def test_cancel_while_preparing_but_do_not_interrupt_after_start(self):
        import io
        import queue
        import threading
        from unittest.mock import patch
        from studio import operator

        for running in (False, True):
            with self.subTest(running=running):
                stop, started = threading.Event(), threading.Event()
                if running:
                    started.set()
                controls = queue.SimpleQueue()
                with patch("sys.stdin", io.StringIO("/owner-back\n")):
                    operator(queue.SimpleQueue(), controls, False, stop, started)
                self.assertEqual(stop.is_set(), not running)
                self.assertEqual(controls.get_nowait(), {"control": "owner-back"})
                with patch("sys.stdin", io.StringIO("/stop\n")):
                    operator(queue.SimpleQueue(), controls, False, stop, started)
                self.assertTrue(stop.is_set())

    def test_back_keeps_playing_line_and_notifies_once(self):
        p = show()
        current = object()
        p.current = current
        p.subtitle = "我正在说话"
        p.begin_line("next")
        before = p.epoch
        p.control("owner-back")
        p.control("owner-back")
        self.assertEqual(p.epoch, before + 1)
        self.assertIsNone(p.direction)
        self.assertIs(p.current, current)
        self.assertEqual(p.subtitle, "我正在说话")
        p.current = None
        self.assertIn("场控提醒", p.context())
        self.assertEqual(p.available_actions(), ["stay", "finish"])
        p.begin_line("finish")
        p.finish_line()
        self.assertEqual(p.scene, "outro")
        self.assertNotIn("场控提醒", p.context())
        p.advance(p.until)
        self.assertTrue(p.stopped)

    def test_owner_during_game_can_finish_and_keeps_manual_control(self):
        p = show()
        p.switch(1)
        self.assertEqual(p.available_actions(), ["stay"])
        p.control("owner-back")
        self.assertEqual(p.available_actions(), ["stay", "finish"])
        p.control("takeover")
        self.assertEqual(p.available_actions(), ["stay"])
        p.control("stop")
        self.assertTrue(p.stopped)

    def test_return_does_not_start_another_segment_on_timeout(self):
        p = show()
        p.control("owner-back")
        p.advance(p.until)
        self.assertEqual(p.scene, "outro")
        p.control("owner-back")
        p.advance(p.until)
        self.assertTrue(p.stopped)
