"""Check Claude's offline examples against the existing serializers. No network or model."""
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image
from panels import Panels
from pk_stage import PHASES, State
from program import Program, Slot
from showboard import Surface
from tier_screen import TierBoard, decode_image
from web_scene.live import panel, pack

EXAMPLES = Path(__file__).resolve().parents[3] / "docs" / "live-screen.examples.json"


def sample_frames():
    p = Program([Slot("talk", 30), Slot("draw", 40, "cat"), Slot("outro", 10)],
                None, focused=True)
    view = SimpleNamespace(logs=[], gifts=[], focus_id=None, mode="talk")
    view.visible = lambda *args: Panels.visible(view, *args)
    screen = SimpleNamespace(p=p, surface=Surface(p), view=view)

    def frame(caption=""):
        with patch("web_scene.live.time.strftime", return_value="20:00"):
            data = panel(screen, p.now, {})
        if not data["notice"]:
            data["caption"] = caption
        return json.loads(pack(data))

    Panels.message(view, 0, dict(id=1, type="comment", sender="示例甲", text="先画耳朵吗"))
    Panels.message(view, 0, dict(id=2, type="gift", sender="示例乙", text="星星 × 2"))
    frames = [frame("先给你们画一笔。")]
    p.advance(8)
    frames.append(frame())
    p.advance(30)
    view.mode = "desktop"
    view.logs.clear()
    view.gifts.clear()
    Panels.message(view, 30, dict(id=3, type="gift", sender="示例丙", text="纸船 × 1"))
    p.apply({"strokes": [["line", "ink", 10, 10, 50, 70], ["line", "gold", 50, 70, 90, 10]]})
    p.advance(30.4)
    frames.append(frame())
    p.ingest(dict(source="openblive", mid="example", uid="42", sender="示例丁", text="小猫"))
    frames.append(frame())
    p.advance(31)
    assert frame()["progress"] == frames[-1]["progress"]
    p.control("pause")
    frames.append(frame())
    return frames


class ScreenContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.demo = json.loads(EXAMPLES.read_text(encoding="utf-8"))

    def test_display_projection_and_freeze(self):
        frames = sample_frames()
        self.assertEqual(self.demo["feedUi"], frames)
        self.assertTrue(frames[0]["gift"])
        self.assertIsNone(frames[1]["gift"])
        self.assertEqual(frames[2]["scene"], "draw")
        self.assertIn("猜中了", frames[3]["round"])
        self.assertTrue(frames[4]["notice"])

    def test_public_tiers_and_withdrawal(self):
        board = TierBoard(stage=True)
        board.enter(True)
        card = board.rank_avatar("42", Image.new("RGB", (4, 4), "blue"), "顶级")
        a, b = self.demo["tierState"]
        first = board.snapshot()
        self.assertEqual(first.keys(), a.keys())
        self.assertEqual(first["items"][0].keys(), a["items"][0].keys())
        self.assertEqual(first["items"][0]["tier"], a["items"][0]["tier"])
        self.assertTrue(decode_image(a["items"][0]["image"]).startswith("data:image/webp;base64,"))
        self.assertNotIn("uid", a["items"][0])
        board.withdraw("42")
        second = board.snapshot()
        self.assertNotEqual(first["rev"], second["rev"])
        self.assertNotEqual(a["rev"], b["rev"])
        self.assertEqual({**second, "rev": b["rev"]}, b)
        self.assertFalse(any(item["id"] == card for item in second["items"]))

    def test_proposed_call_examples_use_real_phases(self):
        # These are examples for future wiring, not messages on the current feed.
        calls = self.demo["proposed"]
        phases = [row["call"]["phase"] for row in calls if row["call"]]
        self.assertTrue(set(phases) <= PHASES.keys())
        self.assertEqual(phases[phases.index("battle") + 1:][:2], ["ending", "linked"])
        self.assertIn("start_pk", State("linked").choices(0, True))
        self.assertIn("end_pk", State("battle").choices(0, True))
        self.assertIsNone(calls[-1]["call"])
