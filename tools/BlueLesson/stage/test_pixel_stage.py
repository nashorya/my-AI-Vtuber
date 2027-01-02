"""像素画面的页面、榜单转发和撤回顺序。用假皮套几何，不开 OBS、不连平台。"""

import json
import os
import unittest
import urllib.error
import urllib.request
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image
from program import Program, Slot
from showboard import Surface
from tier_screen import TierBoard
from web_scene import live
from websockets.sync.client import connect


UID = "openblive/42"  # 程序内部的观众编号带来源前缀


class FakeMesh:
    topology = [[0, 3, 0, 3]]
    uv = np.zeros(6, "<f4").tobytes()
    indices = np.arange(3, dtype="<u2").tobytes()

    def __init__(self, ready):
        pass

    def packet(self, pose, t):
        return bytes(12), b"", {"layers": [], "tr": [0, 0, 1]}


def screen_for(p):
    rig = SimpleNamespace(pose=lambda *_: (None, None))
    view = SimpleNamespace(logs=[], gifts=[], visible=lambda rows, *_: rows)
    return SimpleNamespace(p=p, surface=Surface(p), view=view, rig=rig, idle=rig)


def portrait(tiers):
    p = Program([Slot("portrait", 60), Slot("outro", 10)], None, focused=True, tiers=tiers)
    p.advance(0.1)
    p.entries.enroll(UID, "示例甲", "温柔", None, p.now)
    p.entries.current = UID
    p.entries.version += 1
    p.entries.image = Image.new("RGB", (64, 64), "#335577")
    return p


class PixelStage(unittest.TestCase):
    def actor(self, **kw):
        with patch.object(live, "WebMesh", FakeMesh), patch.object(
            live, "render_pose", lambda *_: None
        ), patch.object(live, "atlas", lambda: b"atlas"):
            actor = live.WebActor("Ready", **kw)
        self.addCleanup(actor.close)
        return actor

    def test_page_is_complete_and_private(self):
        actor = self.actor()
        html = urllib.request.urlopen(actor.url).read().decode()
        self.assertIn("class StagePcm", html)
        self.assertIn("class BlueRenderer", html)
        self.assertNotIn("<!-- live -->", html)
        self.assertNotIn("events.js", html)
        import re

        names = [n for n in re.findall(r'(?:src|href)="([^"]+)"', html) if ":" not in n]
        for name in [n for n in names if n != "app/stage/"]:
            path = os.path.normpath("app/stage/" + name)
            self.assertEqual(urllib.request.urlopen(actor.url + path).status, 200, path)
        for bad in ("app/index.html", "app/GENERATED.txt", "app/../live.py"):
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(actor.url + bad)

    def test_night_skin_is_kept(self):
        with patch.dict(os.environ, XS_STAGE_SKIN="night"):
            actor = self.actor(tiers=TierBoard(stage=True))
        self.assertIsNone(actor.tiers)
        self.assertIn("harbor-night.png", actor.assets)
        self.assertFalse(any(k.startswith("app/") for k in actor.assets))

    def test_program_name(self):
        p = portrait(TierBoard(stage=True))
        data = live.panel(screen_for(p), p.now, {}, sheet=False)
        self.assertEqual((data["program"], data["scene"]), ("portrait", "draw"))
        self.assertNotIn("sheet", data)
        self.assertIn("sheet", live.panel(screen_for(p), p.now, {}))

    def test_board_follows_consent(self):
        tiers = TierBoard(stage=True)
        p = portrait(tiers)
        actor = self.actor(tiers=tiers)

        def board():
            actor.show_board(p)
            return json.loads(actor.board)["board"]

        self.assertIsNone(board()["look"])  # 未获准的图不出本进程
        p.approved = True
        self.assertTrue(board()["look"].startswith("data:image/webp;base64,"))
        same = actor.board
        actor.show_board(p)
        self.assertIs(actor.board, same)
        p.apply({"tier": "夯"})
        row = board()
        self.assertIsNone(row["look"])
        self.assertEqual([c["tier"] for c in row["tiers"]["items"]], ["夯"])
        p.ingest(dict(source="openblive", mid="x", uid="42", sender="示例甲", text="撤回"))
        row = board()
        self.assertEqual((row["look"], row["tiers"]["items"]), (None, []))
        self.assertNotIn(UID, actor.board)

    def test_pause_hides_pictures(self):
        tiers = TierBoard(stage=True)
        p = portrait(tiers)
        actor = self.actor(tiers=tiers)
        p.approved = True
        p.control("pause")
        actor.show_board(p)
        row = json.loads(actor.board)["board"]
        self.assertFalse(row["tiers"]["visible"])
        self.assertIsNone(row["look"])

    def test_withdrawal_overtakes_unacknowledged_picture(self):
        tiers = TierBoard(stage=True)
        p = portrait(tiers)
        p.approved = True
        actor = self.actor(tiers=tiers)
        actor.show_board(p)
        with connect(
            actor.url.replace("http", "ws") + "feed",
            origin="http://" + actor.host,
        ) as ws:
            ws.recv(timeout=2)
            ws.send("ready")
            ws.send("pcm2")
            first = json.loads(ws.recv(timeout=2))
            self.assertTrue(first["board"]["look"])  # 重连后先补榜单，再给画面
            self.assertIn("xy", json.loads(ws.recv(timeout=2)))
            p.entries.withdraw(UID)
            p.approved = False
            actor.show_board(p)  # 上一帧没有回执，也必须马上送到
            self.assertIsNone(json.loads(ws.recv(timeout=2))["board"]["look"])


if __name__ == "__main__":
    unittest.main()
