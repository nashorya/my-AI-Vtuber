"""Stage-clock regressions. Replay the observed time boundaries with synthetic chat."""

import base64
import json
import unittest
from unittest.mock import Mock

from presenter import Presenter
from program import Program, Slot


def send(p, text, mid, uid="8"):
    p.ingest(
        {
            "uid": uid,
            "sender": "来宾",
            "mid": str(mid),
            "source": "openblive",
            "text": text,
        }
    )


def show():
    p = Program([Slot("talk", 223.958), Slot("outro", 20)], None)
    p.director.air = True
    return p


class Followups(unittest.TestCase):
    def test_122292_visible_just_before_a_waiting_painter_scene(self):
        p = Program(
            [
                Slot("talk", 54.333),
                Slot("draw", 69.75, "cat"),
                Slot("reverse", 69.542, "moon"),
                Slot("talk", 30),
            ],
            None,
        )
        p.advance(54.333)
        p.advance(111)
        p.advance(122.292)
        send(p, "画得好快呀", 1)
        self.assertEqual(p.stats["on_screen"], 1)
        p.advance(124.083)
        self.assertEqual(p.scene, "reverse")
        self.assertEqual(p.select()[2]["新消息"][-1], "画得好快呀")
        self.assertEqual(p.stats["chat_carried"], 1)
        p.advance(131)
        send(p, "答案是月亮", 2)
        self.assertFalse(p.messages)
        send(p, "你好呀", 3)
        self.assertTrue(p.messages)
        send(p, "我来画", 4)
        self.assertTrue(p.reverse)
        self.assertFalse(p.messages)
        send(p, "我要剧透", 5)
        self.assertFalse(p.messages)

    def test_safe_batch_and_vote_across_two_resets(self):
        p = show()
        p.advance(208.083)
        send(p, "窗边有朵云", 1)
        p.advance(214.458)
        self.assertEqual(p.select()[2]["新消息"][-1], "窗边有朵云")
        p.advance(219)
        send(p, "在吗", 2)
        send(p, "听得到吗", 3)
        p.advance(223.958)
        self.assertEqual(p.scene, "outro")
        p.advance(227)
        send(p, "杂谈", 4)
        send(p, "晚上好", 5)
        p.advance(235.958)
        self.assertTrue(p.outro_tally)
        self.assertEqual(p.poll.result(), "杂谈")
        state = p.select()[2]
        self.assertEqual(state["新消息"][-1], "在吗")
        self.assertEqual(
            [line[-1] for line in state["同批弹幕"]], ["听得到吗", "晚上好"]
        )
        self.assertEqual(p.selected_events, [2, 3, 5])
        self.assertEqual(p.stats["audience_vote"], 1)
        self.assertFalse(p.messages)
        self.assertNotIn("听得到吗", str(p.log))
        self.assertNotIn("来宾", str(p.log))

    def test_outro_pending_reply_across_tally_and_scheduled_end(self):
        p = show()
        p.advance(223.958)
        p.advance(228.042)
        send(p, "下次见", 1)
        reply = {
            "take": "07-50",
            "flow": "stay",
            "weight": 0.5,
            "text": "好呀，下次见。",
            "keys": [{"look": "chat", "t": 0}, {"look": "rest", "t": 100}],
        }
        link = Mock()
        link.request.side_effect = [
            {"text": json.dumps(reply), "dt": 13.5},
            {"pcm": base64.b64encode(b"\x00\x10" * 8000).decode(), "dt": 3},
        ]
        host = Presenter(p, {"07-50": {"emotion": "开心"}}, link)
        self.addCleanup(host.close)
        host.check(None)
        host.job.result(1)
        p.advance(235.958)
        self.assertTrue(p.outro_tally)
        p.advance(241.542)
        host.check(None)
        host.job.result(1)
        p.advance(244.542)
        line, _, metrics = host.check(None)
        self.assertEqual(line["text"], reply["text"])
        self.assertEqual(metrics["event_numbers"], [1])
        self.assertEqual(metrics["outcome"], "started")
        self.assertEqual(link.request.call_count, 2)
        p.advance(246)
        self.assertTrue(p.stopped)

    def test_operator_stop_and_skip_drop_queued_comments(self):
        for control in ["skip", "clear", "end", "stop", "takeover"]:
            p = show()
            send(p, "在吗", 1)
            p.control(control)
            self.assertFalse(p.messages)
            self.assertEqual(p.stats["chat_carried"], 0)

    def test_do_not_forward_active_guesses_or_portrait_comments(self):
        p = Program([Slot("reverse", 20, "moon"), Slot("talk", 30)], None)
        send(p, "我来画", 1)
        send(p, "猫咪", 2)
        p.advance(20)
        self.assertNotIn("新消息", p.select()[2])
        p = Program([Slot("portrait", 20), Slot("talk", 30)], None)
        send(p, "别人的评价", 1)
        p.advance(20)
        self.assertNotIn("新消息", p.select()[2])

    def test_no_unbounded_multi_message_or_private_input(self):
        p = show()
        send(p, "密码123456", 1)
        for i in range(9):
            send(p, f"第{i}个", str(i + 2), str(i + 10))
        state = p.select()[2]
        self.assertEqual(len(state["同批弹幕"]), 5)
        self.assertEqual(len(p.messages), 3)
        self.assertNotIn("密码", str(state))
        self.assertNotIn("openblive/", str(state))
        self.assertEqual(p.stats["rejected"], 1)

    def test_repeated_text_is_not_a_new_vote(self):
        p = show()
        send(p, "你好", 1)
        send(p, "你好", 2)
        send(p, "你好", 3, "10")
        self.assertEqual(p.stats["chat_suppressed"], 1)
        self.assertEqual(p.select()[2]["同批弹幕"][0][-1], "你好")
        self.assertEqual(p.selected_events, [1, 3])
