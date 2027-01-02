"""Fixed-length workstation burn-in. Local simulated audience plus three archived lines."""

from concurrent.futures import Future

from program import Program, Slot
from record import FPS
from showboard import example_face
from showcase import Script


def lineup():
    block = [
        Slot("draw", 17),
        Slot("trip", 10),
        Slot("reverse", 7, "umbrella"),
        Slot("portrait", 7),
        Slot("talk", 33),
    ]
    return [Slot("talk", 17), *block * 24, Slot("outro", 7)]


class Endurance(Script):
    def step(self, p):
        age = p.now - p.start
        if p.scene == "talk" and p.index:
            key = ("stress", p.index)
            if age >= 26 and key not in self.once:
                self.once.add(key)
                if p.index == 5:
                    for i in range(500):
                        p.ingest(
                            dict(
                                source="simulation",
                                text="早上好",
                                mid="burst" + str(i),
                                uid="17",
                                sender="小鱼",
                            )
                        )
                    p.ingest(
                        dict(
                            source="simulation",
                            text="验证码是１２３４５６",
                            mid="private",
                            uid="17",
                            sender="小鱼",
                        )
                    )
                if p.index == 10:
                    p.fail(stage="voice")
                if p.index == 15:
                    p.note("transport_fixture_down")
            if p.index == 15 and age >= 31 and "restored" not in self.once:
                self.once.add("restored")
                p.note("transport_fixture_up")
                p.ingest(
                    dict(
                        source="simulation",
                        text="早上好",
                        mid="burst0",
                        uid="17",
                        sender="小鱼",
                    )
                )
        delivery = super().step(p)
        if not delivery:
            return
        obj, sound, metric = delivery
        # Keep all 24 cycles. Early wraps are covered by the short demo.
        if obj["flow"] != "rest":
            obj["flow"] = "stay"
        return obj, sound, metric


def review(summary):
    counts = summary["events"]
    required = dict(
        enter=122,
        finished=1,
        won=24,
        withdraw=24,
        opening_result=1,
        played=49,
        host_failure=1,
        rejected=1,
        duplicates=1,
        transport_fixture_up=1,
        transport_fixture_down=1,
    )
    missing = [name for name, n in required.items() if counts.get(name, 0) < n]
    if not 1800 <= summary["frames"] / FPS < 1805:
        missing.append("length")
    return dict(passed=not missing, missing=missing, simulated=True, platform=False)


def exercise(folder):
    """Replay every tick and audio duration without GL or a real device."""

    def face(*args):
        result = Future()
        result.set_result(example_face())
        return result

    script = Endurance(folder)
    p = Program(lineup(), face)
    for n in range(1806 * FPS):
        p.advance(n / FPS)
        if p.stopped:
            break
        if p.current and n >= p.current:
            p.current = None
            p.note("played")
            p.finish_line()
        delivery = script.step(p)
        if delivery:
            obj, (_, lips), _ = delivery
            if p.current:
                raise ValueError("overlapping lines")
            p.begin_line(obj["flow"])
            p.current = n + len(lips)
    return dict(events=dict(p.stats), frames=n, simulated_logic=True)
