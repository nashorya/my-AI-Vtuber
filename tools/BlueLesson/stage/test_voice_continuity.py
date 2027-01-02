"""No accounts, microphones, or external services required."""

import base64
import json
import unittest
from unittest.mock import Mock

from drama_voice import DramaVoice, plan, plan_passage
from presenter import Presenter, fetch_voice, think
from test_chat_followups import send, show
from test_moss_voice import Response
from voice_expression import RESET_MS, DeliveryHistory, continuous_drama, voice_fields

INFO = {"voice": "drama-3", "directed": True, "voice_continuity": 1}
PREV = {"emotion": "shy", "intensity": 0.8, "gap_ms": 300}


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.history = DeliveryHistory()
        self.receipt = {"outcome": "started", "first_sound": 0}
        self.history.started(1, 2, self.receipt, {"emotion": "shy", "intensity": 0.8})

    def test_only_audible_or_completed(self):
        self.assertIsNone(self.history.previous(1, 2, 0.5, 20))
        self.receipt["first_frame"] = 0
        self.assertIsNone(self.history.previous(1, 2, 0.5, None))
        self.assertEqual(self.history.previous(1, 2, 0.5, 20), {**PREV, "gap_ms": 0})
        for outcome in ("cancelled", "interrupted", "expired", "prepared", "failed"):
            self.receipt["outcome"] = outcome
            self.assertIsNone(self.history.previous(1, 2, 0.5, 20))

    def test_scope_gap_and_disclosure(self):
        self.receipt.update(outcome="played", end=1.0, public_line="不要传给语音服务")
        self.assertEqual(self.history.previous(1, 2, 1.3, None), PREV)
        for slot, epoch, now in ((1, 3, 1.3), (2, 2, 1.3), (1, 2, 0.5), (1, 2, 7)):
            self.assertIsNone(self.history.previous(slot, epoch, now, None))
        self.assertIsNone(DeliveryHistory().previous(1, 2, 1.3, None))

    def test_only_l4_offers_and_forwards_the_arc(self):
        lib = {"1": {"emotion": "专注", "intensity": 80}}
        obj = {
            "take": "1",
            "weight": 0.9,
            "text": "你来啦。",
            "voice_arc": [
                {"emotion": "惊讶", "intensity": 0.55},
                {"emotion": "害羞", "intensity": 0.6},
            ],
        }
        for enabled in (True, False):
            link = Mock(info=dict(INFO, provider="colab-l4" if enabled else "fish"))
            link.request.return_value = {"text": json.dumps(obj)}
            decision = think(link, "talk", {}, None, "")[0]
            self.assertEqual(
                "voice_arc" in link.request.call_args.kwargs["system"], enabled
            )
            expr = voice_fields(link, decision, lib)
            link.request.return_value = {"pcm": "YWI=", "dt": 0.1}
            fetch_voice(link, obj["text"], "pcm", expr)
            self.assertEqual("voice_arc" in link.request.call_args.kwargs, enabled)
            self.assertEqual(link.request.call_args.kwargs["text"], obj["text"])
            self.history.started(
                1, 2, {"first_sound": 1, "end": 2, "outcome": "played"}, expr
            )
            previous = self.history.previous(1, 2, 2.4, None)
            self.assertEqual(previous["emotion"], "shy" if enabled else "focused")

    def test_legacy_workers_and_moss(self):
        for change in ({"voice_continuity": 0}, {"voice": "moss"}, {"directed": False}):
            link = Mock(info={**INFO, **change})
            self.assertFalse(continuous_drama(link))
            link.request.return_value = {"pcm": "YWI=", "dt": 0.1}
            fetch_voice(
                link,
                "再见。",
                "pcm",
                {"emotion": "shy", "intensity": 0.6, "previous": PREV},
            )
            link.request.assert_called_once_with(
                op="voice", text="再见。", emotion="shy", intensity=0.6
            )


class TurnTests(unittest.TestCase):
    def test_short_gap_only_changes_delivery(self):
        line = {"text": "真的吗？", "emotion": "happy", "intensity": 0.75}
        base = plan_passage([line])
        fresh = plan_passage([line], previous=PREV)
        self.assertNotEqual(base.spoken, fresh.spoken)
        self.assertEqual(fresh.lines[0].energy, base.lines[0].energy)
        self.assertEqual(fresh.lines[0].text, line["text"])
        self.assertNotIn("笑", fresh.spoken)
        self.assertEqual(
            plan_passage([line], previous={**PREV, "gap_ms": RESET_MS}), base
        )
        self.assertEqual(
            plan_passage(
                [line], previous={**PREV, "emotion": "happy", "intensity": 0.75}
            ),
            base,
        )

    def test_surprise_keeps_question_and_caption(self):
        text = "是你呀！什么时候来的？"
        line = plan(text, "surprised", 0.6, conversational=True)
        self.assertEqual(line.text, text)
        self.assertEqual(line.delivery, "是你呀。什么时候来的？")
        self.assertEqual(plan(text, "surprised", 1, conversational=True).delivery, text)
        self.assertEqual(plan(text, "surprised", 0.6).delivery, text)

    def test_reject_arbitrary_prior_control(self):
        for change in (
            {"gap_ms": -1},
            {"gap_ms": True},
            {"intensity": float("nan")},
            {"emotion": "[喊]"},
            {"text": "旧台词"},
        ):
            with self.assertRaises(ValueError):
                plan_passage([{"text": "你好呀。"}], previous={**PREV, **change})

    def test_new_text_does_not_change_the_recipe(self):
        for emotion in ("happy", "shy", "playful", "neutral", "angry"):
            out = [
                plan_passage(
                    [{"text": t, "emotion": emotion, "intensity": 0.67}], previous=PREV
                )
                for t in ("我们去看海吧。", "下次还打算来吗？", "钥匙在哪儿？")
            ]
            self.assertEqual(len({p.lines[0].direction for p in out}), 1)


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_extra_request_or_previous_text(self):
        r = Response(b"ab" * 6000)
        v = DramaVoice(r, "key", "fixed")
        line = {"text": "好呀。", "emotion": "happy", "intensity": 0.78}
        await v.synthesize(**line, conversational=True, previous=PREV)
        self.assertEqual(len(r.requests), 1)
        self.assertEqual(
            r.requests[0][1]["json"]["text"], plan_passage([line], previous=PREV).spoken
        )
        self.assertNotIn("previous", r.requests[0][1]["json"])
        with self.assertRaises(ValueError):
            await v.synthesize(**line, previous=PREV)
        self.assertEqual(len(r.requests), 1)


class PresenterTests(unittest.TestCase):
    def setUp(self):
        self.p = show()
        self.link = Mock(info=INFO)
        self.h = Presenter(
            self.p, {"07-50": {"emotion": "开心", "intensity": 80}}, self.link
        )
        self.addCleanup(self.h.close)
        self.link.request.side_effect = self.reply
        self.mid = 0

    @staticmethod
    def reply(**req):
        if req["op"] == "think":
            return {
                "dt": 0.2,
                "text": json.dumps(
                    {
                        "text": "刚才说到哪里啦？",
                        "take": "07-50",
                        "weight": 0.75,
                        "flow": "stay",
                        "keys": [{"look": "chat", "t": 0}, {"look": "rest", "t": 100}],
                    }
                ),
            }
        return {"dt": 0.2, "pcm": base64.b64encode(b"\x00\x10" * 8000).decode()}

    def start(self):
        self.mid += 1
        send(self.p, "在吗", self.mid)
        self.h.check(None)
        self.h.job.result(2)
        self.h.check(None)
        self.h.job.result(2)
        return self.h.check(None)

    def test_end_ack_to_wire_and_clear(self):
        first = self.start()[2]
        self.assertNotIn("previous", self.link.request.call_args.kwargs)
        self.assertTrue(self.link.request.call_args.kwargs["conversational"])
        first.update(outcome="played", end=1)
        self.p.advance(1.5)
        second = self.start()[2]
        self.assertEqual(
            self.link.request.call_args.kwargs["previous"],
            {"emotion": "happy", "intensity": 0.6, "gap_ms": 500},
        )
        second.update(outcome="interrupted")
        self.p.control("clear")
        self.start()
        self.assertNotIn("previous", self.link.request.call_args.kwargs)

    def test_cut_during_prefetch_invalidates_both(self):
        first = self.start()[2]
        first.update(first_frame=0)
        self.p.current = 240
        self.p.advance(1)
        self.assertIsNone(self.start())
        self.assertEqual(self.h.phase, "prepared")
        self.assertEqual(self.link.request.call_args.kwargs["previous"]["gap_ms"], 0)
        self.p.control("clear")
        first.update(outcome="interrupted")
        self.h.check(None)
        self.assertEqual(self.h.metrics[1]["outcome"], "cancelled")
        self.assertIsNone(
            self.h.delivery_history.previous(
                self.p.index, self.p.epoch, self.p.now, None
            )
        )
