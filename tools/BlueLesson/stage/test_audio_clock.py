"""Only a loopback OBS fixture. No account, real stream target or microphone."""

import io
import os
import struct
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import test_obs_publish
from blue_worker import BlueWorker
from obs_pipe import ObsInput
from obs_stress import check_speech
from record import BLOCK, FPS


class PlaybackTiming(unittest.TestCase):
    def test_old_pixels_cannot_follow_a_stall(self):
        obs = ObsInput(None, audio_master=True)
        obs.proc = SimpleNamespace(stdin=io.BytesIO())
        clock = obs.clock
        screen = SimpleNamespace(n=4)
        clock.receive(b"STUDIO_TICK 48")
        old = Mock()
        clock.picture(old, screen, 0)
        old.tobytes.assert_not_called()
        self.assertEqual(clock.position(screen), 48)
        self.assertEqual(clock.skipped, 45)
        screen.n += 1
        current = Mock()
        current.tobytes.return_value = b"current"
        clock.picture(current, screen, 0)
        self.assertEqual(
            obs.proc.stdin.getvalue(), struct.pack("<BI", 5, 48) + b"current"
        )

    def test_complete_cue_and_manual_cut(self):
        obs = ObsInput(None, audio_master=True)
        obs.proc = SimpleNamespace(stdin=io.BytesIO())
        obs.clock.voice(3, np.full(20 * BLOCK, 0.25))
        buf = obs.proc.stdin.getvalue()
        self.assertEqual(struct.unpack("<BII", buf[:9]), (4, 3, 40 * BLOCK))
        self.assertEqual(len(buf), 40 * BLOCK + 9)
        obs.clock.voice(8, None)
        self.assertEqual(obs.proc.stdin.getvalue()[-9:], struct.pack("<BII", 4, 8, 0))
        obs.cut()
        obs.clock.voice(9, None)
        self.assertEqual(obs.proc.stdin.getvalue()[-1:], b"\x01")

    def test_recovery_budget(self):
        worker = BlueWorker.__new__(BlueWorker)
        worker.history = []
        worker.restarts = 0
        worker._dispose = Mock()
        worker._start = Mock()
        worker._recover()
        worker._recover()
        with self.assertRaisesRegex(RuntimeError, "两次"):
            worker._recover()
        self.assertEqual(worker._start.call_count, 2)

    def test_recording_check_detects_inserted_silence(self):
        signal = np.random.default_rng(77).normal(0, 0.05, 8 * 24000)
        self.assertEqual(check_speech(signal, signal)["speech_shift_ms"], 0.0)
        gap = np.r_[signal[:48000], np.zeros(44400), signal[48000:]]
        self.assertGreater(check_speech(gap, signal)["speech_shift_ms"], 1800)


@unittest.skipUnless(os.getenv("BLUE_RELAY_EXE"), "needs local C# relay")
class SimulatedLive(unittest.TestCase):
    setUp = test_obs_publish.PublishTests.setUp
    tearDown = test_obs_publish.PublishTests.tearDown

    def test_clip_continues_and_stale_frames_are_dropped(self):
        with ObsInput(
            self.obs.exe, endpoint=self.fake.endpoint, audio_master=True
        ) as feed:
            self.assertTrue(self.fake.active)
            clock = feed.clock
            data = np.linspace(-0.5, 0.5, 60 * BLOCK)
            clock.voice(clock.next, data)
            time.sleep(1.85)
            self.assertTrue(self.fake.active)
            self.assertGreaterEqual(clock.next, 37)
            clock._write(struct.pack("<BI", 5, 0), bytes(1600 * 900 * 3))
            deadline = time.monotonic() + 6
            while clock.next < 3 * FPS and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertGreaterEqual(clock.next, 3 * FPS)
        self.assertEqual(clock.voice_ticks, 60)
        self.assertEqual(clock.stale, 1)
        self.assertGreaterEqual(clock.slates, 45)
        self.assertTrue(feed.stopped)
        self.assertEqual(self.fake.calls.count("StartStream"), 1)
        self.assertEqual(self.fake.calls.count("StopStream"), 1)

    def test_operator_can_cut_queued_speech(self):
        with ObsInput(
            self.obs.exe, endpoint=self.fake.endpoint, audio_master=True
        ) as feed:
            feed.clock.voice(feed.clock.next, np.full(300 * BLOCK, 0.1))
            time.sleep(0.3)
            feed.cut()
        self.assertTrue(feed.stopped)
        self.assertIsNotNone(feed.mute_ack_ms)
        self.assertLess(feed.clock.voice_ticks, 60)
        self.assertFalse(self.fake.active)
