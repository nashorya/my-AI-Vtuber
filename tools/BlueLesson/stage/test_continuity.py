"""Regression coverage for recovery, privacy and post-show records."""

from concurrent.futures import wait
from pathlib import Path
import hashlib
import json
import tempfile
import unittest
from unittest.mock import Mock

from after_show import diagnostics, follow_up
from her.live_program.public_visits import Visits, LIFETIME
from presenter import Presenter
from record import put
from review_show import spans, validate
from rundown import AirCheck, Status
from stage_link import StageFailure
from test_program import show, event
from test_review_show import VERDICT, report, TRACK, SAMPLE


class ReturnTest(unittest.TestCase):
    def setUp(self):
        self.now = 123.0
        self.room = "513"
        self.uid = "424242"
        self.identity = "openblive/" + self.uid
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.store = Visits(self.folder, self.room, clock=lambda: self.now, create=True)
        self.check = AirCheck(self.room, "test-event", True)
        for i in range(1, 3):
            self.check.observe(
                Status(
                    self.room, "test-event", 121 + i, 1, True, i, i * 64, True, True
                ),
                self.now,
            )

    def add(self):
        self.assertTrue(self.store.archive(self.check, self.now, {self.uid}))
        p = show("talk")
        p.visits = self.store
        return p

    def test_empty_rehearsal_cannot_add_people(self):
        p = show("talk")
        p.visits = self.store
        p.ingest(event("初次见面", self.uid))
        self.assertNotIn("回访提示", p.select()[2])
        self.assertFalse(self.store.returning(self.identity))
        self.assertNotIn(self.uid.encode(), self.store.path.read_bytes())

    def test_must_confirm_media_and_room(self):
        for check in (AirCheck(self.room, "show"), AirCheck(self.room, "show", True)):
            with self.assertRaises(ValueError):
                self.store.archive(check, self.now, {self.uid})
        with self.assertRaises(ValueError):
            self.store.archive(self.check, self.now, {"0"})
        self.now += 8
        with self.assertRaises(ValueError):
            self.store.archive(self.check, self.now, {self.uid})

    def test_nickname_is_not_identity(self):
        p = self.add()
        for index, identifier in enumerate(("777", "0", self.uid)):
            p.advance(index * 2)
            p.ingest(event("早上好", identifier))
            ctx = p.select()[2]
            self.assertEqual("回访提示" in ctx, identifier == self.uid)
            self.assertNotIn(
                identifier if len(identifier) > 5 else "openblive/", json.dumps(ctx)
            )
        p.advance(7)
        p.ingest(event("又来了", self.uid, name="换个名字"))
        self.assertNotIn("回访提示", p.select()[2])
        self.assertNotIn(self.uid.encode(), self.store.path.read_bytes())

    def test_anonymous_operator_and_fixtures_never_match(self):
        p = self.add()
        for i, source in enumerate(("operator", "simulation")):
            p.advance(i * 2)
            p.ingest(dict(event("早", self.uid), source=source))
            self.assertNotIn("回访提示", p.select()[2])
        self.assertEqual(p.stats["returning_selected"], 0)

    def test_only_room_and_time_match(self):
        self.add()
        self.assertTrue(
            Visits(self.folder, self.room, clock=lambda: self.now).returning(
                self.identity
            )
        )
        self.assertFalse(
            Visits(self.folder, "514", clock=lambda: self.now).returning(self.identity)
        )
        self.now += LIFETIME
        self.assertFalse(self.store.returning(self.identity))

    def test_forget_while_paused_and_invalid_nickname(self):
        p = self.add()
        p.ingest(event("你好", self.uid))
        p.select()
        before = p.epoch
        p.control("pause")
        p.ingest(event("忘记我", self.uid, name="联系方式1234567"))
        self.assertTrue(p.pause)
        self.assertGreater(p.epoch, before)
        self.assertFalse(self.store.returning(self.identity))
        self.assertFalse(self.store.archive(self.check, self.now, {self.uid}))
        self.assertFalse(
            Visits(self.folder, self.room, clock=lambda: self.now).returning(
                self.identity
            )
        )
        self.assertNotIn(self.uid, json.dumps(p.log))

    def test_forged_forget_does_not_erase(self):
        p = self.add()
        p.ingest(dict(event("忘记我", self.uid), source="operator"))
        p.ingest(event("忘记我", "801"))
        self.assertTrue(self.store.returning(self.identity))


class RecoveryTest(unittest.TestCase):
    def make(self, ready=True):
        p = show("talk")
        link = Mock()
        link.request.return_value = dict(ready=ready, model="gemini-helium-low")
        host = Presenter(p, {}, link)
        self.addCleanup(host.close)
        for _ in range(3):
            p.fail(True)
        self.assertTrue(p.pause)
        host.reconnect(15)
        return p, host, link

    def test_wall_clock_resume_without_replaying(self):
        p, host, link = self.make()
        p.ingest(event("过时信息"))
        host.reconnect(17.99)
        link.request.assert_not_called()
        host.reconnect(18)
        host.probe.result(timeout=1)
        host.reconnect(18.1)
        self.assertFalse(p.pause)
        self.assertEqual(p.now, 0)
        self.assertFalse(p.messages)
        p.ingest(event("新信息"))
        self.assertEqual(p.select()[2]["新消息"][-1], "新信息")
        link.request.assert_called_once_with(op="health")

    def test_control_overrides_inflight_probe(self):
        for action in ("pause", "takeover", "mute", "clear", "freeze", "hold", "stop"):
            p, host, _ = self.make()
            host.reconnect(18)
            host.probe.result(timeout=1)
            p.control(action)
            host.reconnect(19)
            self.assertTrue(p.pause)
            self.assertIsNone(p.recovery)

    def test_limited_probes_need_manual_after_exhaustion(self):
        p, host, link = self.make(False)
        for at in (18, 25, 38):
            host.reconnect(at)
            host.probe.result(timeout=1)
            host.reconnect(at + 0.1)
        host.reconnect(100)
        self.assertEqual(link.request.call_count, 3)
        self.assertTrue(p.pause)
        self.assertIsNone(p.recovery)
        self.assertEqual(p.stats["manual_required"], 1)

    def test_protocol_errors_stay_paused(self):
        p = show()
        for _ in range(3):
            p.fail(False)
        self.assertIsNone(p.recovery)
        self.assertTrue(p.pause)

    def test_auth_and_quota_do_not_retry(self):
        for status in (401, 403, 429):
            p = show()
            link = Mock()
            link.request.side_effect = StageFailure(dict(status=status, error="test"))
            host = Presenter(p, {}, link)
            self.addCleanup(host.close)
            host.check(None)
            wait([host.job], timeout=1)
            host.check(None)
            p.advance(12)
            host.check(None)
            self.assertEqual(p.budget_reason, "provider_unavailable")
            self.assertEqual(link.request.call_count, 1)

    def test_failed_recovery_cycles_are_bounded(self):
        p, host, link = self.make()
        for t in (18, 32):
            host.reconnect(t)
            host.probe.result(timeout=1)
            host.reconnect(t + 0.01)
            for _ in range(3):
                p.fail(True)
            host.reconnect(t + 1)
        self.assertEqual(link.request.call_count, 2)
        self.assertTrue(p.pause)
        self.assertIsNone(p.recovery)


class DiagnosticsTest(unittest.TestCase):
    def test_timestamps_use_real_frames_after_freeze(self):
        d = report()
        d.update(frames=156, events={}, turns=[])
        d["timeline"][0]["frame"] = 126
        d["timeline"][1]["frame"] = 150
        (item,) = list(spans(d, [dict(TRACK, frame=126)], {"08-50": SAMPLE}))
        self.assertEqual((item["start"], item["end"]), (126, 150))
        diag = diagnostics(d)
        self.assertEqual(diag["play_s"], 1)
        self.assertEqual(diag["longest_gaps"][0]["duration_s"], 5.25)
        self.assertIsNone(diag["selections"])

    def test_only_revised_approved_focus_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            clip = folder / "review-01.mp4"
            clip.write_bytes(b"approved")
            sha = hashlib.sha256(clip.read_bytes()).hexdigest()
            manifest = dict(
                fixture=True, private=True, clips=[dict(take="03-50", sha256=sha)]
            )
            put(folder / "clips.json", manifest)
            data = dict(
                private=True,
                sha256=sha,
                status="reviewed",
                model="gemini-helium-low",
                assessment=dict(VERDICT, focus="mouth", next_show="不应复制"),
            )
            put(folder / "verdict-01.json", data)
            self.assertEqual(follow_up(folder, True), [])
            data["assessment"]["verdict"] = "revise"
            put(folder / "verdict-01.json", data)
            with self.assertRaises(ValueError):
                follow_up(folder, False)
            (cue,) = follow_up(folder, True)
            self.assertIn("嘴角", cue["注意"])
            self.assertNotIn("不应复制", str(cue))
            clip.write_bytes(b"new")
            with self.assertRaises(ValueError):
                follow_up(folder, True)

    def test_unknown_focus_does_not_pass(self):
        with self.assertRaises(ValueError):
            validate(json.dumps(dict(VERDICT, focus="arbitrary")))


class TransitionTests(unittest.TestCase):
    def test_prepare_only_one_voice_note_and_no_effects(self):
        import base64
        import intermission

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "testnote"
            link = Mock()
            link.info = {"voice": "unit-test"}
            link.request.return_value = dict(
                pcm=base64.b64encode(b"\x10\x01" * 10000).decode(),
                first_pcm=0.02,
                dt=0.1,
            )
            intermission.prepare(folder, lambda: link)
            link.request.assert_called_once_with(op="voice", text=intermission.LINE)
            link.close.assert_called_once()
            signal, lips = intermission.load(folder, "unit-test")
            self.assertEqual(len(signal), len(lips) * 1000)
            with self.assertRaises(ValueError):
                intermission.load(folder, "other")
            with self.assertRaises(FileExistsError):
                intermission.prepare(folder, lambda: link)
            (folder / "line.pcm").write_bytes(b"other")
            with self.assertRaises(ValueError):
                intermission.load(folder, "unit-test")
            self.assertEqual(link.request.call_count, 1)

    def test_takeover_cuts_this_note_only(self):
        from studio import Screen
        import intermission

        s = object.__new__(Screen)
        s.wait_start = 20
        s.clock = Mock()
        s.n = 24
        s.p = show("talk")
        s.monitor = False
        s.wait_note = intermission.decode(b"\x10\x01" * 10000)
        s.sounds = [(0, b"previous"), (20, s.wait_note[0])]
        s.stop_wait()
        s.clock.voice.assert_called_once_with(24, None)
        self.assertEqual(len(s.sounds[-1][1]), 4000)
        self.assertEqual(s.sounds[0][1], b"previous")
        self.assertEqual(s.p.stats["transition_interrupted"], 1)
        self.assertIsNone(s.wait_start)

    def test_wrong_pcm_never_plays(self):
        import intermission

        for raw in (b"", bytes(7001), bytes(12000), bytes(145000)):
            with self.assertRaises(ValueError):
                intermission.decode(raw)


class SpeechTransportTests(unittest.TestCase):
    def test_legacy_packet_and_invalid_lengths(self):
        import speech_wire as wire

        data = b"\x34\x23" * 40000
        packet = wire.pack_voice(data, "pcm")
        self.assertEqual(wire.receive_voice(packet, "pcm")[0], data)
        for bad in (
            {},
            dict(packet, opus="both"),
            {"pcm": "invalid"},
            {"opus": "QQ==", "raw_bytes": 12},
        ):
            with self.assertRaises(ValueError):
                wire.receive_voice(bad, "opus")

    def test_opus_recovers_exact_duration_and_reduces_bytes(self):
        import speech_wire as wire
        import numpy as np

        signal = (np.sin(np.arange(48375) * 0.12) * 9000).astype("<i2")
        packet = wire.pack_voice(signal.tobytes(), "opus")
        self.assertIn("opus", packet)
        pcm, stats = wire.receive_voice(packet, "opus")
        self.assertEqual(len(pcm), len(signal) * 2)
        self.assertLess(stats["payload_bytes"], len(pcm) // 3)
        self.assertGreater(np.corrcoef(signal, np.frombuffer(pcm, "<i2"))[0, 1], 0.99)
        with self.assertRaises(ValueError):
            wire.receive_voice(dict(packet, raw_bytes=len(pcm) + 2), "opus")
        with self.assertRaises(ValueError):
            wire.receive_voice(packet, "pcm")

    def test_no_duplicate_synthesis_on_encoder_failure(self):
        import speech_wire as wire
        from presenter import fetch_voice
        from unittest.mock import patch

        data = b"\x34\x23" * 10000
        link = Mock()
        with patch.object(wire, "_convert", side_effect=ValueError):
            link.request.return_value = dict(**wire.pack_voice(data, "opus"), dt=0.2)
            raw, _, _, stats = fetch_voice(link, "测试", "opus")
        link.request.assert_called_once_with(op="voice", text="测试", codec="opus")
        self.assertEqual(raw, data)
        self.assertTrue(stats["pcm_fallback"])

    def test_env_only_for_locally_armed_host(self):
        from types import SimpleNamespace
        from rundown import configure_station
        from metering import Budget

        args = SimpleNamespace(supervised=True, model=False, voice_transport="pcm")
        env = dict(
            HER_STAGE_VOICE_TRANSPORT="opus",
            HER_STAGE_MODEL_LIMIT="USD 0.25",
            HER_STAGE_WEEKLY_RESERVE="12",
            HER_STAGE_FIVE_HOUR_RESERVE="8",
            HER_STAGE_VOICE_CHARS="500",
        )
        configure_station(args, env)
        self.assertEqual(args.voice_transport, "pcm")
        args.model = True
        configure_station(args, env)
        self.assertEqual(Budget.from_args(args), Budget("USD", 0.25, 500, 12, 8))
        self.assertEqual(args.voice_transport, "opus")
        with self.assertRaises(ValueError):
            configure_station(args, dict(HER_STAGE_VOICE_TRANSPORT="mp3"))
        with self.assertRaises(ValueError):
            configure_station(args, dict(HER_STAGE_REVIEWS="../last"))
