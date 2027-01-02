"""Offline stage tests. Never contact AGY, Fish or a live room."""

import io
import queue
import tempfile
import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from interactive import Conversation, FrameSink, demo, keyboard, message
from panels import Panels
from record import FPS, SPEECH_GAP, Recording, speech


def keys(target, cheek=0):
    return [{"t": 0, "look": target, "Cheek": cheek}, {"t": 100, "look": target}]


def response(pcm=None):
    if pcm is None:
        pcm = (np.sin(np.arange(96000) * 0.13) * 13500).astype("<i2").tobytes()
    return {
        "decision": {
            "keys": keys("chat", 0.8),
            "text": "一条回复",
            "take": None,
            "weight": 0,
            "draw": [],
        }
    }, pcm


class TestInteraction(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.room = Image.new("RGB", (1600, 900))
        with patch("motion.active_model", return_value=({}, 1)):
            self.take = Recording(
                self.root,
                None,
                "talk",
                {},
                None,
                self.room,
                {"read": keys("chat"), "gift": keys("gift", 0.1)},
            )
        self.jobs = {}
        self.history = {}

        def prepare(e, history):
            self.history[e["id"]] = history
            job = self.jobs[e["id"]] = Future()
            return job

        self.chat = Conversation(self.take, prepare)
        self.first = message("汽水 来聊天", 1)
        self.gift = message("/gift 月牙 星星礼盒 × 1", 2)
        self.last = message("阿栗 还有我", 3)

    def speak(self):
        self.chat.receive(self.first)
        self.chat.advance()
        self.jobs[1].set_result(response())
        self.chat.advance()

    def test_speaking_does_not_block_new_messages(self):
        self.speak()
        end = self.take.voice_end
        self.take.frame = 10
        self.chat.receive(self.gift)
        self.chat.receive(self.gift)
        self.chat.receive(self.last)
        self.chat.advance()
        self.assertEqual(len(self.take.panels.gifts), 1)
        self.assertEqual(len(self.take.panels.logs), 2)
        self.assertEqual(self.history[2], [["来聊天", "一条回复"]])
        self.jobs[2].set_result(response())
        self.take.frame = end + SPEECH_GAP - 1
        self.chat.advance()
        self.assertNotIn(3, self.jobs)
        self.assertEqual(len(self.take.sounds), 1)
        self.take.frame += 1
        self.chat.advance()
        self.assertEqual(self.take.sounds[1][0], end + SPEECH_GAP)
        self.assertEqual(self.take.panels.focus_id, 2)
        self.chat.advance()
        self.jobs[3].set_result(response())
        self.take.frame = self.take.voice_end + SPEECH_GAP
        self.chat.advance()
        self.assertEqual(
            [r["reply_to"] for r in self.take.tape if r["kind"] == "respond"], [1, 2, 3]
        )
        self.assertFalse(self.chat.drained())
        self.take.frame = self.take.voice_end
        self.assertTrue(self.chat.drained())

    def test_glance_keeps_face_and_speech_then_returns(self):
        self.speak()
        self.take.frame = 12
        original = self.take.vocal
        self.chat.receive(self.gift)
        self.assertIs(self.take.vocal, original)
        p, aim = self.take.rig.pose(1, 0.6, {})
        self.assertEqual(aim, "gift")
        self.assertAlmostEqual(p["Cheek"], 0.8)
        self.assertGreater(p["MouthOpenY"], 0.4)
        self.take.frame += 3 * FPS
        self.take.present()
        self.assertEqual(self.take.panels.focus_id, 1)
        self.assertEqual(self.take.rig.pose(self.take.frame / FPS, 0.2, {})[1], "chat")

    def test_silence_and_error_are_not_history(self):
        for event in [self.first, self.gift, self.last]:
            self.chat.receive(event)
        self.chat.advance()
        self.jobs[1].set_result(response(bytes(30000)))
        self.chat.advance()
        self.chat.advance()
        self.jobs[2].set_exception(TimeoutError())
        self.chat.advance()
        self.chat.advance()
        self.assertEqual(self.history[3], [])
        self.assertEqual([e["id"] for e in self.chat.failed], [1, 2])
        self.assertEqual(self.take.sounds, [])
        self.jobs[3].set_result(response())
        self.chat.advance()
        self.assertEqual(self.chat.history, [["还有我", "一条回复"]])
        self.assertFalse((self.root / "voice-1.pcm").exists())

    def test_desktop_gift_and_focus_are_on_existing_feed(self):
        panel = Panels("desktop", self.room)
        for i in range(6):
            panel.message(0, dict(self.gift, id=i + 1))
        self.assertEqual(len(panel.gifts), 0)
        panel.focus_id = 2
        self.assertEqual(
            [e["id"] for _, e in panel.visible(panel.logs, 1, 3)], [2, 5, 6]
        )
        _, targets = panel.present(1)
        self.assertIn("pen", targets)
        self.assertLess(targets["chat"][1], 0.4)
        self.assertNotIn("gift", targets)
        panel.focus_id = 6
        self.assertGreater(panel.present(1)[1]["chat"][1], 0.7)

    def test_keyboard_stops_and_does_not_execute_commands(self):
        q = queue.Queue()
        with patch(
            "sys.stdin",
            io.StringIO("汽水 来聊天\n/gift 月牙 星星礼盒 × 1\n/end\n阿栗 还有我\n"),
        ):
            keyboard(q)
        self.assertEqual(
            [q.get_nowait() for _ in range(3)], [self.first, self.gift, None]
        )
        self.assertTrue(q.empty())
        for s in ["无人", "/open test", "人 " + "长" * 31, "/gift 月月", "我 消息\x00"]:
            with self.assertRaises(ValueError):
                message(s, 1)

    def test_bad_demo_and_silent_buffers_do_not_hang(self):
        row = {"event": self.first, "frame": 2, "ready": 4}
        for rows in ([row, row], [dict(row, ready=1)], [dict(row, ready=180 * FPS)]):
            with self.assertRaises(ValueError):
                demo(self.take, self.root, rows)
        for data in [b"", b"\x00", np.full(24000, 119, dtype="<i2").tobytes()]:
            with self.assertRaises(ValueError):
                speech(data)

    def test_closing_demo_finishes_accepted_reply_without_accepting_more(self):
        decision, pcm = response()
        (self.root / "voice-1.pcm").write_bytes(pcm)
        chat, poll = demo(
            self.take,
            self.root,
            [
                {
                    "event": self.first,
                    "frame": 0,
                    "ready": 12,
                    "decision": decision["decision"],
                },
                {
                    "event": self.last,
                    "frame": 4,
                    "ready": 13,
                    "decision": decision["decision"],
                },
            ],
        )
        self.assertFalse(poll(chat))
        chat.advance()
        self.take.frame = 4
        self.assertTrue(poll(chat, True))
        self.assertFalse(chat.drained())
        self.take.frame = 12
        poll(chat, True)
        chat.advance()
        self.assertEqual(chat.seen, {1})
        self.assertEqual(self.take.speaking_to, 1)
        self.take.frame = self.take.voice_end
        self.assertTrue(chat.drained())

    def test_sink_surfaces_failed_encode(self):
        from concurrent.futures import ThreadPoolExecutor

        pipe = io.BytesIO()
        with ThreadPoolExecutor(1) as executor:
            out = FrameSink(pipe, executor)
            out.write(b"first")
            out.write(b"second")
            out.flush()
            self.assertEqual(pipe.getvalue(), b"firstsecond")
            pipe.close()
            out.write(b"third")
            with self.assertRaises(ValueError):
                out.flush()


if __name__ == "__main__":
    unittest.main()
