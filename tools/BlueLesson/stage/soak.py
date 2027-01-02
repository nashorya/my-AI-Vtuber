"""Exercise a 30-minute logic clock, independent of GL, wall time, audio and the network."""

import json
import argparse
from pathlib import Path
from concurrent.futures import Future
from program import Program, schedule
from presenter import report
from rundown import recap
from showboard import example_face
from showcase import UMBRELLA


def exercise():
    def fetch(uid, face):
        fut = Future()
        fut.set_result(example_face())
        return fut

    p = Program(schedule(1800), fetch)

    def post(text, mid, uid="42"):
        p.ingest(
            dict(source="simulation", text=text, mid=str(mid), uid=uid, sender="汽水")
        )

    blocked = 0
    actions = set()

    def due(t):
        key = p.index, t
        if key in actions or p.now - p.start < t:
            return False
        actions.add(key)
        return True

    # Keep the original timeline for one long session, no early wins until the end of a round.
    for frame in range(48 * 60 * 24):
        p.advance(frame / 24)
        if p.stopped:
            break
        if p.pause:
            p.control("resume")
        if p.scene == "talk" and due(1):
            for i in range(3000):
                post("早上好", "burst" + str(i))
            post("验证码是１２３４５６", "blocked")
            blocked += 1
        if p.quiz:
            if due(4):
                p.note("disconnect_fixture")
            if due(9):
                p.note("reconnect_fixture")
                post("早上好", "burst0")
            if p.now >= p.quiz.deadline and p.quiz.ended is None and p.index == 1:
                post("我猜是黑猫！给它系个红蝴蝶结，再配个游戏手柄吧！", "hit")
        if p.trip:
            if due(1):
                post("爪印", frame)
            if due(2):
                post("丝带", frame)
            if p.trip.hint and not p.trip.done:
                p.apply({"choice": p.trip.observe()["choices"][0]})
            if due(19):
                p.fail()
        if p.scene == "portrait":
            if due(2):
                post("评我", frame)
            if due(4):
                p.control("approve")
            if due(6):
                post("撤回", frame)
        if p.scene == "reverse":
            if due(2):
                post("我来画", frame)
            if due(3):
                r = p.reverse
                r.submit(r.ticket, p.now, UMBRELLA[:2], 0)
                p.control("approve 1")
            if due(5):
                p.apply({"guess": "帽子"})
            if due(6):
                post("撤回", frame)
        if p.scene == "outro" and due(1):
            post("杂谈", frame)
    assert p.stopped and p.stats["finished"] == 1 and 1800 <= p.now < 1802
    assert p.stats["rejected"] == blocked and p.stats["duplicates"] >= 7
    assert p.stats["won"] == 1 and p.stats["withdraw"] >= 14
    assert not p.entries.rows and not p.reverse and not p.window
    summary = report(p, [])
    summary.update(
        test="virtual_clock_no_audio_no_model_no_gl",
        frames=frame,
        recap=recap(p, summary),
    )
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = exercise()
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(result["frames"], result["elapsed_s"], result["events"])
