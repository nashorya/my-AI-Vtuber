"""Replay the invitation, vote and transition on the production show clock."""

import unittest

from program import Program, Slot, VOTE_SECONDS, schedule
from test_program import event


def live(slots=None):
    p = Program(slots or schedule(300), None, hosted=True)
    p.flexible = p.director.air = True
    return p


def invite(p):
    p.advance(13.5)
    p.begin_line("vote")
    p.current = 500
    p.advance(21)
    p.current = None
    p.finish_line()


class HostedVotes(unittest.TestCase):
    def test_natural_open_and_end(self):
        p = live()
        self.assertFalse(p.poll)
        self.assertNotIn("开场点播", p.context())
        p.control("end")
        self.assertEqual(p.scene, "outro")
        self.assertFalse(p.poll_visible())
        self.assertNotIn("下期候选", p.context())
        p.ingest(event("杂谈"))
        self.assertEqual(p.select()[2]["新消息"][-1], "杂谈")
        p.advance(p.until)
        self.assertTrue(p.stopped)

    def test_interrupted_invitation(self):
        p = live()
        p.begin_line("vote")
        self.assertFalse(p.poll)
        p.control("pause")
        p.control("resume")
        p.finish_line()
        self.assertFalse(p.poll)
        self.assertFalse(p.stats["vote_started"])

    def test_real_time_for_viewers_and_single_voter(self):
        p = live()
        invite(p)
        self.assertEqual(p.poll.deadline, 21 + VOTE_SECONDS)
        self.assertAlmostEqual(
            p.until + sum(x.duration for x in p.slots[p.index + 1 :]), 300
        )
        p.ingest(event("３"))
        p.ingest(event("1"))
        p.ingest(event("1"))
        self.assertEqual(p.stats["votes"], 1)
        self.assertEqual(len(p.poll.ballots), 1)
        p.advance(23)
        self.assertEqual(p.available_actions(), ["stay"])
        p.begin_line("next")
        p.finish_line()
        self.assertEqual(p.scene, "talk")
        p.advance(p.poll.deadline - 0.01)
        p.ingest(event("猜画"))
        p.advance(p.poll.deadline)
        p.ingest(event("画室"))
        self.assertEqual(p.messages[-1][-1], "画室")
        self.assertEqual(p.context()["结果"], "猜画")
        p.advance(p.poll.deadline + 3)
        self.assertTrue(p.poll_visible())
        p.begin_line("go:trip")
        p.finish_line()
        p.advance(p.until)
        self.assertEqual(p.scene, "reverse")
        self.assertEqual(p.stats["opening_result"], 1)

    def test_unique_choices_and_current_slot(self):
        slots = [
            Slot(n, 60)
            for n in ("talk", "talk", "portrait", "draw", "portrait", "outro")
        ]
        p = live(slots)
        p.control("skip")
        self.assertEqual(p.context()["可邀请点播"], ("锐评", "画室"))
        p.begin_line("vote")
        p.finish_line()
        p.ingest(event("2"))
        p.advance(p.poll.deadline)
        self.assertEqual(p.slots[2].scene, "draw")
        self.assertEqual(p.slots[0:2], slots[0:2])
        p.advance(p.until)
        self.assertEqual(p.scene, "draw")

    def test_keep_plan_on_tie_and_empty(self):
        for ballots in ([], ["猜画", "探险"]):
            p = live()
            invite(p)
            for i, text in enumerate(ballots, 1):
                p.ingest(event(text, uid=str(i)))
            p.advance(p.poll.deadline)
            self.assertIsNone(p.context()["结果"])
            p.advance(p.until)
            self.assertEqual(p.scene, "draw")

    def test_no_room_for_a_poll(self):
        for order in (
            ("talk", "draw", "outro"),
            ("talk", "draw", "draw", "outro"),
            ("talk", "draw", "trip", "outro"),
        ):
            p = live([Slot(n, 10) for n in order])
            self.assertNotIn("vote", p.available_actions())

    def test_controls_remain_available(self):
        p = live()
        invite(p)
        p.ingest(event("探险"))
        p.control("skip")
        self.assertEqual(p.scene, "draw")
        self.assertEqual(p.stats["vote_cancelled"], 1)
        p.budget_reason = "limit"
        p.settle_budget()
        self.assertEqual(p.scene, "outro")
        self.assertFalse(p.poll)
