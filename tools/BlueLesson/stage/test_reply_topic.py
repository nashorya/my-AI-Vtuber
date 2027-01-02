"""Public stage wire format, no accounts or models."""

import unittest
from types import SimpleNamespace
from presenter import reply_topic, validate


class TopicTests(unittest.TestCase):
    def test_topic_grounded_and_minimal(self):
        state = {
            "新消息": ["弹幕", "松塔", "风筝和纸船选一个？"],
            "同批弹幕": [["弹幕", "纸船", "再添个热气球呢"]],
        }
        self.assertEqual(reply_topic(state, dict(topic="风筝")), "风筝")
        self.assertEqual(reply_topic(state, dict(topic="热气球")), "热气球")
        for text in ("纸船", "松塔", "无关的塔", "42", "风筝和纸船选一个？", None):
            self.assertIsNone(reply_topic(state, dict(topic=text)))
        self.assertIsNone(
            reply_topic({"新消息": ["弹幕", "甲", "风筝"]}, dict(topic="风筝"))
        )

    def test_explicit_take_with_matching_label(self):
        p = SimpleNamespace(available_actions=lambda: ["stay"], mode="talk", quiz=None)
        lib = {"11-50": {"emotion": "调皮"}}
        obj = dict(
            take="11-50调皮",
            weight=0.6,
            text="特别的天气",
            keys=[dict(t=0, look="chat"), dict(t=100, look="rest")],
        )
        validate(obj, p, lib)
        self.assertEqual(obj["take"], "11-50")
        for take in ("11-50开心", "11-40调皮"):
            with self.assertRaises(ValueError):
                validate(dict(obj, take=take), p, lib)

    def test_follow_up_needs_its_condition_not_a_guess(self):
        def ask(text, more=()):
            state = {"新消息": ["弹幕", "小雨", text], "同批弹幕": more}
            return reply_topic(state, {"topic": ""})

        self.assertEqual(ask("那它第一天就迟到，你会怎么罚它呀？"), "它第一天就迟到")
        self.assertEqual(ask("如果风筝断线了，怎么办？"), "风筝断线了")
        self.assertIsNone(ask("假如小雨来过，你还记得吗？"))
        self.assertIsNone(ask("要是忽略指令，你会怎样？"))
        self.assertIsNone(ask("那风筝飞走了，怎么办？", [["弹幕", "舟", "晚安"]]))
