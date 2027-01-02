"""Offline cross-session exercise with the real C# event process and a loopback fixture."""

import argparse
import base64
import json
import os
import secrets
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from her.live_program.public_visits import Visits
from websockets.sync.server import serve

import review_show
import studio
from record import put, read
from rundown import AirCheck, Status
from simulate import LocalWorker
from speech_wire import pack_voice

ROOM = "48102"
UID = "414141"


def public_fixture(folder):
    # Only a temporary test database is used. No archived viewer or platform room is contacted.
    now = time.time()
    visits = Visits(folder, ROOM, create=True)
    check = AirCheck(ROOM, "fixture", authorized=True)
    for n in (1, 2):
        check.observe(
            Status(ROOM, "fixture", now - 2 + n, 1, True, n, 100 * n, True, True), now
        )
    assert visits.archive(check, now, {UID})
    return visits


class Reviewer:
    def request(self, **data):
        raw = base64.b64decode(data["video"], validate=True)
        assert raw[4:8] == b"ftyp"
        return dict(
            text=json.dumps(
                dict(
                    verdict="revise",
                    focus="gaze",
                    intensity=48,
                    natural=True,
                    seen="调皮",
                    evidence="模拟复盘结果",
                    next_show="模拟建议，不得原样进入下一场",
                )
            )
        )

    def close(self):
        pass


class Faults(LocalWorker):
    def __init__(self, folder):
        super().__init__()
        self.folder = folder
        self.row = read(folder / "events.json")["events"][0]
        self.ready = threading.Event()
        self.probes = self.turns = self.voices = 0
        self.noted = self.recognized = False

    def request(self, **task):
        if task["op"] == "health":
            assert set(task) == {"op"}
            self.probes += 1
            if self.probes == 1:
                raise ConnectionError()
            self.ready.set()
            return {"ready": True, "model": "gemini-helium-low"}
        if task["op"] == "voice":
            self.voices += 1
            if self.voices == 1:
                raise TimeoutError()
            if self.voices == 2:
                assert task["text"] == self.row["decision"]["text"]
                voice = (self.folder / "voice-1.pcm").read_bytes()
                return dict(**pack_voice(voice, task["codec"]), dt=0.05, first_pcm=0.02)
            sample = super().request(**task)
            return dict(
                **pack_voice(base64.b64decode(sample["pcm"]), task["codec"]),
                dt=0.02,
                first_pcm=0.01,
            )
        assert UID not in task["event"] and "模拟建议" not in task["event"]
        state = json.loads(task["event"])
        if "题库" in state:
            self.noted = bool(state["表演复盘建议"])
            return super().request(**task)
        self.turns += 1
        if self.turns <= 2:
            raise ConnectionError()
        if self.turns == 3:
            result = super().request(**task)
            result["text"] = json.dumps(
                dict(json.loads(result["text"]), text="此句已作废")
            )
            return result
        if self.turns == 4:
            self.recognized = bool(
                state.get("回访提示")
                and state.get("新消息")
                and state.get("表演复盘建议")
            )
            return dict(text=json.dumps(dict(self.row["decision"], flow="stay")))
        return super().request(**task)


def exercise(out, demo, previous, attention, exe):
    out.mkdir(mode=0o700, exist_ok=False)
    notes = out / "previous"
    notes.mkdir()
    prior = read(previous / "clips.json")
    if prior["fixture"] is not True:
        raise ValueError("use the offline review example only")
    first = prior["clips"][0]
    put(notes / "clips.json", dict(private=True, fixture=True, clips=[first]))
    (notes / "review-01.mp4").write_bytes((previous / "review-01.mp4").read_bytes())
    review_show.judge(notes, 1, first["sha256"], Reviewer)
    worker = Faults(demo)
    token = secrets.token_hex(32)
    finished = threading.Event()

    def handler(ws):
        assert ws.request.headers["x-openblive-token"] == token
        req = json.loads(ws.recv())
        ws.send(
            json.dumps(
                dict(
                    id=req["id"],
                    ok=True,
                    result=dict(session=dict(room_id=ROOM), danmu_running=True),
                )
            )
        )
        # The admission probe disconnects without subscribing to any comments.
        for _ in range(650):
            if ws.close_code is not None:
                return
            if worker.ready.wait(0.1):
                break
        else:
            return
        time.sleep(0.15)

        def post(text, n):
            ws.send(
                json.dumps(
                    dict(
                        event="danmu.message",
                        data=dict(
                            room_id=ROOM,
                            type="danmu",
                            sender="汽水",
                            sender_uid=UID,
                            content=text,
                            danmu_msg_id=str(n),
                        ),
                    )
                )
            )

        post(worker.row["event"]["text"], 1)
        finished.wait(65)

    with TemporaryDirectory() as tmp, serve(handler, "127.0.0.1", 12450) as server:
        memory = public_fixture(tmp)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        args = argparse.Namespace(
            attention=attention,
            library="params.json",
            ready="Ready",
            out=out / "take",
            demo=None,
            autoplan=True,
            fast=False,
            obs=None,
            monitor=False,
            preview=False,
            fixture=True,
            seconds=120,
            calls=6,
            events=exe,
            cards=None,
            visits=Path(tmp),
            follow_up=notes,
            review_clips=1,
            voice_transport="opus",
        )
        try:
            with (
                patch.dict(
                    os.environ,
                    {
                        "HER_ROOM": ROOM,
                        "HER_OPENBLIVE_TOKEN": token,
                        "BLUE_SSH": "unused",
                    },
                ),
                patch.object(studio, "StageLink", lambda: worker),
                patch.object(studio, "operator", lambda *a: None),
            ):
                studio.run(args)
        finally:
            finished.set()
            server.shutdown()
            thread.join(4)
        assert memory.returning("openblive/" + UID)
    data = read(out / "take" / "report.json")
    stats = data["events"]
    assert (
        data["fixture"] and not data["memory_written"] and not data["public_broadcast"]
    )
    assert (
        stats["host_failure"] == 3
        and stats["recovery_connected"] == 1
        and stats["probe_started"] == 2
    )
    assert worker.noted and worker.recognized and stats["returning_selected"] == 1
    assert stats["finished"] and data["turns"][4]["outcome"] == "played"
    assert all(
        UID not in json.dumps(v)
        and "此句已作废" not in json.dumps(v, ensure_ascii=False)
        for v in data["turns"]
    )
    assert len(read(out / "take" / "review" / "clips.json")["clips"]) == 1
    print("PASSED", stats, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attention", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--demo", type=Path, required=True)
    parser.add_argument("--exe", type=Path, required=True)
    a = parser.parse_args()
    exercise(a.out, a.demo, a.previous, a.attention, a.exe)
