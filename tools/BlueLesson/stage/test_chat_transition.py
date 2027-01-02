"""Late talk replies under the stage clock. No live room or model calls."""

import base64
import json
import threading
import unittest

from presenter import Presenter
from program import Program, Slot


class PendingChat(unittest.TestCase):
    def start(self, *, listener=True, preview=False, scene="talk", remaining=9):
        stage = Program([Slot(scene, 30), Slot("outro", 16)], None)
        stage.director.air = True
        stage.advance(30 - remaining)
        if listener:
            stage.ingest(
                {
                    "source": "openblive",
                    "uid": "9",
                    "mid": "hello",
                    "sender": "小雨",
                    "text": "窗边有朵云",
                }
            )
        gate = threading.Event()
        called = threading.Event()
        ops = []

        class Offline:
            def request(self, **data):
                ops.append(data["op"])
                if data["op"] == "think":
                    called.set()
                    gate.wait(2)
                    line = {
                        "text": "你好呀，欢迎来海边吹吹风。",
                        "take": "07-50",
                        "weight": 0.7,
                        "keys": [{"look": "chat", "t": 0}, {"look": "rest", "t": 100}],
                        "flow": "stay",
                    }
                    return {"text": json.dumps(line), "dt": 13.498}
                return {"pcm": base64.b64encode(b"\x00\x10" * 8000).decode(), "dt": 1.4}

        presenter = Presenter(stage, {"07-50": {"emotion": "开心"}}, Offline())
        presenter.hold_preview = preview
        self.addCleanup(presenter.close)
        self.addCleanup(gate.set)
        presenter.check(None)
        self.assertTrue(called.wait(1))
        return stage, presenter, gate, ops

    def test_9_seconds_left_model_took_13498_ms(self):
        stage, host, gate, ops = self.start()
        stage.advance(30.01)
        self.assertEqual(stage.scene, "talk")
        gate.set()
        host.job.result(1)
        stage.advance(34.498)
        host.check(None)
        host.job.result(1)
        stage.advance(35.898)
        _, _, turn = host.check(None)
        self.assertEqual(turn["outcome"], "started")
        self.assertEqual(turn["transition_wait_s"], 5.898)
        self.assertEqual(ops, ["think", "voice"])
        stage.current = 1000
        stage.advance(38)
        self.assertEqual(stage.scene, "talk")
        stage.current = None
        stage.advance(38.1)
        self.assertEqual(stage.scene, "outro")
        self.assertEqual(stage.stats["audience_started"], 1)

    def test_deadline_during_synthesis(self):
        stage, host, gate, ops = self.start()
        gate.set()
        host.job.result(1)
        stage.advance(29.9)
        host.check(None)
        host.job.result(1)
        stage.advance(32)
        self.assertIsNotNone(host.check(None))
        self.assertEqual(ops, ["think", "voice"])

    def test_wait_is_bounded(self):
        stage, host, gate, ops = self.start(remaining=1)
        stage.advance(44.99)
        self.assertEqual(stage.scene, "talk")
        stage.advance(45)
        self.assertEqual(stage.scene, "outro")
        gate.set()
        host.job.result(1)
        host.cancel_pending()
        self.assertEqual(ops, ["think"])

    def test_no_grace_for_idle_host_or_preview(self):
        for kwargs in ({"listener": False}, {"preview": True}):
            stage, *_ = self.start(**kwargs)
            stage.advance(30)
            self.assertEqual(stage.scene, "outro")

    def test_control_has_priority(self):
        for action in (
            "skip",
            "end",
            "stop",
            "mute",
            "takeover",
            "clear",
            "pause",
            "owner-back",
        ):
            with self.subTest(action=action):
                stage, host, gate, ops = self.start()
                stage.advance(31)
                stage.control(action)
                self.assertFalse(stage.waiting_for_reply())
                gate.set()
                host.job.result(1)
                host.cancel_pending()
                self.assertEqual(ops, ["think"])

    def test_queue_expires_without_leaking_into_next_slot(self):
        stage = Program([Slot("talk", 90), Slot("outro", 16)], None)
        first = {
            "source": "openblive",
            "uid": "9",
            "mid": "1",
            "sender": "小雨",
            "text": "你好",
        }
        stage.ingest(first)
        stage.advance(17)
        self.assertIn("新消息", stage.select()[2])
        stage.ingest({**first, "mid": "2"})
        stage.advance(48)
        self.assertEqual(stage.select(), None)
        self.assertEqual(stage.stats["chat_expired"], 1)
        stage.ingest({**first, "mid": "3"})
        stage.control("skip")
        self.assertFalse(stage.messages)
