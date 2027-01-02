"""Offline tests, no lesson data or network access required."""

import importlib
import unittest
from unittest.mock import patch


class WorkshopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Bootstrap the in-memory manifest; test logic must never start an AGY request.
        import course

        kept = {f"{n:02}-{l}": {} for n in range(1, 37) for l in [20, 50, 80, 100]}
        pending = dict(
            list(
                (k, kept.pop(k))
                for k in list(kept)
                if int(k[:2]) in [22, 14, 12, 20, 21, 34, 30, 19, 27, 26, 3, 35, 8, 16, 9, 31, 2]
                and k not in ("02-80", "02-100")
            )
        )
        with patch.object(course, "read", side_effect=[pending, kept, {}]):
            cls.w = importlib.import_module("workshop_v3")

    @patch("workshop_v3.series", return_value=[])
    def test_no_approval_on_preference(self, _series):
        w = self.w
        a = {"verdict": {"satisfied": False}}
        b = {"verdict": {"satisfied": True}}
        with (
            patch.object(w, "records", return_value=[a]),
            patch.object(
                w, "rounds", return_value=[dict(approved=None, prefer="A", takes={"A": a, "B": a})]
            ),
        ):
            self.assertIsNone(w.best("22-80"))
        with (
            patch.object(w, "records", return_value=[a]),
            patch.object(
                w, "rounds", return_value=[dict(approved="B", prefer="B", takes={"A": a, "B": b})]
            ),
        ):
            self.assertIs(w.best("22-80"), b)

    def test_attempt_must_be_new(self):
        p = dict(
            scene="a",
            intent="a",
            seconds=3,
            framing="upper",
            keys=[dict(ms=0), dict(ms=500, AngleX=30), dict(ms=1500, AngleX=0)],
        )
        with self.assertRaises(ValueError):
            self.w.validate(dict(A=p, B=p))
        q = dict(p, keys=[dict(ms=0), dict(ms=800, BrowVisible=1), dict(ms=1400, BrowVisible=0.5)])
        self.assertTrue(self.w.validate(dict(A=p, B=q)))
        self.assertEqual(["BrowVisible"], self.w.changed(dict(A=p, B=q)))
        q["keys"][1]["BrowVisible"] = 2
        with self.assertRaises(ValueError):
            self.w.validate(dict(A=p, B=q))

    def test_seen_is_required(self):
        with self.assertRaises(ValueError):
            self.w.checked(
                {
                    "A": dict(
                        seen=False,
                        evidence="a",
                        satisfied=True,
                        perceived=70,
                        lesson="a",
                        feeling="a",
                    )
                },
                ["A"],
            )
