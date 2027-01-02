"""No platform account, livestream or model calls. Run with python -m unittest test_pk."""

import importlib.util
import io
import json
import socket
import threading
import time
import unittest
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import numpy as np
from PIL import Image

from pk_bridge import Bilibilive, RtpReceiver, Sidecar, invitation
from pk_media import RATE, Capture
from pk_stage import Desk, LocalTransport, Peer, State, configure

HAS_RTC = importlib.util.find_spec("aiortc") is not None


def wait_for(fn, seconds=5):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        if fn():
            return
        time.sleep(0.03)
    raise AssertionError("timed out waiting for a session or media transition")


def offer(**fields):
    data = {
        "biz_session_id": "s1",
        "uid": 123,
        "peer_uid": 400,
        "user_info": {"uname": "汽水"},
        "source": 4,
        "invitation_timeout": 30,
    }
    data.update(fields)
    return {"cmd": "UNIVERSAL_INTERACT_INVITATION", "data": data}


class Rpc:
    uid = "123"

    def __init__(self):
        self.calls = []
        self.events = []
        self.status = {}
        self.now = 0

    def __call__(self, method, **args):
        self.calls.append((method, args))
        if method == "config.get":
            return {"auto_pk_media": True}
        if method == "danmaku.read":
            events, self.events = self.events, []
            return {"events": events, "connected": True}
        if method == "pk.session":
            return self.status
        if method == "pk.link.panel":
            return {
                "users": [
                    {"user": {"uid": uid, "uname": "主播"}} for uid in [123, 300, 400]
                ]
            }
        if method == "pk.link.connect":
            return {"uid": args["uid"], "session_id": "s1"}
        if method == "pk.link.disconnect":
            return {"status": "quit_requested", "ok": True}
        if method == "rtc.subscribe":
            return {"subscribed": args["uid"]}
        if method not in Sidecar.METHODS:
            raise AssertionError(method)
        return {}

    def joined(self, sid="s1", peer=400):
        self.status = {
            "interaction": {
                "uid": self.uid,
                "session_id": sid,
                "joined": True,
                "business": "universal_multi_conn",
                "peer": {"uid": peer, "audio": True, "video": True},
            }
        }


class TestControl(unittest.TestCase):
    def setUp(self):
        self.rpc = Rpc()
        self.media = []

        def receiver(call, uid, a, v):
            self.media.append((uid, a, v))
            return SimpleNamespace(capture=Capture(), close=lambda: None, error=None)

        self.b = Bilibilive(
            self.rpc, receiver, lambda: self.rpc.now, receive_video=True
        )

    def test_call_round_and_disconnect(self):
        s = self.b.poll()
        self.assertEqual(s.choices(0), ["stay", "invite:1", "invite:2"])
        self.assertNotIn("400", str(s.view(0, False)))
        self.b.act(s, "invite:2")
        self.assertEqual(self.rpc.calls[-1], ("pk.link.connect", {"uid": "400"}))
        self.assertEqual(self.b.poll().phase, "outgoing")
        self.assertIsNone(self.b.capture)
        self.rpc.joined()
        s = self.b.poll()
        self.assertEqual(self.media, [("400", True, True)])
        self.assertEqual(s.phase, "linked")
        self.assertNotIn("start_pk", s.choices(0, False))
        self.b.act(s, "start_pk")
        self.assertEqual(self.b.poll().phase, "ending")
        self.rpc.status["round"] = {"event": "PK_BATTLE_START", "pk_id": "77"}
        s = self.b.poll()
        self.assertEqual(s.phase, "battle")
        self.b.act(s, "end_pk")
        self.assertEqual(self.b.poll().phase, "ending")
        self.rpc.status["round"] = {"event": "PK_BATTLE_END", "pk_id": "77"}
        s = self.b.poll()
        self.assertEqual(s.phase, "linked")
        self.b.act(s, "hangup")
        self.assertEqual(
            self.rpc.calls[-1],
            ("pk.link.disconnect", {"session_id": "s1", "end_round": False}),
        )
        self.assertEqual(self.b.poll().phase, "leaving")
        self.rpc.status = {}
        self.assertEqual(self.b.poll().phase, "closed")
        self.rpc.now += 6
        self.assertEqual(self.b.poll().phase, "idle")
        self.b.close()
        self.assertEqual(sum(k == "pk.link.disconnect" for k, _ in self.rpc.calls), 1)

    def test_camera_change_preserves_incoming_voice_and_subscription(self):
        self.b.receive_video = False
        self.b.act(self.b.poll(), "invite:2")
        self.rpc.joined()
        self.b.poll()
        original = self.b.capture
        self.assertIsNotNone(original)
        for flag in (False, True, False):
            self.rpc.status["interaction"]["peer"]["video"] = flag
            self.b.poll()
            self.assertIs(self.b.capture, original)
        self.assertEqual(self.media, [("400", True, False)])

    def test_cancel_does_not_disconnect(self):
        self.b.act(self.b.poll(), "invite:1")
        self.b.act(self.b.poll(), "cancel")
        self.assertEqual(self.rpc.calls[-1], ("pk.link.cancel", {"uid": "300"}))

    def test_accept_and_hangup_in_battle(self):
        self.rpc.events = [offer()]
        s = self.b.poll()
        self.assertEqual(s.phase, "incoming")
        self.b.act(s, "accept")
        self.assertEqual(
            self.rpc.calls[-1],
            ("pk.accept", {"peer_uid": "400", "source": 4, "session_id": "s1"}),
        )
        self.assertEqual(self.b.poll().phase, "joining")
        self.rpc.joined()
        self.rpc.status["round"] = {"pk_basic": {"status": 2}}
        self.b.act(self.b.poll(), "hangup")
        self.assertEqual(
            self.rpc.calls[-1],
            ("pk.link.disconnect", {"session_id": "s1", "end_round": True}),
        )

    def test_reject_duplicate_and_expired(self):
        self.rpc.events = [offer()]
        self.b.act(self.b.poll(), "reject")
        self.assertEqual(self.rpc.calls[-1][0], "pk.reject")
        self.rpc.events = [offer()]
        self.assertEqual(self.b.poll().phase, "idle")
        self.rpc.events = [offer(biz_session_id="s2")]
        s = self.b.poll()
        self.rpc.now = 30
        with self.assertRaises(ValueError):
            self.b.act(s, "accept")
        self.assertEqual(self.b.poll().phase, "idle")

    def test_reject_wrong_identity_or_type(self):
        for kwargs in (
            {"uid": 999},
            {"peer_uid": 123},
            {"source": 88},
            {"invitation_timeout": 0},
            {"biz_session_id": ""},
        ):
            self.assertIsNone(invitation(offer(**kwargs)["data"], "123", 0))

    def test_foreign_session_not_touched(self):
        self.b.act(self.b.poll(), "invite:2")
        self.rpc.joined("foreign")
        with self.assertRaises(RuntimeError):
            self.b.poll()
        self.b.close()
        self.assertFalse(self.media)
        self.assertEqual(self.rpc.calls[-1][0], "pk.session")

    def test_wrong_peer_no_subscription(self):
        self.b.act(self.b.poll(), "invite:1")
        self.rpc.joined()
        with self.assertRaises(RuntimeError):
            self.b.poll()
        self.assertFalse(self.media)

    def test_sim_is_private(self):
        args = SimpleNamespace(
            pk_sim="file",
            pk_incoming=False,
            demo=False,
            events=False,
            model=True,
            autoplan=False,
            supervised=False,
        )
        with self.assertRaises(ValueError):
            configure(args, True, {})
        args.pk_sim = None
        self.assertIsNone(configure(args, False, {"HER_PK_ARMED": "one-show"}))
        self.assertIsNone(configure(args, True, {}))

    def test_no_media_until_join_stale_or_duplicate_choice(self):
        t = LocalTransport(None, True)
        d = Desk(t)
        try:
            wait_for(d.snapshot)
            state = d.snapshot()
            d.hold.set()
            self.assertFalse(d.commit(state, "accept"))
            d.hold.clear()
            self.assertFalse(
                d.commit(State("incoming", (Peer("9", "any"),), "old"), "accept")
            )
            self.assertFalse(d.commit(state, "invite:100"))
            self.assertTrue(d.commit(state, "reject"))
            self.assertFalse(d.commit(state, "reject"))
            wait_for(lambda: d.state.phase == "closed")
            self.assertIsNone(t.capture)
        finally:
            d.close()

    def test_withdrawn_before_decision(self):
        self.rpc.events = [offer()]
        old = self.b.poll()
        self.rpc.events = [
            {
                "cmd": "UNIVERSAL_INTERACT_OPERATION",
                "data": {"action": 3, "biz_session_id": "s1"},
            }
        ]
        self.assertEqual(self.b.poll().phase, "idle")
        with self.assertRaises(ValueError):
            self.b.act(old, "accept")
        self.assertFalse(any(k == "pk.accept" for k, _ in self.rpc.calls))

    def test_wait_for_goodbye_playout_or_its_cancellation(self):
        t = LocalTransport(None)
        t.state = State("linked", (Peer("1", "汽水"),), "s")
        d = Desk(t)
        try:
            wait_for(d.snapshot)
            state = d.snapshot()
            turn = {"outcome": "started"}
            self.assertTrue(d.on_speech(state, "hangup", turn))
            self.assertTrue(d.draining(1))
            turn["outcome"] = "interrupted"
            self.assertFalse(d.draining(2))
            self.assertEqual(t.state.phase, "linked")
            turn = {"outcome": "started"}
            self.assertTrue(d.on_speech(state, "hangup", turn))
            turn["outcome"] = "played"
            self.assertTrue(d.draining(3))
            self.assertTrue(d.draining(3.18))
            self.assertEqual(t.state.phase, "linked")
            self.assertTrue(d.draining(3.4))
            wait_for(lambda: t.state.phase == "closed")
        finally:
            d.close()

    def test_local_http_identity_and_allowlist(self):
        logs = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                logs.append(
                    (
                        self.path,
                        self.headers["Authorization"],
                        json.loads(
                            self.rfile.read(int(self.headers["Content-Length"]))
                        ),
                    )
                )
                self.send_response(200)
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {"_context": {"generation": len(logs), "uid": 123}}
                    ).encode()
                )

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                c = Sidecar(server.server_port, "fixture", "123")
                with self.assertRaises(ValueError):
                    c("live.start")
                c("pk.session")
                with self.assertRaises(RuntimeError):
                    c("danmaku.read", limit=100)
                with self.assertRaises(RuntimeError):
                    c("pk.end")
                self.assertEqual(len(logs), 2)
                self.assertEqual(
                    logs[1],
                    (
                        "/api/call",
                        "Bearer fixture",
                        {"method": "danmaku.read", "arguments": {"limit": 100}},
                    ),
                )
            finally:
                server.shutdown()
                t.join(2)


@unittest.skipUnless(HAS_RTC, "requires pk-requirements.txt")
class TestMedia(unittest.TestCase):
    def test_bidirectional_web_rtc(self):
        from pk_media import LocalPair

        class Source:
            def __init__(self, colour, hz):
                self.image = Image.new("RGB", (160, 90), colour)
                self.hz = hz

            def picture(self, t):
                return self.image

            def audio(self, pos, n):
                return (
                    np.sin(2 * np.pi * self.hz * (np.arange(n) + pos) / RATE) * 4000
                ).astype("<i2")

        p = LocalPair(Source("red", 440), Source("blue", 880))
        try:
            wait_for(
                lambda: all(
                    x.stats()["samples"] > RATE * 1.3 and x.stats()["frames"] >= 5
                    for x in (p.near, p.far)
                )
            )
            for capture, colour, hz in [(p.near, 0, 440), (p.far, 2, 880)]:
                im, sound = capture.monitor(2400)
                self.assertGreater(im.getpixel((100, 100))[colour], 200)
                self.assertAlmostEqual(
                    np.argmax(abs(np.fft.rfft(sound))) * 10, hz, delta=12
                )
                self.assertGreater(capture.stats()["rms"], 1000)
                import av

                with av.open(io.BytesIO(capture.clip())) as clip:
                    self.assertEqual(len(clip.streams.audio), 1)
                    self.assertTrue(any(clip.decode(video=0)))
        finally:
            p.close()
        self.assertFalse(p.thread.is_alive())

    def test_audio_only_web_rtc_keeps_receiving_across_modes(self):
        class Microphone:
            def audio(self, pos, n):
                return (
                    np.sin(2 * np.pi * 440 * (np.arange(n) + pos) / RATE) * 3000
                ).astype("<i2")

        t = LocalTransport(Microphone(), True, voice_only=True)
        d = Desk(t)
        try:
            wait_for(d.snapshot)
            self.assertTrue(d.commit(d.snapshot(), "accept"))
            wait_for(d.media_ready)
            track = t.capture
            ear = d.ear
            self.assertEqual(track.fresh(), (False, True))
            for action, expected in [("start_pk", "battle"), ("end_pk", "linked")]:
                before = track.stats()["samples"]
                self.assertTrue(d.commit(d.snapshot(), action))
                wait_for(
                    lambda state=expected: d.snapshot() and d.snapshot().phase == state
                )
                wait_for(lambda count=before: track.stats()["samples"] > count + 3000)
                self.assertIs(t.capture, track)
                self.assertIs(d.ear, ear)
                self.assertEqual(track.stats()["frames"], 0)
            self.assertTrue(d.commit(d.snapshot(), "hangup"))
            wait_for(lambda: d.state.phase == "closed")
        finally:
            d.close()

    def test_no_speech_no_wake_and_no_video_upload(self):
        import base64
        import tempfile
        from pathlib import Path

        import av

        from pk_media import Fixture
        from pk_stage import attach

        t = LocalTransport(None)
        t.state = State("linked", (Peer("9", "主播"),), "s")
        t.capture = Capture()
        d = Desk(t)

        def chunk(v):
            t.capture.audio(np.full(480, v, dtype="<i2").tobytes())

        try:
            wait_for(d.snapshot)
            program = SimpleNamespace(current=None, next_host=19, now=1)
            for _ in range(30):
                chunk(0)
            d.wake(program)
            self.assertEqual(program.next_host, 19)
            for _ in range(35):
                chunk(2000)
            for _ in range(30):
                chunk(0)
            wait_for(d.ear.pending)
            d.wake(program)
            self.assertEqual(program.next_host, 1)
            item, _view, first = d.select()
            self.assertEqual(item.phase, "linked")
            request = {"system": ""}
            attach(request, first)
            self.assertNotIn("video", request)
            data = base64.b64decode(request["audio"])
            self.assertEqual(data[4:12], b"ftypM4A ")
            with av.open(io.BytesIO(data)) as f:
                self.assertFalse(f.streams.video)
                self.assertTrue(any(f.decode(audio=0)))
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "fixture.m4a"
                path.write_bytes(data)
                self.assertFalse(Fixture(path).frames)
            for _ in range(25):
                chunk(1400)
            for _ in range(30):
                chunk(0)
            wait_for(lambda: d.ear.serial == 2)
            first.ack()
            _, _, second = d.select()
            self.assertEqual(len(second.rows), 1)
            self.assertEqual(second.rows[0][0], 2)
            second.ack()
            self.assertIsNone(d.select()[2])
        finally:
            d.close()

    def test_transcript_only_and_no_old_words_after_switch(self):
        from pk_stage import attach

        class ASR:
            def create_stream(self):
                return self

            def accept_waveform(self, rate, block):
                self.ready = True

            def input_finished(self):
                pass

            def is_ready(self, stream):
                return self.ready

            def decode_stream(self, stream):
                self.ready = False

            def get_result(self, stream):
                return "再见"

        t = LocalTransport(None)
        t.recognizer = ASR()
        t.state = State("linked", (Peer("9", "主播"),), "s")
        t.capture = Capture()
        d = Desk(t)
        try:
            wait_for(d.snapshot)
            for v in [1500] * 20 + [0] * 30:
                t.capture.audio(np.full(480, v, dtype="<i2").tobytes())
            wait_for(d.ear.pending)
            _, view, part = d.select()
            self.assertEqual(view["对方刚说（实时转写）"], ["再见"])
            request = {"system": ""}
            attach(request, part)
            self.assertEqual(list(request), ["system"])
            t.capture = Capture()
            t.state = State("linked", (Peer("8", "下位主播"),), "s2")
            wait_for(lambda: d.snapshot() and d.snapshot().sid == "s2")
            self.assertIsNone(d.select()[2])
        finally:
            d.close()

    def test_rtp_loopback_h264_and_opus(self):
        import av
        from aiortc.codecs.h264 import H264Encoder
        from aiortc.codecs.opus import OpusEncoder
        from aiortc.rtp import RtpPacket

        rpc = Rpc()
        receiver = RtpReceiver(rpc, "400", True, True)
        method, args = rpc.calls[-1]
        self.assertEqual(method, "rtc.subscribe")
        self.assertFalse(args["preview"])
        seq = {96: 0, 111: 0}
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:

                def send(port, payload_type, encoded):
                    parts, ts = encoded
                    for i, payload in enumerate(parts):
                        seq[payload_type] += 1
                        p = RtpPacket(
                            payload_type=payload_type,
                            sequence_number=seq[payload_type],
                            timestamp=ts,
                            ssrc=payload_type,
                            payload=payload,
                        )
                        p.marker = int(i == len(parts) - 1)
                        s.sendto(p.serialize(), ("127.0.0.1", args[port]))

                cam, mic = H264Encoder(), OpusEncoder()
                for i in range(22):
                    if i % 6 == 0:
                        frame = av.VideoFrame.from_image(
                            Image.new("RGB", (320, 180), "yellow")
                        )
                        frame.pts = i
                        frame.time_base = Fraction(1, 50)
                        send("video_port", 96, cam.encode(frame, force_keyframe=True))
                    audio = (np.sin(np.arange(960) * np.pi / 60) * 6000).astype("<i2")
                    f = av.AudioFrame.from_ndarray(
                        audio[None, :], format="s16", layout="mono"
                    )
                    f.sample_rate = 48000
                    f.time_base = Fraction(1, 48000)
                    f.pts = i * 960
                    send("audio_port", 111, mic.encode(f))
                    time.sleep(0.02)
            self.assertIsNone(receiver.error)
            stats = receiver.capture.stats()
            self.assertGreater(stats["frames"], 1)
            self.assertGreater(stats["samples"], 5000)
            self.assertGreater(stats["rms"], 500)
        finally:
            receiver.close()

    def test_blanks_and_silence(self):
        import av

        for audio in (True, False):
            now = [0]
            c = Capture(lambda clock=now: clock[0])
            for i in range(14):
                if audio:
                    c.audio(np.full(2400, 1000, dtype="<i2").tobytes())
                else:
                    c.picture(Image.new("RGB", (320, 180), "red"))
                now[0] += 0.11
            self.assertEqual(c.fresh(), (not audio, audio))
            with av.open(io.BytesIO(c.clip())) as movie:
                self.assertEqual(len(movie.streams.audio), int(audio))
                frame = next(movie.decode(video=0)).to_image()
                self.assertEqual(frame.getpixel((100, 100))[0] < 6, audio)
            now[0] += 1
            self.assertIsNone(c.clip())
            self.assertIsNone(c.monitor(100)[0])


if __name__ == "__main__":
    unittest.main()
