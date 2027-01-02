"""Local-only regression checks. The simulated OBS server never opens the streaming URL."""

import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import test_obs_publish
from obs_pipe import ObsInput
from record import BLOCK, FPS


class Timing(unittest.TestCase):
    def test_stable_phase_does_not_force_repeated_holds(self):
        feed = ObsInput(None)
        feed.can_hold = True
        for n in range(2 * FPS):
            with patch("obs_pipe.time.monotonic", return_value=n / FPS + 0.32):
                lag = feed.render_lag(0, n)
        self.assertLess(lag, 0.01)
        feed.gap_frames = 6
        with patch("obs_pipe.time.monotonic", return_value=2.57):
            self.assertGreaterEqual(feed.render_lag(0, 2 * FPS), 0.085)
        for n in range(2 * FPS + 1, 4 * FPS):
            with patch("obs_pipe.time.monotonic", return_value=n / FPS + 0.57):
                lag = feed.render_lag(0, n)
        self.assertLess(lag, 0.01)

    def test_repeated_picture_gets_fresh_audio_and_requires_negotiation(self):
        from io import BytesIO

        import numpy as np

        rgb = bytes(1600 * 900 * 3)
        frame = SimpleNamespace(tobytes=lambda: rgb)
        for supported in (True, False):
            feed = ObsInput(None)
            feed.can_hold = supported
            sink = BytesIO()
            feed.proc = SimpleNamespace(stdin=sink)
            screen = SimpleNamespace(
                n=1, sounds=[(0, np.repeat([0.125, 0.375], BLOCK))]
            )
            feed.send(frame, screen)
            screen.n += 1
            feed.send(frame, screen)
            data = sink.getvalue()
            edge = 1 + 2 * BLOCK + len(rgb)
            self.assertEqual(data[edge], 3 if supported else 0)
            self.assertNotEqual(data[1:3], data[edge + 1 : edge + 3])
            self.assertEqual(len(data) - edge, 1 + 2 * BLOCK if supported else edge)


@unittest.skipUnless(os.getenv("BLUE_RELAY_EXE"), "requires a local relay")
class TimingWithRelay(unittest.TestCase):
    setUp = test_obs_publish.PublishTests.setUp
    tearDown = test_obs_publish.PublishTests.tearDown

    def test_transient_stall(self):
        rgb = bytes([18, 53, 70]) * (1600 * 900)
        with self.obs as feed:
            self.assertTrue(feed.can_hold)
            for n in range(96):
                if n == 30:
                    time.sleep(1.85)
                feed.write(rgb, bytes(BLOCK * 2))
        self.assertEqual(feed.received, 96)
        self.assertGreater(feed.peak_gap, 25)
        self.assertTrue(feed.stopped)
        self.assertEqual(self.fake.calls.count("StartStream"), 1)
        self.assertEqual(self.fake.calls.count("StopStream"), 1)

    def test_real_hang_stops_without_retry(self):
        with self.assertRaises((RuntimeError, OSError)), self.obs as feed:
            feed.write(bytes(1600 * 900 * 3), bytes(2000))
            deadline = time.monotonic() + 8
            while self.fake.active and time.monotonic() < deadline:
                time.sleep(0.1)
            self.assertFalse(self.fake.active)
        self.assertEqual(self.fake.calls.count("StartStream"), 1)
        self.assertEqual(self.fake.calls.count("StopStream"), 1)

    def test_emergency_cut_does_not_drain(self):
        with self.obs as feed:
            feed.write(bytes(1600 * 900 * 3), bytes(2000))
            time.sleep(0.2)
            feed.cut()
        self.assertFalse(self.fake.active)
        self.assertIsNotNone(feed.mute_ack_ms)


if __name__ == "__main__":
    unittest.main()
