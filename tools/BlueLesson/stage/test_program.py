"""No account, network service, microphone or real avatar needed."""

import base64
import io
import json
import threading
import time
import unittest
from concurrent.futures import Future
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np
from her.live_program.audience import Ledger, Poll, public
from her.live_program.games import CatTrip, Move, Quiz, Reverse, Sketch
from PIL import Image

from participants import Drawer, avatar, normalize
from presenter import Presenter, report
from program import Program, Slot, eligible, schedule
from showboard import Surface, example_face
from showcase import CAT, UMBRELLA


def event(text, uid="42", mid="", name="汽水"):
    return dict(text=text, sender=name, uid=uid, source="openblive", mid=mid)


def done(img):
    f = Future()
    f.set_result(img)
    return f


def show(scene="draw", fetch=None):
    return Program(
        [Slot(scene, 60), Slot("outro", 6)], fetch or (lambda *a: done(example_face()))
    )


class Tests(unittest.TestCase):
    def test_schedule(self):
        for s in (60, 180, 300, 1800):
            slots = schedule(s)
            self.assertAlmostEqual(sum(t.duration for t in slots), s)
            self.assertEqual(slots[-1].scene, "outro")
        self.assertFalse(eligible(0, (0, 30), 1, True, 5))
        self.assertTrue(eligible(2, (0, 62), 1, True, 5))

    def test_public(self):
        for t in (
            "用户＠test",
            "１ ２ ３ ４ ５ ６",
            "私聊我",
            "粘贴验证码",
            "http://abc",
            "x\u200by",
        ):
            self.assertFalse(public(t))

    def test_poll(self):
        poll = Poll(("A", "B"), 5)
        self.assertFalse(poll.cast("", "A", 1))
        self.assertTrue(poll.cast("u", "A", 2))
        self.assertTrue(poll.cast("u", "B", 3))
        self.assertFalse(poll.cast("u", "A", 5))
        self.assertEqual(poll.result(), "B")

    def test_burst_judged_even_if_muted_for_speech(self):
        p = show()
        for i in range(5000):
            p.ingest(
                event(
                    "我猜是黑猫！给它系个红蝴蝶结，再配个游戏手柄吧！"
                    if i == 24
                    else "饭团",
                    mid=str(i),
                )
            )
        p.ingest(event("黑猫", mid="24"))
        self.assertEqual(p.stats["duplicates"], 1)
        self.assertEqual(p.stats["won"], 1)
        self.assertEqual(p.book.top(), [("汽水", 1)])
        self.assertLess(len(p.messages), 3)

    def test_late_and_anonymous(self):
        q = Quiz("cat", 0, 10, 1)
        b = Ledger()
        self.assertFalse(q.submit(11, "猫", "A", "1", b, 1))
        self.assertTrue(q.submit(10.8, "猫", "A", "", b, 1))
        self.assertEqual(b.top(), [])

    def test_stop_in_middle(self):
        p = show()
        b = Surface(p)
        p.apply({"strokes": CAT})
        b.paint(0)
        p.advance(2)
        p.current = 200
        p.ingest(event("下一题想看兔子，我猜黑猫！"))
        freeze = b.clean().tobytes()
        self.assertEqual(p.current, 200)
        p.advance(9)
        self.assertEqual(freeze, b.clean().tobytes())
        self.assertLess(b.progress, 10)
        self.assertFalse(p.select())

    def test_edit_transaction(self):
        a = Sketch()
        a.edit(CAT[:3], 0)
        with self.assertRaises(ValueError):
            a.edit(["undo", ["line", "ink", 1, 2, 3, float("nan")]], 1)
        self.assertEqual(len(a.lines), 3)
        a.edit(["undo"], 1)
        a.edit(["clear"], 2)
        self.assertFalse(a.lines)
        with self.assertRaises(ValueError):
            a.edit(CAT[:1], 0)

    def test_control(self):
        p = show("trip")
        p.advance(11)
        g = p.trip
        self.assertNotIn("answer", g.observe())
        p.window.input(g.game, g.version, "hold", key="1")
        p.control("takeover")
        self.assertFalse(p.window.held)
        with self.assertRaises(ValueError):
            p.window.input(g.game, g.version, "click")
        p.control("resume")
        p.window.input(g.game, g.version, "click", 0.9, 0.5)
        self.assertEqual(g.route, ["码头"])
        p.current = 20
        p.control("stop")
        self.assertTrue(p.stopped)
        self.assertFalse(p.current)

    def test_one_retry(self):
        g = CatTrip(0, 1, "邮局")
        g.tick(1)
        move = Move(g.game, g.version, "灯塔")
        g.act(move)
        with self.assertRaises(ValueError):
            g.act(move)
        g.act(Move(g.game, g.version, "回头"))
        self.assertNotIn("灯塔", g.observe()["choices"])
        g.act(Move(g.game, g.version, "码头"))
        self.assertTrue(g.done)
        self.assertFalse(g.observe()["found"])
        self.assertEqual(g.observe()["answer"], "邮局")

    def test_ticket(self):
        p = show("reverse")
        p.ingest(event("我来画"))
        r = p.reverse
        p.ingest(event("答案是猫", uid="6"))
        self.assertNotIn("猫", str(p.context()))
        d = Drawer()
        self.addCleanup(d.close)
        d.current = r

        def post(ticket):
            body = dict(ticket=ticket, rev=0, batch=UMBRELLA)
            req = Request(
                d.origin + "/draw",
                data=json.dumps(body).encode(),
                headers={"Origin": d.origin},
            )
            with urlopen(req, timeout=2) as res:
                return json.load(res)

        with self.assertRaises(HTTPError):
            post("invalid")
        self.assertEqual(post(r.ticket)["subject"], "黑猫")
        self.assertFalse(r.visible)
        self.assertIsNone(Surface(p).clean())
        p.control("approve 1")
        self.assertIsNotNone(Surface(p).clean())
        p.apply({"guess": "伞"})
        self.assertEqual(r.status, "请补一笔")
        p.ingest(event("撤回", uid="42"))
        self.assertFalse(p.reverse)
        self.assertFalse(r.ticket)
        self.assertFalse(r.visible)

    def test_resolver(self):
        data = io.BytesIO()
        example_face().save(data, format="PNG")
        image = "data:image/png;base64," + base64.b64encode(data.getvalue()).decode()

        class Local:
            def __init__(self, *args, **kwargs):
                self.status = 200

            def request(self, method, url, headers):
                self.url = url

            def getresponse(self):
                return self

            def read(self, n):
                return json.dumps({"avatarUrl": image}).encode()

            def close(self):
                pass

        local = Local()
        result = avatar(
            "123", "https://untrusted.example/test.jpg", "test", lambda *a, **kw: local
        )
        self.assertEqual(result.size, (420, 420))
        self.assertEqual(local.url, "/api/avatar_url?uid=123")
        image = "data:image/svg+xml;base64,AAAA"
        with self.assertRaises(ValueError):
            avatar("123", "", "test", Local)
        with self.assertRaises(ValueError):
            normalize(b"x" * 1100000)

    def test_revoke_during_download(self):
        pending = Future()
        p = show("portrait", lambda *a: pending)
        for uid in ("0", "", "002", "x"):
            p.ingest(event("评我", uid))
        p.ingest(event("评他"))
        self.assertFalse(p.entries.rows)
        p.ingest(event("评我 加辣"))
        p.advance(0.1)
        p.ingest(event("撤回", uid="7"))
        self.assertTrue(p.entries.current)
        p.ingest(event("撤回"))
        pending.set_result(example_face())
        p.advance(0.2)
        self.assertIsNone(p.entries.image)
        self.assertNotIn("汽水", str(p.context()))

    def test_avatar_after_approval(self):
        p = show("portrait")
        p.ingest(event("评我 温柔"))
        p.advance(0.1)
        b = Surface(p)
        self.assertIsNone(b.clean())
        p.control("approve")
        self.assertEqual(p.context()["风格"], "温柔")
        self.assertTrue(b.clean())
        p.current = 123
        p.ingest(event("撤回"))
        self.assertIsNone(p.current)
        self.assertIsNone(b.clean())
        self.assertNotIn("汽水", json.dumps(report(p, []), ensure_ascii=False))

    def test_failure(self):
        p = show()
        for i in range(3):
            p.fail()
        self.assertTrue(p.pause)
        p.control("resume")
        self.assertFalse(p.pause)
        self.assertIsNotNone(p.select())


class Link:
    def __init__(self):
        self.data = []
        self.gate = threading.Event()
        self.gate.set()

    def request(self, **kw):
        self.data.append(kw)
        if kw["op"] == "think":
            self.gate.wait(1)
            return dict(
                text=json.dumps(
                    dict(
                        take="01-50",
                        weight=0.4,
                        text="这个星星画得很圆呀",
                        keys=[dict(t=0, look="pen"), dict(t=100, look="chat")],
                    )
                ),
                usage={"input_tokens": 4},
                dt=0.01,
            )
        return dict(
            pcm=base64.b64encode(np.full(8000, 6000, dtype="<i2")).decode(), dt=0.02
        )


class AsyncTests(unittest.TestCase):
    def setUp(self):
        self.p = show("portrait")
        self.p.ingest(event("评我"))
        self.p.advance(0.1)
        self.p.control("approve")
        self.board = Surface(self.p)
        self.link = Link()
        self.host = Presenter(self.p, {"01-50": {"emotion": "开心"}}, self.link)
        self.addCleanup(self.host.close)

    def test_actual_pixels_to_interface(self):
        got = None
        for i in range(80):
            got = self.host.check(self.board)
            if got:
                break
            time.sleep(0.003)
        self.assertTrue(got)
        raw = base64.b64decode(self.link.data[0]["jpeg"])
        self.assertEqual(Image.open(io.BytesIO(raw)).size, (420, 420))
        self.assertEqual(self.link.data[1]["op"], "voice")
        self.assertNotIn("42", self.link.data[0]["event"])

    def test_revoke_during_generation(self):
        self.link.gate.clear()
        self.host.check(self.board)
        self.p.ingest(event("撤回"))
        self.link.gate.set()
        self.host.job.result(timeout=1)
        self.p.hold = True
        self.assertIsNone(self.host.check(self.board))
        self.assertEqual(len(self.link.data), 1)
        self.assertEqual(self.host.metrics[0]["outcome"], "cancelled")


class RunTests(unittest.TestCase):
    def test_rundown_and_recap(self):
        from rundown import plan, recap

        class Planner:
            def request(self, **kw):
                return dict(
                    text=json.dumps(
                        dict(
                            go=True,
                            title="一只猫",
                            topics=["cat", "apple"],
                            order=["portrait", "trip", "reverse", "draw"],
                        )
                    )
                )

        name, slots, _ = plan(Planner(), 300, [], 48)
        self.assertEqual(slots[1].scene, "portrait")
        p = Program(slots, None)
        self.assertFalse(recap(p, report(p, []))["write_public_memory"])

    def test_stale_room_and_handoff(self):
        from dataclasses import replace

        from rundown import AirCheck, Status

        state = Status("9", "a", 1, 1, True, 1, 1, True, True)
        check = AirCheck("9", "a")
        self.assertEqual(check.observe(state, 1), "local")
        check = AirCheck("9", "a", True)
        self.assertEqual(check.observe(state, 1), "unconfirmed")
        self.assertEqual(
            check.observe(replace(state, stamp=2, frames=2, sent=2), 2), "verified"
        )
        self.assertEqual(check.observe(state, 9), "unknown")
        self.assertEqual(
            check.observe(replace(state, stamp=10, platform=2), 10), "replay"
        )
        self.assertEqual(
            check.observe(replace(state, stamp=11, platform=0), 11), "unconfirmed"
        )
        self.assertEqual(
            check.observe(replace(state, stamp=12, platform=0, obs=False), 12),
            "offline",
        )
        self.assertEqual(check.observe(replace(state, room="10"), 13), "handoff")
        self.assertEqual(check.observe(state, 13), "local")

    def test_old_board_discards_pending_hint(self):
        from unittest.mock import Mock

        from interactive import Conversation

        fake = Mock()
        fake.frame = 14
        fake.mode = "desktop"
        fake.panels.replay = False
        pending = Future()
        chat = Conversation(fake, lambda *_: pending)
        chat.receive(dict(id=1, type="comment", text="继续画"))
        chat.advance()
        chat.receive(
            dict(
                id=2,
                type="comment",
                text="我猜是黑猫！给它系个红蝴蝶结，再配个游戏手柄吧！",
            )
        )
        self.assertTrue(pending.cancelled())
        self.assertEqual(chat.cancelled, [1])
        self.assertEqual(chat.winner, 2)

    def test_prepared_speech_dropped(self):
        link = Link()
        p = show()
        b = Surface(p)
        h = Presenter(p, {"01-50": {"emotion": "开心"}}, link)
        self.addCleanup(h.close)
        p.current = 200
        h.check(b)
        h.job.result(timeout=1)
        h.check(b)
        h.job.result(timeout=1)
        self.assertIsNone(h.check(b))
        p.ingest(event("黑猫"))
        self.assertIsNone(h.check(b))
        self.assertEqual(h.metrics[0]["outcome"], "cancelled")
        self.assertEqual(p.current, 200)

    def test_draft_rejected_without_exact_approval(self):
        r = Reverse("8", "cat", 9)
        r.submit(r.ticket, 1, UMBRELLA[:1], 0)
        r.submit(r.ticket, 2, UMBRELLA[1:], 1)
        with self.assertRaises(ValueError):
            r.approve(1)
        self.assertFalse(r.visible)
        self.assertFalse(r.valid(r.ticket, 9))

    def test_virtual_thirty_minutes(self):
        from soak import exercise

        summary = exercise()
        self.assertEqual(summary["events"]["enter"], 30)
        self.assertEqual(summary["events"]["withdraw"], 14)
        self.assertFalse(summary["public_broadcast"])


class PacingTests(unittest.TestCase):
    def screen(self):
        from types import SimpleNamespace

        screen = SimpleNamespace(p=show("talk"), n=0, last=0)

        def frame(delivery):
            screen.n += 1
            return object()

        screen.frame = frame
        return screen

    def test_catchup_preserves_ticks_and_never_freezes_twice(self):
        from obs_pipe import ObsPacer

        s, clock = self.screen(), ObsPacer()
        img = clock.render(s, None, 0)
        self.assertIs(clock.render(s, None, 0.10), img)
        self.assertIsNot(clock.render(s, None, 0.15), img)
        self.assertEqual((s.n, clock.repeated), (3, 1))

    def test_large_backlog_is_bounded_and_vote_breaks_hold(self):
        from obs_pipe import ObsPacer

        s, clock = self.screen(), ObsPacer()
        img = clock.render(s, None, 0)
        for _ in range(3):
            self.assertIs(clock.render(s, None, 0.7), img)
        second = clock.render(s, None, 0.5)
        self.assertIsNot(second, img)
        s.p.stats["votes"] += 1
        self.assertIsNot(second, clock.render(s, None, 0.5))
        self.assertEqual((s.n, clock.longest_run, len(clock.jams)), (6, 3, 1))
        self.assertEqual(clock.jams[0]["peak_ms"], 700)

    def test_no_stale_picture_on_control_voice_or_private_input(self):
        from obs_pipe import ObsPacer

        s, clock = self.screen(), ObsPacer()
        clock.render(s, None, 0)
        clock.render(s, object(), 0.2)
        s.p.reset(True)
        clock.render(s, None, 0.2)
        s.p.control("pause")
        clock.render(s, None, 0.2)
        s.p.control("resume")
        for s.p.scene in ("portrait", "reverse"):
            clock.render(s, None, 0.2)
            clock.render(s, None, 0.2)
            self.assertIsNone(clock.previous)
        self.assertEqual(clock.repeated, 0)


class StandbyTests(unittest.TestCase):
    def test_waiting_painter_selected_after_dismissal_and_withdrawal(self):
        p = show("reverse")
        for uid in ("1", "1", "2", "3"):
            p.ingest(event("我来画", uid))
        a = p.reverse
        self.assertEqual(len(p.painters), 2)
        p.control("dismiss")
        p.advance(1)
        self.assertFalse(a.ticket)
        self.assertEqual(p.reverse.uid, "openblive/2")
        p.ingest(event("撤回", "2"))
        p.advance(2)
        self.assertEqual(p.reverse.uid, "openblive/3")
        self.assertEqual(p.draft_id, 3)
        self.assertFalse(p.painters)

    def test_separate_intents_and_expiration(self):
        p = Program([Slot("talk", 200), Slot("reverse", 30)], None)
        p.ingest(event("我来画"))
        p.ingest(event("评我"))
        p.ingest(event("不评了"))
        self.assertFalse(p.entries.rows)
        self.assertTrue(p.painters)
        p.advance(200)
        self.assertFalse(p.reverse)
        self.assertFalse(p.painters)

    def test_draw_only_from_waiting_accounts(self):
        from unittest.mock import patch

        p = show("portrait")
        p.lottery = True
        for uid in ("1", "2", "2", "3"):
            p.ingest(event("评我", uid))
        p.ingest(event("撤回", "3"))
        with patch("program.secrets.choice", side_effect=lambda rows: rows[-1]):
            p.advance(1)
        self.assertEqual(p.entries.current, "openblive/2")
        self.assertEqual(p.stats["lottery"], 1)

    def test_chat_cannot_override_failure_delay(self):
        p = show("talk")
        p.fail()
        p.ingest(event("早上好"))
        self.assertIsNone(p.select())
        p.advance(2)
        self.assertIsNotNone(p.select())
