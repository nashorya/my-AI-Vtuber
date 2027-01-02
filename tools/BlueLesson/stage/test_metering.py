import time
import unittest

from metering import Budget, latency, readings
from presenter import Presenter, report
from showboard import Surface
from test_program import Link, show


class BudgetTests(unittest.TestCase):
    def test_threshold_currency_and_invalid(self):
        for value in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                Budget("USD", value)
        b = Budget("USD", 0.3)
        self.assertIsNone(b.reason([]))
        self.assertEqual(b.reason([dict(cost=None)]), "model_price_unknown")
        self.assertEqual(
            b.reason([dict(cost=dict(amount=0.1, currency="CNY"))]),
            "model_price_unknown",
        )
        calls = [dict(cost=dict(amount=x, currency="USD")) for x in [0.1, 0.2]]
        self.assertEqual(b.reason(calls), "model_cost")
        self.assertIsNone(b.reason(calls[:1]))

    def test_character_cap_before_submit(self):
        b = Budget(chars=10)
        self.assertIsNone(b.reason([{"voice_chars": 4}], 6))
        self.assertEqual(b.reason([{"voice_chars": 4}], 7), "voice_characters")
        with self.assertRaises(ValueError):
            Budget(chars=0)

    def test_separate_weekly_and_five_hour_reserves(self):
        calls = [
            {
                "quota": [
                    {
                        "before": {"weekly": 49, "five_hour": 78},
                        "after": {"weekly": 48, "five_hour": 73},
                        "weekly_pp": 1,
                        "five_hour_pp": 5,
                    }
                ]
            }
        ]
        self.assertEqual(Budget(weekly=48).reason(calls), "weekly_reserve")
        self.assertEqual(Budget(five_hour=75).reason(calls), "five_hour_reserve")
        self.assertIsNone(Budget(five_hour=70).reason(calls))
        calls.append(
            {
                "quota": [
                    {
                        "overlap": True,
                        "after": {"weekly": 47, "five_hour": 71},
                        "weekly_pp": 1,
                    }
                ]
            }
        )
        calls.append(
            {
                "quota": [
                    {
                        "before": {"weekly": 47},
                        "after": {"weekly": 100},
                        "weekly_pp": -53,
                    }
                ]
            }
        )
        r = readings(calls)
        self.assertEqual(r["weekly"]["last_after"], 100)
        self.assertEqual(r["weekly"]["measured_calls"], 1)
        self.assertEqual(r["weekly"]["measured_pp"], 1)
        self.assertEqual(r["overlapping"], 1)
        self.assertEqual(Budget(five_hour=70).reason(calls), "five_hour_unknown")
        self.assertIsNone(readings([])["weekly"]["measured_pp"])

    def test_stop_after_model_keeps_playing_audio_no_more_voice(self):
        for budget in (Budget(chars=1), Budget("USD", 2.0), Budget(weekly=1)):
            with self.subTest(budget):
                link = Link()
                p = show("draw")
                p.current = 100
                presenter = Presenter(p, {"01-50": {"emotion": "开心"}}, link, budget)
                self.addCleanup(presenter.close)
                for i in range(100):
                    presenter.check(Surface(p))
                    if p.budget_reason:
                        break
                    time.sleep(0.002)
                self.assertTrue(p.budget_reason)
                self.assertEqual(len(link.data), 1)
                p.settle_budget()
                self.assertEqual(p.current, 100)
                p.current = None
                p.settle_budget()
                self.assertEqual(p.scene, "outro")
                self.assertFalse(p.select())
                self.assertIsNone(presenter.check(Surface(p)))
                self.assertEqual(len(link.data), 1)
                p.advance(3.1)
                self.assertTrue(p.stopped)
                self.assertEqual(
                    report(p, presenter.metrics)["budget_stop_reason"], p.budget_reason
                )

    def test_stages_of_latency(self):
        metrics = [
            dict(
                origin="audience",
                received=1,
                selected=2,
                ready=3.6,
                first_sound=4,
                model_s=1,
                first_pcm_s=0.4,
                voice_s=0.5,
                end=7,
            ),
            dict(origin="host", received=8, selected=8, model_s=2.1),
        ]
        r = latency(metrics)
        self.assertEqual(r["audience_to_selection"]["samples"], 1)
        self.assertEqual(r["selection_to_local_start"]["median"], 2)
        self.assertEqual(r["local_play_queue"]["median"], 0.4)
        self.assertEqual(r["local_playback"]["median"], 3)
        self.assertIsNone(r["viewer"])
