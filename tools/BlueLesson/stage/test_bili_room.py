"""All transport calls have synthetic responses. No account or SDK required."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bili_room import BiliRoom, RoomError


class Fake:
    def __init__(self):
        self.info = {"room_id": 1, "uid": 2, "live_status": 0, "live_start_time": 0}
        self.result = {
            "change": 1,
            "rtmp": {"addr": "rtmps://push.example/live/", "code": "stream-private"},
        }
        self.uid = 2
        self.calls = []
        self.ignore = set()
        self.timeout = set()

    def call(self, op, **data):
        self.calls.append(op)
        if op == "identity":
            return {"mid": self.uid}
        if op == "read":
            return {"room_info": dict(self.info)}
        if op in self.ignore:
            return {}
        if op == "update":
            self.info.update(data)
        elif op == "start":
            self.info.update(live_status=1, live_start_time=int(time.time()), **data)
        elif op == "stop":
            self.info["live_status"] = 0
        else:
            raise AssertionError(op)
        if op in self.timeout:
            raise TimeoutError("stream-private")
        return self.result if op == "start" else {}


class RoomTests(unittest.TestCase):
    def setUp(self):
        self.fake = Fake()
        self.areas = {"互动绘画": 30, "虚拟聊天": 40, "单机游戏": 50}
        self.room = BiliRoom(1, 2, self.areas, self.fake)
        sleep = patch("bili_room.time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def start(self):
        return self.room.start("海边画室", "互动绘画")

    def test_local_config(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("bili_room._Sdk", return_value=self.fake),
        ):
            cfg = Path(tmp) / "room.json"
            key = Path(tmp) / "auth.json"
            cfg.write_text(
                json.dumps(
                    {
                        "uid": 2,
                        "room_id": 1,
                        "areas": self.areas,
                        "credentials": "auth.json",
                    }
                )
            )
            key.write_text(
                json.dumps({"sessdata": "test", "bili_jct": "test", "dedeuserid": "2"})
            )
            key.chmod(0o600)
            self.assertEqual(BiliRoom.from_file(cfg).room_id, 1)
            self.assertFalse(self.fake.calls)
            key.write_text(
                json.dumps({"sessdata": "test", "bili_jct": "test", "dedeuserid": "3"})
            )
            with self.assertRaises(RoomError):
                BiliRoom.from_file(cfg)

    def test_start_update_stop(self):
        self.assertEqual(self.start(), ("rtmps://push.example/live/", "stream-private"))
        self.assertTrue(self.room.check())
        self.assertEqual(self.fake.info["title"], "海边画室")
        self.room.update("小鱼冒险", "单机游戏")
        self.assertEqual(self.fake.info["area_id"], 50)
        self.assertEqual(self.fake.info["title"], "小鱼冒险")
        self.assertTrue(self.room.stop())
        self.assertTrue(self.room.stop())
        with self.assertRaises(RoomError):
            self.start()
        self.assertEqual(self.fake.calls.count("start"), 1)
        self.assertEqual(self.fake.calls.count("stop"), 1)

    def test_foreign_room_and_replay(self):
        for item in (
            {"room_id": 4},
            {"uid": 4},
            {"live_status": 1},
            {"live_status": 2},
            {"live_status": False},
            {"is_locked": True},
        ):
            with self.subTest(item=item):
                self.fake.info.update(room_id=1, uid=2, live_status=0)
                self.fake.info.update(item)
                with self.assertRaises(RoomError):
                    self.start()
        self.assertNotIn("start", self.fake.calls)

    def test_identity(self):
        self.fake.uid = 5
        with self.assertRaises(RoomError):
            self.start()
        self.assertEqual(self.fake.calls, ["identity"])

    def test_replaced_session(self):
        self.start()
        self.fake.info["live_start_time"] += 1
        for f in [
            self.room.stop,
            self.room.check,
            lambda: self.room.update("新版", "虚拟聊天"),
        ]:
            with self.assertRaises(RoomError):
                f()
        self.assertNotIn("stop", self.fake.calls)
        self.assertEqual(self.fake.calls.count("update"), 1)

    def test_already_closed(self):
        self.start()
        self.fake.info["live_status"] = 0
        self.assertTrue(self.room.stop())
        self.assertNotIn("stop", self.fake.calls)

    def test_no_ack_does_not_claim_existing_session(self):
        self.fake.result["change"] = 0
        with self.assertRaises(RoomError):
            self.start()
        with self.assertRaises(RoomError):
            self.room.stop()
        self.assertNotIn("stop", self.fake.calls)

    def test_unconfirmed_metadata_rolls_back(self):
        self.fake.ignore.add("update")
        with self.assertRaises(RoomError):
            self.start()
        self.assertEqual(self.fake.calls.count("stop"), 1)

    def test_malformed_push_data(self):
        self.fake.result["rtmp"]["addr"] = "file:///C:/danger"
        with self.assertRaises(RoomError):
            self.start()
        self.assertEqual(self.fake.calls.count("stop"), 1)

    def test_missing_stop_ack(self):
        self.start()
        self.fake.ignore.add("stop")
        for _ in range(2):
            with self.assertRaises(RoomError):
                self.room.stop()
        self.assertEqual(self.fake.calls.count("stop"), 1)

    def test_no_duplicate_start_or_response_leak(self):
        self.fake.timeout.add("start")
        for _ in range(2):
            with self.assertRaises(RoomError) as exc:
                self.start()
            self.assertNotIn("stream-private", str(exc.exception))
        self.assertEqual(self.fake.calls.count("start"), 1)

    def test_clock_conflict_never_takes_control(self):
        self.fake.result["start_time"] = 1
        with self.assertRaises(RoomError):
            self.start()
        with self.assertRaises(RoomError):
            self.room.stop()
        self.assertNotIn("stop", self.fake.calls)

    def test_stop_timeout_does_not_duplicate(self):
        self.start()
        self.fake.timeout.add("stop")
        with self.assertRaises(RoomError):
            self.room.stop()
        self.assertTrue(self.room.stop())
        self.assertEqual(self.fake.calls.count("stop"), 1)

    def test_privacy_check_before_calls(self):
        for title, category in [
            ("验证码", "互动绘画"),
            ("OK", "invalid"),
            ("", "单机游戏"),
        ]:
            with self.assertRaises(RoomError):
                self.room.start(title, category)
        self.assertFalse(self.fake.calls)
