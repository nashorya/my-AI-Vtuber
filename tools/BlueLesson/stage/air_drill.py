"""Replay independent observations. Deliberately no platform or streaming transport."""

import argparse
import math
from dataclasses import dataclass
from pathlib import Path

from record import put, read
from rundown import AirCheck, Status


@dataclass(frozen=True)
class Sample:
    source: str
    stamp: float
    room: str
    attempt: str
    values: tuple
    takeover: bool = False


class Drill:
    """Simulated permission expires. Never converts a local file into on-air evidence."""

    def __init__(self, room, attempt, created, short_test):
        if not room or not attempt or not math.isfinite(created):
            raise ValueError("invalid session")
        self.room = room
        self.attempt = attempt
        self.until = created + 30
        self.clock = created
        self.history = []
        self.latest = {}
        self.seen = {}
        self.phase = None
        self._gate = AirCheck(room, attempt, True)
        self.after = created
        self.last_read = None
        self.closing = False
        self.was_offline = False
        self.change(
            "confirm"
            if short_test.get("mode") == "local_recording"
            and short_test.get("public_broadcast") is False
            and short_test.get("passed") is True
            else "blocked"
        )

    def change(self, phase):
        if phase != self.phase:
            self.history.append(dict(t=self.clock, state=phase))
            self.phase = phase
        return self.phase

    def tick(self, now):
        if not math.isfinite(now) or now < self.clock:
            raise ValueError("nonmonotonic clock")
        self.clock = now
        if self.phase == "confirm" and now >= self.until:
            return self.change("expired")
        if self.phase in ("checking", "verified", "intermission", "closing"):
            if self.last_read is not None and now - self.last_read > 5:
                self.invalidate()
            if now >= self.until and self.phase != "verified":
                return self.change("manual_check")
        return self.phase

    def confirm(self, now, owner, eligible):
        if self.tick(now) != "confirm":
            return self.phase
        if owner != self.attempt or eligible is not True:
            return self.change("blocked")
        self.until = now + 15
        self.after = now
        return self.change("checking")

    def invalidate(self):
        self.latest.clear()
        self._gate.last = None
        self.was_offline = False
        self.last_read = None
        if self.phase == "verified":
            self.until = self.clock + 15
            self.change("intermission")

    def farewell(self, now, played):
        if self.tick(now) == "verified" and played is True:
            self.change("closing")
            self.invalidate()
            self.closing = True
            self.after = now
            self.until = now + 15
        return self.phase

    def feed(self, s, now):
        if self.tick(now) not in ("checking", "verified", "intermission", "closing"):
            return self.phase
        if s.takeover is not False or (s.room, s.attempt) != (self.room, self.attempt):
            self.invalidate()
            return self.change("handoff")
        size = {"room": 1, "obs": 3, "playback": 2}.get(s.source)
        if (
            size is None
            or type(s.values) is not tuple
            or len(s.values) != size
            or type(s.stamp) not in (int, float)
            or s.stamp < self.after
            or not 0 <= now - s.stamp <= 5
            or s.stamp <= self.seen.get(s.source, -math.inf)
        ):
            self.invalidate()
            return self.phase
        self.seen[s.source] = s.stamp
        self.latest[s.source] = s
        if len(self.latest) < 3:
            return self.phase
        first = min(r.stamp for r in self.latest.values())
        if now - first > 2:
            self.invalidate()
            return self.phase
        status = Status(
            self.room,
            self.attempt,
            first,
            self.latest["room"].values[0],
            *self.latest["obs"].values,
            *self.latest["playback"].values,
        )
        self.latest.clear()
        self.last_read = first
        evidence = self._gate.observe(status, now)
        if self.closing:
            down = evidence == "offline" and not status.video and not status.audio
            if self.was_offline and down:
                return self.change("closed")
            self.was_offline = down
        elif evidence == "verified":
            self.change("verified")
        elif self.phase == "verified":
            self.invalidate()
        return self.phase


def exercise(short_test):
    room, attempt = "local-room", "local-test"
    d = Drill(room, attempt, 0, short_test)

    def require(value, expected):
        if value != expected:
            raise RuntimeError("unexpected drill transition")

    require(d.confirm(1, attempt, True), "checking")

    def sample(t, room_state=1, audio=True, active=True):
        for source, values in (
            ("room", (room_state,)),
            ("playback", (active, audio)),
            ("obs", (active, t * 24, t * 840)),
        ):
            d.feed(Sample(source, t, room, attempt, values), t)
        return d.phase

    require(sample(2, 2), "checking")
    require(sample(3), "checking")
    require(sample(4), "verified")
    require(sample(5, audio=False), "intermission")
    require(sample(6), "intermission")
    require(sample(7), "verified")
    require(d.tick(13), "intermission")
    require(sample(14), "intermission")
    require(sample(15), "verified")
    require(d.farewell(16, True), "closing")
    require(sample(17, 0, False, False), "closing")
    require(sample(18, 0, False, False), "closed")
    return dict(
        simulation=True, public_broadcast=False, platform_requests=0, history=d.history
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    if options.output.exists():
        parser.error("use a fresh output path")
    put(options.output, exercise(read(options.check)))
