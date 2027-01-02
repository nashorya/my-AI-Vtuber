"""Workstation adapter. SSH or local stdio, no Google credentials in the studio."""

import base64
import json
import os
import queue
import subprocess
import threading
import time

from speech_wire import pack_voice


class ColabVoice:
    def __init__(self, command, seconds, log, cancelled):
        if (
            not isinstance(command, list)
            or not command
            or not all(isinstance(s, str) and s for s in command)
        ):
            raise ValueError("invalid BLUE_COLAB_COMMAND")
        self.args = [*command, "serve", "--seconds", str(seconds)]
        self.cancelled = cancelled
        self.log = log
        self.proc = None
        self.events = queue.Queue()
        self.serial = threading.Lock()
        self.released = False
        self.ready = False
        self.lost = threading.Event()
        self.requested = False

    def available(self):
        return self.ready and not self.lost.is_set() and self.proc.poll() is None

    def _read(self):
        try:
            for line in self.proc.stdout:
                msg = json.loads(line)
                if msg["event"] == "requesting":
                    self.requested = True
                if msg["event"] == "no_allocation":
                    self.requested = False
                if msg["event"] == "released":
                    self.released = True
                if msg["event"] in ("failed", "deferred", "releasing", "released"):
                    self.lost.set()
                if msg["event"] not in ("audio", "done"):
                    with self.log.open("a", encoding="utf8") as f:
                        f.write(json.dumps(dict(at=time.time(), **msg)) + "\n")
                # Health and cleanup telemetry belongs in the log only.
                if msg["event"] in (
                    "failed",
                    "deferred",
                    "released",
                    "ready",
                    "audio",
                    "done",
                ):
                    self.events.put(msg)
        finally:
            self.lost.set()
            self.events.put(None)

    def _next(self, end):
        while time.monotonic() < end:
            if self.cancelled():
                raise InterruptedError("colab cancelled")
            try:
                event = self.events.get(timeout=0.2)
            except queue.Empty:
                continue
            if not event:
                raise ConnectionError("colab controller disconnected")
            if event["event"] in ("deferred", "failed"):
                raise RuntimeError("colab " + event["reason"])
            return event
        raise TimeoutError("colab timeout")

    def start(self):
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.upper().startswith(
                (
                    "HER_",
                    "FISH_",
                    "MOSS_",
                    "BILIBILIVE_",
                    "BLUE_SSH",
                    "GOOGLE_APPLICATION_CREDENTIALS",
                )
            )
        }
        self.proc = subprocess.Popen(
            self.args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env
        )
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        end = time.monotonic() + 850
        while True:
            event = self._next(end)
            if event["event"] == "ready":
                self.ready = True
                return
            if event["event"] == "released":
                raise RuntimeError("colab released before ready")

    def close(self):
        self.ready = False
        if not self.proc:
            return
        try:
            self.proc.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self.proc.wait(timeout=195)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            raise RuntimeError("Colab 释放未确认，请检查本场记录") from None
        self.reader.join(3)
        self.proc.stdout.close()
        if (
            self.requested or self.proc.returncode and not self.log.exists()
        ) and not self.released:
            raise RuntimeError("Colab 释放未确认，请检查本场记录")

    def request(self, task, on_chunk):
        # Replies have sample offsets, but no turn IDs. Only one reader can
        # own the stream even if the studio prepares two lines concurrently.
        with self.serial:
            return self._exchange(task, on_chunk)

    def _exchange(self, task, on_chunk):
        if not self.available():
            raise ConnectionError("colab unavailable")
        try:
            self.proc.stdin.write(json.dumps(task, allow_nan=False).encode() + b"\n")
            self.proc.stdin.flush()
            end = time.monotonic() + 55
            pcm = bytearray()
            while True:
                item = self._next(end)
                if item["event"] == "done":
                    if len(pcm) <= 6000 or len(pcm) != item["samples"] * 2:
                        raise ValueError("incomplete L4 voice")
                    if on_chunk is None:
                        item.update(pack_voice(bytes(pcm), task.get("codec", "pcm")))
                    return item
                if item["event"] != "audio" or item["offset"] * 2 != len(pcm):
                    raise ValueError("L4 packet order")
                block = base64.b64decode(item["chunk"], validate=True)
                if not block or len(block) % 2 or len(pcm) + len(block) > 1440000:
                    raise ValueError("invalid L4 voice")
                pcm.extend(block)
                if on_chunk:
                    on_chunk(block)
        except BaseException:
            self.ready = False
            raise


class ColabLink:
    """Retain the usual Helium model and memory. Never retry speech on Fish."""

    def __init__(self, host, backend):
        self.host, self.backend = host, backend
        self.show_id = host.show_id
        self.info = dict(
            host.info,
            voice="drama-3",
            directed=True,
            voice_continuity=1,
            pcm_stream=2,
            provider="colab-l4",
        )

    def request(self, *, on_chunk=None, **task):
        if task.get("op") == "voice":
            return self.backend.request(task, on_chunk)
        return self.host.request(**task)
