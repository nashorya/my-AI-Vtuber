"""Isolate the native Blue OpenGL context. At most one pose is in flight."""

import json
import mmap
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from PIL import Image

SIZE = 1600 * 900 * 3


def render(ready, path, air):
    from motion import Blue
    from panels import Panels
    from record import load_room

    base = load_room(Path("room.png"))
    art = {
        view.art.size: view.art
        for view in (Panels(m, base, air=air) for m in ("talk", "desktop"))
    }
    actor = Blue(ready)
    try:
        actor.pg.display.set_caption("Blue V3 · 小双")
        with open(path, "r+b") as file, mmap.mmap(file.fileno(), SIZE) as buf:
            print("BLUE_READY", flush=True)
            for line in sys.stdin.buffer:
                ts, size, pose = json.loads(line)
                for event in actor.pg.event.get():
                    if event.type == actor.pg.QUIT or (
                        event.type == actor.pg.KEYDOWN
                        and event.key == actor.pg.K_ESCAPE
                    ):
                        print("BLUE_STOP", flush=True)
                        return
                data = actor.paint(art[tuple(size)], pose, ts).tobytes()
                buf[: len(data)] = data
                print("BLUE_FRAME", flush=True)
    finally:
        actor.close()


def _read(pipe, events):
    try:
        for raw in pipe:
            if raw.strip() in (b"BLUE_READY", b"BLUE_FRAME", b"BLUE_STOP"):
                events.put(raw.strip())
    finally:
        events.put(b"END")


class BlueWorker:
    timeout = 2.6
    startup = 12
    attempts = 2

    def __init__(self, ready, air):
        self.ready = ready
        self.air = air
        self.restarts = 0
        self.history = []
        self.pending = None
        self.process = None
        self.temp = tempfile.TemporaryDirectory(prefix="blue-v3-")
        self.path = Path(self.temp.name) / "avatar.rgb"
        self.file = self.path.open("w+b")
        self.file.truncate(SIZE)
        self.buffer = mmap.mmap(self.file.fileno(), SIZE)
        try:
            self._start()
            if self.events.get(timeout=35) != b"BLUE_READY":
                raise RuntimeError("Blue V3 初始化失败")
            self.loading = False
        except BaseException:
            self.close()
            raise

    def _start(self):
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("HER_", "BILIBILIVE_"))
            and not k.endswith(("_KEY", "_TOKEN", "_PASSWORD"))
            and k != "BLUE_SSH"
        }
        self.events = queue.Queue()
        self.loading = True
        self.pending = None
        self.unusable = None
        self.started = time.monotonic()
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-u",
                str(Path(__file__).resolve()),
                str(self.ready),
                str(self.path),
                str(int(self.air)),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=env,
        )
        self.reader = threading.Thread(
            target=_read, args=(self.process.stdout, self.events), daemon=True
        )
        self.reader.start()

    def _dispose(self):
        child = self.process
        if child is None:
            return
        if child.poll() is None:
            child.kill()
        child.wait(timeout=2)
        child.stdin.close()
        self.reader.join(timeout=1)
        child.stdout.close()
        self.process = None

    def close(self):
        self._dispose()
        self.buffer.close()
        self.file.close()
        self.temp.cleanup()

    def _recover(self):
        self._dispose()
        now = time.monotonic()
        self.history = [t for t in self.history if t > now - 60]
        if len(self.history) >= self.attempts:
            raise RuntimeError(
                "Blue 渲染器已尝试重启两次，仍未能稳定恢复，正在结束本场。"
            )
        self.history.append(now)
        self.restarts += 1
        print(
            f"Blue 画面中断，正在重建渲染器（{len(self.history)}/2），语音继续。",
            flush=True,
        )
        self._start()

    def paint(self, background, pose, t):
        if self.loading or self.pending is not None:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                if (
                    self.loading and time.monotonic() - self.started > self.startup
                ) or (
                    self.pending is not None
                    and time.monotonic() - self.pending > self.timeout
                ):
                    self._recover()
                return None
            if event == b"BLUE_STOP":
                raise InterruptedError("用户关闭了 Blue 窗口")
            if event == b"END":
                self._recover()
                return None
            # A late pose was calculated for an obsolete voice position.
            # Discard it and request the current pose immediately.
            if event == b"BLUE_FRAME":
                if self.unusable is None:
                    self.unusable = self.pending
                if time.monotonic() - self.unusable > self.timeout:
                    self._recover()
                    return None
            self.pending = None
            self.loading = False
        self.pending = time.monotonic()
        try:
            raw = json.dumps(
                [t, background.size, pose], default=float, allow_nan=False
            ).encode()
            self.process.stdin.write(raw + b"\n")
            self.process.stdin.flush()
            event = self.events.get(timeout=0.175)
        except queue.Empty:
            return None
        except OSError:
            self._recover()
            return None
        if event == b"BLUE_STOP":
            raise InterruptedError("用户关闭了 Blue 窗口")
        if event != b"BLUE_FRAME":
            self._recover()
            return None
        self.pending = None
        self.unusable = None
        w, h = background.size
        return Image.frombytes("RGB", (w, h), self.buffer[: w * h * 3])


if __name__ == "__main__":
    render(sys.argv[1], sys.argv[2], sys.argv[3] == "1")
