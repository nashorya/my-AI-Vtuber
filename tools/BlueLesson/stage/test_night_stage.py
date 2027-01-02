"""Exercise the production speech bridge without a room, credentials or GPU."""

import base64
import io
import json
import os
import struct
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import test_obs_publish
from obs_pipe import SoundClock, ObsInput
from presenter import fetch_voice, host_spec
from program import Program, Slot, schedule
from stage_link import StageLink
from stage_research import StageResearch
from stream_playout import StreamLine
from test_program import event
from web_scene.live import WebClock, page, panel


PCM = b"\x33\x09" * 4051


class Network(unittest.TestCase):
    def transport(self, records):
        link = object.__new__(StageLink)
        import threading

        link.serial = threading.Lock()
        link.closed = threading.Event()
        stream = [b"BLUE_STAGE " + json.dumps(row).encode() + b"\n" for row in records]
        link.proc = SimpleNamespace(
            stdout=io.BytesIO(b"".join(stream)),
            stdin=io.BytesIO(),
            poll=lambda: None,
            kill=lambda: None,
        )
        return link

    def test_bad_order_and_partial(self):
        chunk = base64.b64encode(PCM).decode()
        for rows in (
            [dict(offset=1, chunk=chunk)],
            [dict(offset=0, chunk=chunk), dict(offset=0, chunk=chunk)],
            [dict(offset=0, chunk=chunk), dict(samples=4050)],
            [dict(offset=0, chunk=chunk), dict(error="RuntimeError")],
            [dict(offset=0, chunk=chunk)],
        ):
            link = self.transport(rows)
            with self.assertRaises((ValueError, RuntimeError, OSError)):
                link._exchange(b"line", 1, lambda data: None)

    def test_end_is_not_playback(self):
        records = [
            dict(offset=0, chunk=base64.b64encode(PCM).decode()),
            dict(samples=4051, dt=0.2),
        ]
        link = self.transport(records)
        line = StreamLine()
        fetch_voice(link, "兔子", "pcm", line=line)
        out = io.BytesIO()
        player = SoundClock(
            SimpleNamespace(proc=SimpleNamespace(stdin=out), cut_at=None)
        )
        player.receive(b"STUDIO_PCM_V2")
        line.bind(player)
        self.assertEqual(
            out.getvalue(),
            struct.pack("<BIBIII", 8, 1, 9, 1, 0, len(PCM))
            + PCM
            + struct.pack("<BII", 10, 1, 4051),
        )
        row = {}
        self.assertEqual(line.observe(row, 1), "active")
        self.assertNotIn("first_sound", row)
        player.receive(b"STUDIO_VOICE 7 played 0 4051")
        self.assertEqual(line.observe(row, 1), "active")
        player.receive(b"STUDIO_VOICE 1 progress 4 1000")
        self.assertEqual(line.observe(row, 1.1), "active")
        self.assertEqual(row["first_sound"], 1.1)
        player.receive(b"STUDIO_VOICE 1 played 8 4051")
        self.assertEqual(line.observe(row, 1.3), "played")

    def web(self):
        parts = []
        clock = WebClock(
            SimpleNamespace(
                harbor=SimpleNamespace(control=parts.append, pcm2=True), cut_at=None
            )
        )
        line = StreamLine()
        line.accept(PCM)
        self.assertTrue(line.primed())
        self.assertFalse(parts)
        line.bind(clock)
        return parts, clock, line

    def test_cancel_and_late_data(self):
        parts, clock, line = self.web()
        self.assertEqual(parts[0], b"XSP2" + struct.pack("<BI", 8, 1))
        clock.receive(b"STUDIO_VOICE 1 buffering 2 2000")
        line.observe({}, 1.0)
        self.assertEqual(line.pose("测试"), (0.0, None))
        line.close()
        line.accept(PCM)
        line.finish(dict(samples=8102, dt=0.4))
        self.assertEqual(len(parts), 3)
        self.assertEqual(parts[-1], b"XSP2" + struct.pack("<BI", 11, 1))

    def test_web_accounting(self):
        parts, clock, line = self.web()
        line.accept(PCM)
        line.finish(dict(samples=8102, dt=0.4))
        clock.receive(b"STUDIO_VOICE 1 start 1 302")
        clock.receive(b"STUDIO_VOICE 1 progress 2 1501")
        clock.receive(b"STUDIO_VOICE 1 played 9 8102")
        self.assertEqual(line.observe({}, 1.55), "played")
        self.assertEqual(clock.utterances, [(0, 8102)])
        self.assertEqual(clock.voice_ticks, 9)

    def test_error_never_means_played(self):
        parts, clock, line = self.web()
        clock.receive(b"STUDIO_VOICE 1 played 4 4051")
        self.assertEqual(line.observe({}, 1), "error")
        pending = StreamLine()
        pending.accept(bytes(8000))
        self.assertFalse(pending.primed())
        with self.assertRaises(ValueError):
            pending.finish(dict(samples=4000, dt=0.1))


class FocusedShow(unittest.TestCase):
    def test_menu(self):
        plan = schedule(300, focused=True)
        self.assertAlmostEqual(sum(s.duration for s in plan), 300)
        self.assertEqual({s.scene for s in plan}, {"talk", "draw", "portrait", "outro"})
        p = Program(plan, None, focused=True)
        p.flexible = True
        p.director.layouts = {
            name: dict(source="A")
            for name in ("talk", "draw", "portrait", "trip", "reverse")
        }
        state = p.context()
        self.assertNotIn("剩余秒", state)
        self.assertNotIn("vote", state["可选编排"])
        self.assertNotIn("flow=vote", host_spec(state))
        for k in ("reverse", "trip"):
            self.assertNotIn(k, state["get_live_state"]["可选布局"])
            self.assertNotIn("go:" + k, p.available_actions())
            with self.assertRaises(ValueError):
                p.director.check(p, dict(switch_scene=k))

    def test_correct_guess_keeps_canvas(self):
        from showcase import CAT

        p = Program([Slot("draw", 30, "cat"), Slot("outro", 10)], None, focused=True)
        p.apply(dict(strokes=CAT))
        p.advance(4.0)
        p.ingest(event("小猫"))
        self.assertIsNotNone(p.quiz.ended)
        self.assertIsNone(p.poll)
        p.ingest(event("A"))
        self.assertFalse(p.stats["review_votes"])
        self.assertNotIn("投票提示", p.context())
        screen = SimpleNamespace(
            p=p, view=SimpleNamespace(logs=[], gifts=[], visible=lambda *_: [])
        )
        frame = panel(screen, 4, {})
        self.assertEqual(frame["progress"], p.quiz.review.frozen)
        self.assertEqual(len(frame["paths"]), len(CAT))
        self.assertFalse(frame["poll"])
        self.assertNotIn("sheet", frame)

    def test_offline_label(self):
        self.assertIn("本地彩排", page(False).decode())
        self.assertIn("AI · LIVE", page(True).decode())


class Lookup(unittest.IsolatedAsyncioTestCase):
    async def test_minimal_query_and_sources(self):
        router = SimpleNamespace(
            search=AsyncMock(
                return_value=SimpleNamespace(
                    sources=(("科普", "https://example.org/123"),), text="摘要"
                )
            )
        )
        memory = SimpleNamespace(safe=lambda text: True)
        notes = StageResearch()

        async def ask(topic, **extra):
            state = dict(
                现场主持=True,
                节目="海边杂谈",
                新消息=["弹幕", "我的昵称", topic + "为什么？私聊内容"],
                **extra,
            )
            return await notes.lookup(router, object(), memory, json.dumps(state))

        self.assertIsNone(await ask("小鸟", 连线台={}))
        self.assertIsNone(await ask("小鸟", 题目="猫"))
        self.assertIsNone(await ask("http://localhost"))
        self.assertEqual((await ask("小鸟"))["状态"], "有来源")
        self.assertNotIn("私聊", router.search.call_args.args[1])
        self.assertNotIn("昵称", router.search.call_args.args[1])
        await ask("小鸟")
        router.search.return_value.sources = ()
        self.assertEqual((await ask("兔子"))["状态"], "未核实")
        self.assertIsNone(await ask("彩虹"))
        self.assertEqual(router.search.await_count, 2)


@unittest.skipUnless(os.getenv("BLUE_RELAY_EXE"), "requires local C# relay")
class LocalRelay(unittest.TestCase):
    setUp = test_obs_publish.PublishTests.setUp
    tearDown = test_obs_publish.PublishTests.tearDown

    def test_stream(self):
        with ObsInput(
            self.obs.exe, endpoint=self.fake.endpoint, audio_master=True
        ) as feed:
            line = StreamLine()
            line.accept(PCM)
            self.assertTrue(feed.clock.pcm_v2)
            line.bind(feed.clock)
            line.accept(PCM)
            line.finish(dict(samples=8102, dt=0.1))
            row = {}
            start = time.monotonic()
            while (
                line.observe(row, time.monotonic() - start) == "active"
                and time.monotonic() - start < 6
            ):
                time.sleep(0.01)
            self.assertEqual(row.get("played_samples"), 8102)
