"""Local integration with a built C# receiver and a fake OpenBLive session."""

import json
import os
import subprocess
import threading
import unittest
from concurrent.futures import Future

from websockets.sync.server import serve

from program import Program, Slot
from showboard import example_face


@unittest.skipUnless(
    os.getenv("BLUE_RELAY_EXE"), "Set BLUE_RELAY_EXE to a local Rehearsal build"
)
class Feed(unittest.TestCase):
    def test_room_provenance_burst_and_avatar(self):
        token = "fixture-012"

        def handler(socket):
            self.assertEqual(socket.request.headers["x-openblive-token"], token)
            request = json.loads(socket.recv())
            self.assertEqual(request["action"], "session.get")

            def comment(text, idx, kind="danmu.message", room=123):
                socket.send(
                    json.dumps(
                        dict(
                            event=kind,
                            data=dict(
                                room_id=room,
                                type="danmu",
                                sender="汽水",
                                sender_uid=257,
                                content=text,
                                sender_face="https://i0.hdslb.com/bfs/face/aaa.jpg",
                                danmu_msg_id=str(idx),
                                secret="never relay",
                            ),
                        )
                    )
                )

            comment("旧", 0)
            socket.send(
                json.dumps(
                    dict(
                        id=request["id"],
                        ok=True,
                        result=dict(session=dict(room_id=123), danmu_running=True),
                    )
                )
            )
            comment("其他房", 0, room=444)
            comment("旧", 0, kind="danmu.recent")
            for i in range(200):
                comment(
                    "我猜是黑猫！给它系个红蝴蝶结，再配个游戏手柄吧！"
                    if i == 24
                    else "路过",
                    i + 1,
                )
            comment("评我", 201)
            comment("撤回", 202)
            socket.close()

        with serve(handler, "127.0.0.1", 12450) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                r = subprocess.run(
                    [os.environ["BLUE_RELAY_EXE"], "events"],
                    env=dict(os.environ, HER_OPENBLIVE_TOKEN=token, HER_ROOM="123"),
                    capture_output=True,
                    timeout=15,
                )
            finally:
                server.shutdown()
                thread.join(5)
        self.assertNotIn(b"never relay", r.stdout)
        self.assertNotIn(token.encode(), r.stdout)
        events = [
            dict(json.loads(line), source="openblive") for line in r.stdout.splitlines()
        ]
        self.assertEqual(len(events), 202, r.stderr[-300:])
        self.assertTrue(all(not e["face"] for e in events[:-2]))
        self.assertIn("/aaa.jpg", events[-2]["face"])

        def load(uid, face):
            self.assertEqual(uid, "openblive/257")
            f = Future()
            f.set_result(example_face())
            return f

        p = Program([Slot("draw", 30), Slot("portrait", 30)], load)
        for e in events[:-1]:
            p.ingest(e)
        self.assertEqual(p.book.top(), [("汽水", 1)])
        p.switch()
        p.advance(1)
        self.assertIsNotNone(p.entries.image)
        p.ingest(events[-1])
        self.assertIsNone(p.entries.image)

    def test_admission_probe_rejects_wrong_or_idle_room(self):
        from unittest.mock import patch

        from participants import check_events, relay_environment

        token = "test-local-openblive"
        expected = iter([(345, True), (123, False), (123, True)])
        requests = []

        def session(ws):
            req = json.loads(ws.recv())
            requests.append(req["action"])
            room, active = next(expected)
            ws.send(
                json.dumps(
                    dict(
                        id=req["id"],
                        ok=True,
                        result=dict(
                            session=dict(room_id=room, private="never forward"),
                            danmu_running=active,
                        ),
                    )
                )
            )

        with (
            serve(session, "127.0.0.1", 12450) as server,
            patch.dict(
                os.environ,
                HER_OPENBLIVE_TOKEN=token,
                HER_ROOM="123",
                HER_OBS_PASSWORD="test-only",
                BLUE_SSH="fixture",
            ),
        ):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                self.assertNotIn("HER_OBS_PASSWORD", relay_environment())
                self.assertNotIn("BLUE_SSH", relay_environment())
                for _ in range(2):
                    with self.assertRaises(RuntimeError):
                        check_events(os.environ["BLUE_RELAY_EXE"])
                check_events(os.environ["BLUE_RELAY_EXE"])
            finally:
                server.shutdown()
                thread.join(5)
        self.assertEqual(requests, ["session.get"] * 3)
