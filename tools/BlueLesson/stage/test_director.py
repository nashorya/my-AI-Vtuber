"""Rundown decisions, vote isolation, frozen board and replays."""

import unittest

from her.live_program.games import Quiz
from program import Program, Slot
from presenter import validate
from showboard import Surface
from showcase import CAT
from test_program import event, show


class DirectorTests(unittest.TestCase):
    def test_after_speech_only(self):
        p = Program([Slot("talk", 25), Slot("draw", 50), Slot("outro", 12)], None)
        p.begin_line("next")
        p.current = 60
        p.ingest(event("请停播"))
        p.advance(1)
        self.assertEqual(p.scene, "talk")
        self.assertIsNone(p.select())
        p.current = None
        p.finish_line()
        self.assertEqual(p.scene, "draw")
        self.assertFalse(p.messages)
        self.assertEqual(p.stats["host_action"], 1)

    def test_controls_cancel_earlier_proposals(self):
        for command in ("pause", "stop", "mute", "takeover", "clear", "hold", "freeze"):
            with self.subTest(command):
                p = show("talk")
                p.begin_line("next")
                p.control(command)
                p.finish_line()
                self.assertEqual(p.index, 0)
                self.assertFalse(p.direction)
                self.assertEqual(p.stats["host_action_cancelled"], 1)

    def test_rest_is_bounded_and_does_not_override_takeover(self):
        p = show("talk")
        p.begin_line("rest")
        p.finish_line()
        p.advance(4.9)
        self.assertIsNone(p.select())
        p.advance(5)
        self.assertIsNotNone(p.select())
        self.assertNotIn("rest", p.available_actions())
        p = show("talk")
        p.begin_line("rest")
        p.finish_line()
        p.control("takeover")
        p.advance(8)
        self.assertTrue(p.pause)
        self.assertIsNone(p.select())
        self.assertEqual(p.stats["host_rest_ended"], 0)

    def test_no_jump_out_of_active_review_or_game(self):
        for scene in ("draw", "trip"):
            self.assertEqual(show(scene).available_actions(), ["stay"])
        for scene, command in (("portrait", "评我"), ("reverse", "我来画")):
            p = show(scene)
            p.begin_line("next")
            p.ingest(event(command))
            p.finish_line()
            self.assertEqual(p.scene, scene)
            self.assertFalse(p.direction)

    def test_early_end_goes_to_outro_and_counts_poll_once(self):
        p = Program(
            [
                Slot("talk", 2),
                Slot("portrait", 60),
                Slot("draw", 30),
                Slot("outro", 10),
            ],
            None,
        )
        p.advance(2)
        p.begin_line("finish")
        p.finish_line()
        self.assertEqual(p.scene, "outro")
        p.ingest(event("杂谈"))
        p.advance(8)
        p.ingest(event("探险"))
        self.assertEqual(p.context()["结果"], "杂谈")
        p.advance(12)
        self.assertTrue(p.stopped)
        self.assertEqual(p.stats["poll_closed"], 1)
        self.assertEqual(p.stats["outro_result"], 1)

    def test_reject_arbitrary_and_out_of_phase_actions(self):
        for action in ("stop", "open", "finish", "next", "rest", [], None):
            with self.subTest(action=action), self.assertRaises(ValueError):
                validate(
                    dict(take="01-50", weight=0.9, flow=action), show(), {"01-50": {}}
                )


class RoundTests(unittest.TestCase):
    def round(self):
        p = show()
        p.apply({"strokes": CAT})
        p.advance(1.0)
        p.ingest(event("我猜是饭团", "1"))
        p.ingest(event("猜土豆", "1"))
        p.ingest(event("猜狐狸", "2"))
        p.ingest(event("我猜是验证码", "3"))
        p.ingest(event("我猜是猫头鹰", "4"))
        p.advance(5.65)
        p.ingest(event("我猜是黑猫！给它系个红蝴蝶结，再配个游戏手柄吧！"))
        return p

    def test_freeze_without_renderer_and_replay_only_visible_fraction(self):
        p = self.round()
        board = Surface(p)
        before = board.clean().tobytes()
        review = p.quiz.review
        self.assertAlmostEqual(review.frozen, 7.345)
        p.ingest(event("回放 9"))
        self.assertFalse(review.stroke.ballots)
        p.ingest(event("回放 ８"))
        for t in [0, 0.1, 1, 2.5, 4]:
            p.advance(review.deadline + t)
            n, progress = review.replay(p.now)
            self.assertEqual(n, 8)
            self.assertTrue(7 <= progress <= review.frozen)
            board.paint(p.now)
            self.assertEqual(before, board.clean().tobytes())
        self.assertEqual(p.stats["pen_stopped"], 1)
        self.assertEqual(p.stats["review_result"], 1)
        self.assertEqual(p.book.top(), [("汽水", 1)])

    def test_separate_ballots_fullwidth_dedup_and_cutoff(self):
        p = self.round()
        review = p.quiz.review
        self.assertEqual(review.guesses, ("饭团", "狐狸"))
        for i, text in enumerate(["A", "B", "Ａ", "+1", "－1", "第 3 笔", "回放４"]):
            p.ingest(event(text, mid=str(i)))
        p.ingest(event("B", mid="1"))
        p.ingest(event("B", uid=""))
        self.assertEqual(review.miss.result(), "A")
        self.assertEqual(review.stroke.result(), 4)
        self.assertEqual(p.poll.result(), "-1")
        p.advance(review.deadline)
        p.ingest(event("B"))
        p.ingest(event("回放5"))
        p.ingest(event("+1"))
        self.assertEqual(review.miss.result(), "A")
        self.assertEqual(review.stroke.result(), 4)
        self.assertEqual(p.poll.result(), "+1")
        self.assertNotIn("饭团", str(p.log))
        self.assertFalse(p.messages)

    def test_ties_empty_and_no_ink(self):
        p = show()
        p.ingest(event("猜狐狸", "1"))
        p.ingest(event("猜西瓜", "2"))
        p.ingest(event("黑猫"))
        p.ingest(event("A", "1"))
        p.ingest(event("B", "2"))
        p.advance(8)
        self.assertIsNone(p.quiz.review.replay(p.now))
        self.assertIsNone(p.quiz.review.result()["best"])
        Surface(p).paint(p.now)

    def test_append_undo_preserves_only_shared_mark_progress(self):
        q = Quiz("cat", 0)
        q.edit(0, CAT[:2])
        q.edit(1, CAT[2:4])
        self.assertAlmostEqual(q.progress(1), 1.3)
        q.edit(2, ["undo", "undo", "undo", CAT[5]])
        self.assertEqual(q.progress(2), 1)
        with self.assertRaises(ValueError):
            q.edit(3, [CAT[0], ["bad"]])
        self.assertEqual(len(q.board.lines), 2)
        with self.assertRaises(ValueError):
            q.edit(q.deadline, ["clear"])
