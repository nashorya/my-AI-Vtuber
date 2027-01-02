"""Bridge a single, vetted speech turn to the audio clock and its sample receipts."""

import struct
import threading
import time

import numpy as np


class StreamLine:
    """One bounded turn. No audio can leave until the presenter releases it."""

    def __init__(self):
        self.lock = threading.RLock()
        self.data = bytearray()
        self.clock = None
        self.closed = self.complete = self.failed = False
        self.sent = 0
        self.first = None
        self.info = {}
        self.began = time.monotonic()
        self.frac = 0.0
        self.cursor = 0

    def accept(self, data):
        with self.lock:
            if self.closed:
                return
            if self.complete or len(data) % 2 or len(data) + len(self.data) > 1440000:
                raise ValueError("invalid voice chunk")
            if self.first is None:
                peaks = np.flatnonzero(
                    np.abs(np.frombuffer(data, "<i2").astype("i4")) > 131
                )
                if peaks.size:
                    self.first = len(self.data) // 2 + int(peaks[0])
                    self.info["first_audible_packet_s"] = round(
                        time.monotonic() - self.began, 4
                    )
            if not self.data:
                self.info["first_packet_s"] = round(time.monotonic() - self.began, 4)
            self.data.extend(data)
            if self.clock:
                self._send()

    def primed(self):
        with self.lock:
            return not self.failed and self.first is not None and len(self.data) > 6000

    def finish(self, result):
        with self.lock:
            if self.closed:
                return
            if not self.primed() or result["samples"] * 2 != len(self.data):
                raise ValueError("incomplete or silent stream")
            self.info.update(
                voice_s=result["dt"],
                first_pcm_s=result.get("first_pcm"),
                pcm_bytes=len(self.data),
                transport=dict(
                    codec="pcm-v2", roundtrip_s=round(time.monotonic() - self.began, 4)
                ),
            )
            self.complete = True
            if self.clock:
                self._send()

    def bind(self, clock):
        with self.lock:
            if (
                self.closed
                or self.clock is not None
                or not self.primed()
                or not clock.pcm_v2
            ):
                self.failed = True
                return
            self.clock = clock
            self.id = clock.open_voice()
            self.last = time.monotonic()
            self._send()

    def _send(self):
        while self.sent < len(self.data):
            packet = self.data[self.sent : self.sent + 65536]
            self.clock.stream_write(
                struct.pack("<BIII", 9, self.id, self.sent // 2, len(packet)) + packet
            )
            self.sent += len(packet)
        if self.complete:
            self.clock.stream_write(struct.pack("<BII", 10, self.id, self.sent // 2))

    def close(self, played=False):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            if self.clock and not played and self.clock.obs.cut_at is None:
                self.clock.stream_write(struct.pack("<BI", 11, self.id))

    def observe(self, turn, now):
        with self.lock:
            turn.update(self.info)
            if self.failed or self.clock is None or not self.clock.pcm_v2:
                return "error"
            state, consumed = self.clock.receipt
            if consumed > self.sent // 2 or consumed < self.cursor:
                return "error"
            if consumed > self.cursor:
                self.last = time.monotonic()
                self.cursor = consumed
                if consumed > self.first:
                    turn.setdefault("first_sound", now)
            if state == "played":
                if not self.complete or consumed * 2 != self.sent:
                    return "error"
                turn["played_samples"] = consumed
                return "played"
            if (
                state in ("cancelled", "timeout", "error")
                or time.monotonic() - self.last > 6
            ):
                return "error"
            return "active"

    def pose(self, text):
        # The receiver can pause for buffering. Only consumed samples advance lips.
        with self.lock:
            if (
                not self.clock
                or self.cursor <= self.first
                or self.clock.receipt[0] == "buffering"
            ):
                return 0.0, None
            data = self.data[max(0, 2 * self.cursor - 2000) : 2 * self.cursor]
            x = np.frombuffer(data, "<i2").astype("f") / 32768
            rms = float(np.mean(x * x) ** 0.5)
            # There are no phoneme timestamps. Estimate phrase lengths until EOS.
            total = len(self.data) // 2
            if not self.complete:
                total = max(total + 3000, int(24000 * len(text) / 5))
            self.frac = max(self.frac, min(1.0, self.cursor / total))
            return min(1.0, max(0.0, (rms - 0.003) / 0.105)) ** 0.6, self.frac
