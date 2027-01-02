"""Synthetic Studio profile responses. No connection to a real room."""

import os
import unittest
from unittest.mock import patch

import openblive_room as studio
from bili_room import RoomError


class StudioProfileTest(unittest.TestCase):
    def setUp(self):
        self.room = studio.StudioRoom(1, 2, {"互动绘画": 627, "虚拟聊天": 371})
        self.room.claim = self.fail
        self.enterContext(
            patch.dict(os.environ, HER_AIR_ARMED="one-show", HER_ROOM="1")
        )
        self.enterContext(patch.object(self.room, "_offline"))
        self.enterContext(patch.object(self.room, "_owned"))
        self.enterContext(patch.object(studio, "check_studio_settings"))
        self.enterContext(patch.object(studio, "check_network"))
        self.rpc = self.enterContext(patch.object(studio, "call_studio"))
        self.rpc.side_effect = self.receive
        self.title = "AI主播直播中"
        self.state = {
            "submitted": self.title,
            "effective": self.title,
            "review": "none",
            "transport": "synced",
        }
        self.area = 627

    def receive(self, op, params=None):
        if op == "profile.sync":
            return {
                "title": self.title,
                "profile_state": {"title": self.state},
                "area_id": self.area,
                "from_cache": False,
            }
        if op == "profile.area.update":
            self.assertEqual(params, {"parent": "虚拟主播", "child": "虚拟日常"})
            self.area = 371
            return {"area_id": self.area}
        self.fail(f"Unexpected operation {op}")

    def test_program_title_stays_local(self):
        self.assertNotIn("profile.title.update", studio.WRITES)
        self.room._set_area(627, opening=True)
        self.room.update("今晚小双随便画画聊聊", "互动绘画")
        self.rpc.assert_called_once_with("profile.sync")
        self.room.update("休息一下", "虚拟聊天")
        self.assertEqual(
            [c.args[0] for c in self.rpc.call_args_list],
            ["profile.sync", "profile.sync", "profile.area.update", "profile.sync"],
        )

    def test_no_write_for_unconfirmed_title(self):
        for key, value in (
            ("review", "pending"),
            ("transport", "conflict"),
            ("submitted", "草稿"),
            ("effective", "其他标题"),
        ):
            with (
                self.subTest(key=key),
                patch.dict(self.state, {key: value}),
                self.assertRaisesRegex(RoomError, "标题"),
            ):
                self.room.start("节目名", "虚拟聊天")
        self.assertTrue(
            all(c.args[0] == "profile.sync" for c in self.rpc.call_args_list)
        )

    def test_empty_title(self):
        self.title = ""
        with self.assertRaisesRegex(RoomError, "标题为空"):
            self.room.start("节目名", "互动绘画")
        self.rpc.assert_called_once_with("profile.sync")

    def test_diagnostic_does_not_echo_raw_response(self):
        error = studio.studio_error(
            "live.start",
            {
                "code": "ACTION_FAILED",
                "message": "https://example.invalid/?token=secret",
            },
        )
        self.assertIn("ACTION_FAILED", str(error))
        self.assertNotIn("secret", str(error))
        self.assertNotIn("https:", str(error))
