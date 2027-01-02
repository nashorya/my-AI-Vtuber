"""Speech from the other host only. Recognition runs independently of model turns."""

from __future__ import annotations

import base64
import io
import os
import queue
import threading
import time
from collections import deque
from fractions import Fraction
from pathlib import Path

import numpy as np

from pk_media import RATE


def load_asr(folder=None):
    """Use installed weights only. No implicit downloads or alternate cloud API."""
    import sherpa_onnx

    folder = Path(folder or os.getenv("HER_PK_ASR_DIR", "pk-asr"))
    for name in ("tokens.txt", "encoder.int8.onnx", "decoder.onnx", "joiner.int8.onnx"):
        if not (folder / name).is_file():
            raise FileNotFoundError(folder / name)
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        encoder=str(folder / "encoder.int8.onnx"),
        decoder=str(folder / "decoder.onnx"),
        joiner=str(folder / "joiner.int8.onnx"),
        tokens=str(folder / "tokens.txt"),
        num_threads=2,
        enable_endpoint_detection=False,
        provider="cpu",
    )


def m4a(parts):
    import av

    out = io.BytesIO()
    with av.open(out, "w", format="ipod") as mux:
        track = mux.add_stream("aac", rate=RATE)
        track.layout = "mono"
        pcm = np.concatenate(parts)
        for i in range(0, len(pcm), 1024):
            frame = av.AudioFrame.from_ndarray(
                pcm[None, i : i + 1024], format="s16", layout="mono"
            )
            frame.pts, frame.sample_rate, frame.time_base = i, RATE, Fraction(1, RATE)
            mux.mux(track.encode(frame))
        mux.mux(track.encode())
    return out.getvalue()


class Speech:
    """A bounded, single-peer inbox. Never execute a recognizer on an RTP thread."""

    def __init__(self, capture, recognizer):
        self.capture = capture
        self.recognizer = recognizer
        self.packets = queue.Queue(150)
        self.done = threading.Event()
        self.lock = threading.Lock()
        self.words = deque(maxlen=12)
        self.serial = self.overflows = self.errors = 0
        self.partial = ""
        self.active = False
        self.reset()
        self.thread = threading.Thread(target=self.run, name="pk-audio", daemon=True)
        capture.listen(self.push)
        self.thread.start()

    def reset(self):
        self.lead = deque(maxlen=10)
        self.stream = None
        self.active = False
        self.partial = ""
        self.frames = []
        self.voiced = self.quiet = self.count = 0
        self.last_voice = 0

    def push(self, stamp, pcm):
        try:
            self.packets.put_nowait((stamp, pcm))
        except queue.Full:
            self.overflows += 1

    def run(self):
        prev = None
        while not self.done.is_set():
            try:
                stamp, pcm = self.packets.get(timeout=0.08)
            except queue.Empty:
                if self.active and time.monotonic() - self.last_voice > 0.55:
                    self.finish()
                continue
            if prev and stamp - prev > 0.25 and self.active:
                self.finish()
            prev = stamp
            # 20 ms Opus packets; a short lead-in protects quiet first syllables.
            if float(np.mean(np.square(pcm.astype("float32")))) > 180**2:
                if not self.active:
                    self.active = True
                    for block in self.lead:
                        self.feed(block)
                self.voiced += len(pcm)
                self.quiet = 0
                self.last_voice = stamp
            elif not self.active:
                self.lead.append(pcm)
                continue
            else:
                self.quiet += len(pcm)
            self.feed(pcm)
            if self.quiet >= RATE * 0.42 or self.count >= RATE * 12:
                self.finish()

    def feed(self, pcm):
        self.frames.append(pcm)
        self.count += len(pcm)
        self.decode(pcm.astype("float32") / 32768)

    def decode(self, samples, final=False):
        if self.recognizer is None:
            return
        try:
            r = self.recognizer
            if self.stream is None:
                self.stream = r.create_stream()
            self.stream.accept_waveform(RATE, samples)
            if final:
                self.stream.input_finished()
            while r.is_ready(self.stream):
                r.decode_stream(self.stream)
                self.partial = r.get_result(self.stream).strip()[:250]
        except (ValueError, RuntimeError, OSError):
            self.errors += 1
            self.recognizer = None
            self.partial = ""

    def finish(self):
        if self.voiced >= 0.10 * RATE:
            # Flush right context without waiting for another packet from the peer.
            self.decode(np.zeros(int(0.65 * RATE), dtype="float32"), True)
            with self.lock:
                self.serial += 1
                if len(self.words) == self.words.maxlen:
                    self.overflows += 1
                self.words.append(
                    (
                        self.serial,
                        self.last_voice,
                        self.partial,
                        np.concatenate(self.frames),
                    )
                )
        self.reset()

    def pending(self):
        with self.lock:
            return bool(self.words)

    def batch(self):
        with self.lock:
            rows = list(self.words)
        if not rows:
            return None
        # Acknowledge only the exact phrases used by a successful turn. During a slow
        # reply new phrases remain here even after the media ring has rolled over.
        selected = []
        n = 0
        for item in rows:
            if n + len(item[3]) > RATE * 30:
                break
            selected.append(item)
            n += len(item[3])
        return Batch(self, selected)

    def ack(self, last):
        with self.lock:
            while self.words and self.words[0][0] <= last:
                self.words.popleft()

    def close(self):
        self.capture.listen(None)
        self.done.set()
        self.thread.join(2)

    def stats(self):
        return {
            "engine": "local" if self.recognizer is not None else "original_audio",
            "utterances": self.serial,
            "overflow": self.overflows,
            "decoder_errors": self.errors,
        }


class Batch:
    def __init__(self, ear, rows):
        self.ear, self.rows = ear, rows
        self.ended = rows[-1][1]
        self.text = [row[2] for row in rows]
        self.audio = not all(self.text)

    def attach(self, data):
        if self.audio:
            data["audio"] = base64.b64encode(m4a([row[3] for row in self.rows])).decode(
                "ascii"
            )

    def ack(self):
        self.ear.ack(self.rows[-1][0])
