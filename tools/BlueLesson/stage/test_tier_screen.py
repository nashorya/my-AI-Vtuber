"""Integration of rank decisions, withdrawal and local-only screen commands."""

import base64
import io
import json
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from presenter import Presenter
from program import Program, Slot
from showboard import Surface, example_face
from test_program import Link, done, event
from tier_screen import TIERS, TierBoard, TierServer


def sample():
    f = io.BytesIO()
    example_face().save(f, format="PNG")
    return base64.b64encode(f.getvalue()).decode()


class RankingLink(Link):
    def request(self, **kw):
        result = super().request(**kw)
        if kw["op"] == "think":
            reply = json.loads(result["text"])
            result["text"] = json.dumps(dict(reply, tier="人上人"))
        return result


class TierTest(unittest.TestCase):
    def setUp(self):
        self.board = TierBoard(stage=True)
        self.p = Program(
            [Slot("portrait", 50), Slot("outro", 10)],
            lambda *_: done(example_face()),
            tiers=self.board,
        )
        self.p.ingest(event("评我", uid="123454321", name="未公开昵称"))
        self.p.advance(0.1)

    def test_must_approve(self):
        self.assertNotIn("头像分档", self.p.context())
        with self.assertRaises(ValueError):
            self.p.apply({"tier": "夯"})
        with self.assertRaises(ValueError):
            self.board.call("rank", image=sample(), tier="夯")
        self.assertEqual(self.board.snapshot()["items"], [])

    def test_speak_then_revoke(self):
        self.p.control("approve")
        link = RankingLink()
        host = Presenter(self.p, {"01-50": {"emotion": "开心"}}, link)
        self.addCleanup(host.close)
        surface = Surface(self.p)
        host.check(surface)
        host.job.result(2)
        host.check(surface)
        self.assertEqual(self.board.snapshot()["items"], [])
        self.assertIn("jpeg", link.data[0])
        self.assertIn("tier", link.data[0]["system"])
        self.assertEqual(json.loads(link.data[0]["event"])["头像分档"], list(TIERS))
        host.job.result(2)
        self.assertTrue(host.check(surface))
        first = self.board.snapshot()
        self.assertEqual(first["items"][0]["tier"], "人上人")
        self.assertNotIn("未公开昵称", json.dumps(first, ensure_ascii=False))
        self.assertNotIn("123454321", json.dumps(first))
        self.p.control("dismiss")
        self.p.ingest(event("撤回", uid="8123"))
        self.assertEqual(first, self.board.snapshot())
        self.p.ingest(event("撤回", uid="123454321", name=""))
        self.assertEqual(self.board.snapshot()["items"], [])

    def test_withdraw_before_voice_cancels(self):
        self.p.control("approve")
        link = RankingLink()
        host = Presenter(self.p, {"01-50": {"emotion": "开心"}}, link)
        self.addCleanup(host.close)
        surface = Surface(self.p)
        host.check(surface)
        host.job.result(2)
        host.check(surface)
        host.job.result(2)
        self.p.ingest(event("撤回", uid="123454321"))
        host.check(surface)
        self.assertFalse(self.board.snapshot()["items"])

    def test_change_tier_and_pause(self):
        self.p.control("approve")
        self.p.apply({"tier": "夯"})
        key = self.board.snapshot()["items"][0]["id"]
        self.p.apply({"tier": "NPC"})
        items = self.board.snapshot()["items"]
        self.assertEqual([(x["id"], x["tier"]) for x in items], [(key, "NPC")])
        self.p.control("pause")
        self.assertFalse(self.board.snapshot()["visible"])
        self.assertFalse(self.board.snapshot()["items"])
        self.p.control("resume")
        self.assertTrue(self.board.snapshot()["visible"])
        self.p.control("stop")
        self.assertFalse(self.board.snapshot(private=True)["items"])

    def test_invalid_tier_and_scene(self):
        self.p.control("approve")
        with self.assertRaises(ValueError):
            self.p.apply({"tier": "自定义"})
        self.p.apply({"tier": "顶级"})
        self.p.switch()
        self.assertFalse(self.board.snapshot(private=True)["items"])
        self.assertFalse(self.board.snapshot()["visible"])
        with self.assertRaises(ValueError):
            self.p.apply({"tier": "NPC"})

    def test_manual_controls(self):
        b = TierBoard()
        key = b.call("rank", tier="顶级", image=sample())
        b.call("move", id=key, tier="拉完了")
        self.assertEqual(b.snapshot()["items"][0]["tier"], "拉完了")
        b.call("hide")
        self.assertFalse(b.snapshot()["items"])
        b.call("show")
        self.assertTrue(b.snapshot()["items"])
        b.call("remove", id=key)
        self.assertFalse(b.snapshot()["items"])
        for bad in ("https://example.org", "data:image/svg+xml;base64,AAAA", "AAAA"):
            with self.assertRaises((OSError, ValueError)):
                b.call("rank", tier="夯", image=bad)

    def test_local_api(self):
        with TierServer(port=0) as srv:

            def send(body=None, headers=None):
                request = Request(
                    srv.origin + "/call",
                    json.dumps(body or {"action": "hide"}).encode(),
                    headers={"Content-Type": "application/json", **(headers or {})},
                )
                with urlopen(request, timeout=2) as response:
                    return json.load(response)

            proper = {"X-Tier-Control": "1"}
            for headers in (
                {},
                {**proper, "Origin": "https://example.org"},
                {**proper, "Host": "evil.example"},
            ):
                with self.assertRaises(HTTPError) as exc:
                    send(headers=headers)
                self.assertEqual(exc.exception.code, 403)
            send({"action": "rank", "image": sample(), "tier": "NPC"}, proper)
            with urlopen(srv.origin + "/state", timeout=2) as res:
                self.assertEqual(res.headers["Cache-Control"], "no-store")
                self.assertEqual(json.load(res)["items"][0]["tier"], "NPC")
            send({"action": "clear"}, proper)
            self.assertFalse(srv.board.snapshot()["items"])
