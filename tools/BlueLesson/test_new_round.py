"""Offline regression tests for evidence and selection in the new rehearsal."""

import unittest
from pathlib import Path
from unittest.mock import patch

from new_round import MODEL, ORDER, evaluate, levels, observe, sha
from round_report import catalog, moment


def take(accepted, stage=0):
    plan = dict(intent="check", keys=[])
    return dict(
        idx=22,
        emotion="慌张",
        scene="发现直播素材拿错了",
        targets=[20, 80],
        folder=f"newcourse/22-{stage}",
        plans={"20": plan, "80": plan},
        mesh_revision=5,
        extensions={"20": [], "80": ["ClosedArc"]},
        framing="upper",
        source="key",
        actor="a",
        review="r",
        verdict={"20": {"satisfied": accepted}, "80": {"satisfied": False}},
    )


class TestRound(unittest.TestCase):
    def test_complete_order(self):
        self.assertEqual(sorted(ORDER), list(range(1, 37)))

    def test_no_promotion(self):
        accepted, todo = catalog([take(False)])
        self.assertFalse(accepted)
        self.assertEqual(todo["22-80"]["offset_ms"], 5000)
        self.assertEqual(todo["22-80"]["extensions"], ["ClosedArc"])
        self.assertEqual(moment(69.25), "01:09")

    def test_review_required(self):
        accepted, todo = catalog([take(False), take(True, 1)])
        self.assertEqual(set(accepted), {"22-20"})
        self.assertEqual(set(todo), {"22-80"})
        self.assertEqual(accepted["22-20"]["video"], "newcourse/22-1/full.mp4")

    def test_keep_original(self):
        with self.assertRaises(AssertionError):
            catalog([take(True), take(False, 1)])

    def test_bad_source(self):
        ans = dict(seen=True, evidence=["a", "b", "c"], usable=False)
        record = dict(info=dict(bvid="k", sha256=sha(b"video")), model=MODEL, notes=ans)
        job = dict(mp4_sha256=sha(b"video"), model=MODEL, answer=ans)
        with (
            patch("new_round.read", side_effect=[record, job]),
            patch.object(Path, "read_bytes", return_value=b"video"),
        ):
            with self.assertRaises(ValueError):
                observe(dict(id="k", use="test"))
        with (
            patch("new_round.read", side_effect=[record, job]),
            patch.object(Path, "read_bytes", return_value=b"truncated"),
        ):
            with self.assertRaises(AssertionError):
                observe(dict(id="k", use=""))

    def test_timeline(self):
        guide = {"eyes": "x", "mouth": "y", "recovery": "z"}
        self.assertIn("15至20秒为100档", evaluate(1, levels, guide))
        self.assertIn("5至10秒为100档", evaluate(1, [20, 100], guide))

    def test_carry_verified_notes_only(self):
        import tempfile
        from study import save
        from from_observation import later_practice

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(later_practice(22, root), "")
            d = sha(b"evidence")
            reply = dict(
                takeaway="a", eyes="b", mouth="c", timing="d", groups={"4": "急促", "5": "余韵"}
            )
            saved = dict(job="verified", answer=reply, model=MODEL, evidence=d)
            (root / "recap").mkdir()
            save(root / "recap" / ("notes_" + d[:12] + ".json"), saved)
            save(root / "recap.json", saved)
            self.assertIn("急促", later_practice(22, root))
            self.assertNotIn("余韵", later_practice(22, root))
            saved["answer"]["eyes"] = "altered"
            save(root / "recap.json", saved)
            with self.assertRaises(AssertionError):
                later_practice(22, root)
