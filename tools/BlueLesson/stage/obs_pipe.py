"""One-way raw program feed to the local recorder. No desktop capture."""

import json
import os
import queue
import struct
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np

from directing import LAYOUTS
from record import BLOCK, FPS


class StreamStartError(RuntimeError):
    """A safe, specific failure reported by the publishing relay."""


class ObsInput:
    def __init__(
        self,
        exe,
        *,
        endpoint=None,
        tier_port=None,
        cancelled=None,
        delay=0,
        audio_master=False,
        harbor=None,
    ):
        self.clock = SoundClock(self) if audio_master else None
        self.harbor = harbor
        if harbor is not None:
            from web_scene.live import WebClock

            self.clock = WebClock(self)
        self.endpoint = endpoint
        self.tier_port = tier_port
        self.cancelled = cancelled
        self.air = endpoint is not None
        self.streaming = False
        self.stopped = False
        self.exe = exe
        self.log = queue.Queue()
        self.recording = None
        self.cut_at = None
        self.mute_ack_ms = None
        self.ready = False
        self.routes = queue.SimpleQueue()
        self.requests = []
        self.director = None
        self.layout = None
        self.desired = None
        self.delay = delay
        self.schedule = deque()
        self.can_hold = False
        self.last_frame = None
        self.held_packets = 0
        self.gap_frames = self.peak_gap = self.received = 0
        self.peak_write_ms = 0
        self._floor = 0.0
        self._gap_seen = 0
        self._refill = 0
        self._render_started = None
        self._window = deque(maxlen=FPS)

    def render_lag(self, start, frame):
        # The relay inserts complete A/V ticks during a stall. Its clock
        # keeps going, so this fixed phase shift cannot be rendered away.
        self._render_started = time.monotonic()
        raw = self._render_started - start - frame / FPS
        if not self.can_hold:
            return raw
        elapsed = raw - self.gap_frames / FPS
        self._window.append(elapsed)
        if len(self._window) == FPS:
            self._floor = max(0.0, min(self._window))
        # After a missed tick refill the bounded relay queue promptly. When
        # rendering fits comfortably inside the budget, return to full rate.
        if self.gap_frames > self._gap_seen:
            self._refill = max(self._refill, 8)
            self._gap_seen = self.gap_frames
        refill = 0.100 if self._refill else 0.0
        self._refill = max(0, self._refill - 1)
        return max(refill, elapsed - self._floor)

    def __enter__(self):
        env = os.environ.copy()
        for key in tuple(env):
            if key.startswith("HER_") and key not in (
                "HER_OBS_PORT",
                "HER_OBS_PASSWORD",
                "HER_STAGE_LAYOUTS",
            ):
                env.pop(key)
        for key in (
            "BLUE_SSH",
            "GOOGLE_API_KEY",
            "GEMINI_API_KEY",
            "FISH_API_KEY",
            "BILIBILIVE_API_TOKEN",
        ):
            env.pop(key, None)
        if self.tier_port:
            env["HER_STAGE_TIER_PORT"] = str(self.tier_port)
        if self.air:
            env["HER_AIR_ARMED"] = "one-show"
        env.pop("XS_HARBOR_URL", None)
        if self.harbor:
            env["XS_HARBOR_URL"] = self.harbor.url
        elif self.clock:
            env["HER_STAGE_CLOCK"] = "pcm-v1"
        self.proc = subprocess.Popen(
            [str(self.exe), "studio-air" if self.air else "studio-guarded"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=env,
        )

        def read():
            for b in self.proc.stdout:
                if self.clock and self.clock.receive(b.strip()):
                    continue
                if b.strip() == b"STUDIO_MUTED" and self.cut_at is not None:
                    self.mute_ack_ms = round(1000 * (time.monotonic() - self.cut_at))
                if b.strip() == b"STUDIO_ON_AIR":
                    self.streaming = True
                if b.strip() == b"STUDIO_OFF_AIR":
                    self.stopped = True
                if b.strip() == b"STUDIO_HOLD_V1":
                    self.can_hold = True
                elif b.startswith(b"STUDIO_CLOCK "):
                    self.gap_frames, self.peak_gap = map(int, b.split()[1:])
                elif b.startswith((b"STUDIO_PACING ", b"STUDIO_GAP ")):
                    self.received, self.gap_frames, self.peak_gap = map(
                        int, b.split()[1:]
                    )
                    if b.startswith(b"STUDIO_GAP "):
                        print(
                            f"节目输入暂缓，累计补位 {self.gap_frames} 帧，最长 {self.peak_gap} 帧。",
                            flush=True,
                        )
                elif b.startswith(b"STUDIO_LAYOUT "):
                    self.routes.put(int(b.split()[1]))
                else:
                    self.log.put(b.strip())
            self.log.put(None)

        self.reader = threading.Thread(target=read, daemon=True)
        self.reader.start()
        try:
            if self.air:
                payload = json.dumps(self.endpoint, ensure_ascii=True).encode()
                self.endpoint = None
                if len(payload) > 8192:
                    raise ValueError("invalid endpoint length")
                self.proc.stdin.write(len(payload).to_bytes(2, "big") + payload)
                self.proc.stdin.flush()
            start_log = None
            early_stop = False
            until = time.monotonic() + (52 if self.air else 35)
            while True:
                if self.cancelled and self.cancelled():
                    raise InterruptedError("stage stopped")
                if time.monotonic() >= until:
                    raise TimeoutError("OBS startup timeout")
                try:
                    line = self.log.get(timeout=0.2)
                except queue.Empty:
                    continue
                if line is None:
                    if start_log and start_log.failed_dns():
                        raise StreamStartError(
                            "OBS 推流域名解析失败（RTMP 11001）。请运行 --check-push 检查 Windows DNS。"
                        )
                    if early_stop:
                        raise StreamStartError(
                            "OBS 在确认首批推流数据前已停止，请检查本次 OBS 推流日志。"
                        )
                    raise RuntimeError("OBS recorder failed preflight")
                if line == b"STUDIO_STREAM_STOPPED_BEFORE_READY":
                    early_stop = True
                if line == b"HARBOR_LOADING" and self.harbor:
                    deadline = time.monotonic() + 22
                    while not self.harbor.ready.wait(0.1):
                        if self.cancelled and self.cancelled():
                            raise InterruptedError("本场已取消")
                        if (
                            self.harbor.failure
                            or time.monotonic() > deadline
                            or self.proc.poll() is not None
                        ):
                            raise StreamStartError(
                                self.harbor.failure
                                or "夜港加载超时，请检查 OBS 浏览器源与硬件加速。"
                            )
                    self.proc.stdin.write(b"H")
                    self.proc.stdin.flush()
                if line == b"STUDIO_AIR_PREPARED":
                    if not self.air or self.cancelled and self.cancelled():
                        raise InterruptedError("broadcast cancelled before publishing")
                    from push_route import StartLog

                    start_log = StartLog()
                    self.proc.stdin.write(b"Z")
                    self.proc.stdin.flush()
                if line == b"STUDIO_READY":
                    if self.air != self.streaming:
                        raise RuntimeError("OBS broadcast state mismatch")
                    if self.clock:
                        self.clock.start()
                    self.ready = True
                    return self
        except BaseException:
            self.__exit__(True, None, None)
            raise

    def feedback(self):
        while self.director and not self.routes.empty():
            code = self.routes.get_nowait()
            index = len(self.director.history)
            if index >= len(self.requests) or self.requests[index] != code:
                raise RuntimeError("OBS layout receipt mismatch")
            self.director.acknowledge(code)

    def send(self, frame, screen):
        if self.clock:
            return self.clock.picture(frame, screen, self.route(screen))
        packet = bytes(BLOCK * 2)
        if screen.sounds:
            at, signal = screen.sounds[-1]
            i = (screen.n - 1 - at) * BLOCK
            if 0 <= i < len(signal):
                packet = (
                    (np.clip(signal[i : i + BLOCK], -0.997, 0.997) * 32767)
                    .astype("<i2")
                    .tobytes()
                )
        if getattr(screen, "guest", None) is not None:
            own = np.frombuffer(packet.ljust(BLOCK * 2, b"\0"), dtype="<i2").astype(
                np.float32
            )
            packet = (
                np.clip(own + screen.guest * 14745, -32767, 32767)
                .astype("<i2")
                .tobytes()
            )
        header = self.route(screen)
        packet = packet.ljust(BLOCK * 2, b"\0")
        begin = time.monotonic()
        if self.can_hold and self._render_started is not None:
            cost = begin - self._render_started
            if cost > 0.90 / FPS:
                self._refill = max(self._refill, 2)
        # A repeated frame still carries a fresh audio packet. Never reuse
        # pixels for a layout change or before negotiating relay support.
        if (
            self.can_hold
            and not header
            and frame is self.last_frame
            and frame is not None
        ):
            if self.cut_at is not None:
                raise RuntimeError("studio already stopped")
            self.proc.stdin.write(b"\x03" + packet)
            self.proc.stdin.flush()
            self.held_packets += 1
        else:
            self.write(frame.tobytes(), packet, header)
        self.last_frame = frame if self.can_hold else None
        self.peak_write_ms = max(
            self.peak_write_ms, round(1000 * (time.monotonic() - begin))
        )

    def route(self, screen):
        header = 0
        if (
            getattr(getattr(screen, "p", None), "director", None)
            and screen.p.director.layouts
        ):
            self.director = screen.p.director
            self.feedback()
            layout, visible = self.director.target(screen.p)
            code = LAYOUTS.index(layout) * 2 + int(visible)
            immediate = screen.p.pause or screen.p.recovery or self.desired is None
            if immediate:
                self.schedule.clear()
                self.desired = code
            elif self.desired != code:
                self.desired = code
                self.schedule.append((screen.n + self.delay, code))
            if not immediate:
                code = self.layout
                while self.schedule and self.schedule[0][0] <= screen.n:
                    _, code = self.schedule.popleft()
            if code is not None and code != self.layout:
                self.layout = code
                layout, visible = LAYOUTS[code // 2], bool(code % 2)
                header = 128 + code
                self.requests.append(code)
                screen.p.note("obs_request", layout=layout, visible=visible)
        return header

    def write(self, pixels, packet, header=0):
        if len(packet) != BLOCK * 2 or len(pixels) != 1600 * 900 * 3:
            raise ValueError("invalid studio packet")
        if self.cut_at is not None:
            raise RuntimeError("studio already stopped")
        self.last_frame = None
        self.proc.stdin.write(bytes([header]) + packet)
        self.proc.stdin.write(pixels)
        self.proc.stdin.flush()

    def cut(self):
        if self.cut_at is None:
            self.cut_at = time.monotonic()
            if self.clock:
                with self.clock._io:
                    self.proc.stdin.write(b"\x01")
                    self.proc.stdin.flush()
            else:
                self.proc.stdin.write(b"\x01")
                self.proc.stdin.flush()

    def __exit__(self, exc, *_):
        try:
            if self.ready and self.cut_at is None:
                if exc:
                    self.cut()
                else:
                    self.proc.stdin.write(b"\x02")
        except BrokenPipeError:
            pass
        try:
            self.proc.stdin.close()
        except BrokenPipeError:
            pass
        try:
            code = self.proc.wait(timeout=32)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            raise
        self.reader.join(timeout=2)
        self.proc.stdout.close()
        if self.clock and self.ready:
            print(
                f"音频时钟 {self.received} 帧，语音 {self.clock.voice_ticks} 帧，跳过 {self.clock.skipped} 帧，过渡画面 {self.clock.slates} 帧。",
                flush=True,
            )
        if self.can_hold:
            print(
                f"节目输入 {self.received} 帧，复用画面 {self.held_packets} 帧，补位 {self.gap_frames} 帧，最长连续补位 {self.peak_gap} 帧，写入最慢 {self.peak_write_ms} ms。",
                flush=True,
            )
        if self.cut_at is not None and self.mute_ack_ms is None and not exc:
            raise RuntimeError("OBS mute unconfirmed")
        self.feedback()
        if self.air and not exc and not self.stopped:
            raise RuntimeError("OBS 未确认停播，请立即核对")
        if (
            not exc
            and self.director
            and len(self.director.history) != len(self.requests)
        ):
            raise RuntimeError("OBS layout not confirmed")
        if code and not exc:
            raise RuntimeError("local OBS recording was not confirmed")
        while not self.log.empty():
            row = self.log.get()
            if row and row.startswith(b"STUDIO_RESULT "):
                self.recording = Path(json.loads(row.split(b" ", 1)[1]))
        if not exc and (
            not self.recording
            or not self.recording.is_absolute()
            or str(self.recording).startswith(("//", "\\\\"))
            or not self.recording.is_file()
        ):
            raise RuntimeError("missing local OBS output")


class ObsPacer:
    """Catch up on software GL without dropping audio, input or logic ticks."""

    def __init__(self):
        self.previous = None
        self.signature = None
        self.repeated = 0
        self.run = 0
        self.longest_run = 0
        self.jams = []
        self.max_lag = 0
        self.peak_render_ms = 0

    def render(self, screen, delivery, lag):
        p = screen.p
        self.max_lag = max(self.max_lag, lag)
        if lag >= 0.2:
            if not self.jams or screen.n - self.jams[-1]["last"] > 1:
                self.jams.append(
                    dict(first=screen.n, last=screen.n, peak_ms=0, scene=p.scene)
                )
            row = self.jams[-1]
            row.update(last=screen.n, peak_ms=max(row["peak_ms"], round(1000 * lag)))
        # Never retain submitted art, or repeat across a control/voice/scene edge.
        eligible = not p.pause and p.scene not in ("reverse", "portrait")
        key = (
            p.index,
            p.epoch,
            p.current,
            p.stats["control"],
            screen.last,
            p.rest_until,
            p.opening_tally,
            p.stats["votes"],
            p.stats["review_votes"],
            p.stats["strokes"],
            p.stats["move"],
        )
        # At a large backlog spend at most 125 ms of the output timeline on
        # one held picture. Always advance the PCM packet and event loop.
        allowance = 3 if lag >= 0.30 else 2 if lag >= 0.18 else 1
        if (
            eligible
            and delivery is None
            and self.previous is not None
            and self.signature == key
            and self.run < allowance
            and lag >= 0.085
        ):
            frame = self.previous
            self.run += 1
            self.longest_run = max(self.longest_run, self.run)
            self.repeated += 1
            screen.n += 1
            return frame
        self.run = 0
        started = time.monotonic()
        frame = screen.frame(delivery)
        self.peak_render_ms = max(
            self.peak_render_ms, round(1000 * (time.monotonic() - started))
        )
        self.previous = frame if eligible else None
        self.signature = key
        return frame


class SoundClock:
    """Serialize video frames and voice packets. Playback receipts drive the mouth."""

    def __init__(self, obs):
        self.obs = obs
        self.negotiated = False
        self.pcm_v2 = False
        self._io = threading.Lock()
        self.voice_id = 0
        self.receipt = ("idle", 0)
        self.changed = threading.Event()
        self.next = 0
        self.skipped = self.stale = self.replaced = self.slates = self.voice_ticks = 0
        self.utterances = []
        self.identity = None
        self.displayed = 0
        self.peak_render_ms = 0

    def receive(self, line):
        if line == b"STUDIO_PCM_V2":
            self.pcm_v2 = (
                True  # Capability only. V1 is emitted after the OBS preflight.
            )
        elif line.startswith(b"STUDIO_VOICE "):
            fields = line.split()
            if (
                len(fields) == 5
                and fields[1] == str(self.voice_id).encode()
                and fields[4].isdigit()
            ):
                status = fields[2].decode("ascii", "ignore")
                samples = int(fields[4])
                if (
                    self.receipt[0] not in ("played", "cancelled", "timeout", "error")
                    and samples >= self.receipt[1]
                ):
                    self.receipt = status, samples
        elif line == b"STUDIO_PCM_V1":
            self.negotiated = True
        elif line.startswith(b"STUDIO_TICK "):
            self.next = int(line.split()[1])
            self.changed.set()
        elif line.startswith(b"STUDIO_MASTER "):
            (
                self.obs.received,
                self.obs.held_packets,
                self.obs.peak_gap,
                self.stale,
                self.replaced,
                self.voice_ticks,
                self.slates,
            ) = map(int, line.split()[1:])
        elif line.startswith(b"STUDIO_SPEECH "):
            self.utterances.append(tuple(map(int, line.split()[1:])))
        elif line.startswith(b"STUDIO_BACKPRESSURE "):
            print("本机编码或 OBS 接收较慢，正在等待恢复。", flush=True)
        else:
            return False
        return True

    def open_voice(self):
        self.voice_id += 1
        self.receipt = ("starting", 0)
        self.stream_write(struct.pack("<BI", 8, self.voice_id))
        return self.voice_id

    def stream_write(self, data):
        self._write(data)

    def _write(self, header, data=None):
        with self._io:
            self._write_locked(header, data)

    def _write_locked(self, header, data):
        if self.obs.cut_at is not None:
            raise RuntimeError("studio already stopped")
        dest = self.obs.proc.stdin
        dest.write(header)
        if data is not None:
            dest.write(data)
        dest.flush()

    def start(self):
        from PIL import Image, ImageDraw

        from panels import CREAM, HONEY, INK, txt

        if not self.negotiated:
            raise RuntimeError("缺少带音频时钟的本机模块")
        standby = Image.new("RGB", (1600, 900), INK)
        d = ImageDraw.Draw(standby)
        txt(d, (800, 407), "画面恢复中", 62, CREAM)
        txt(d, (800, 510), "AI 小双", 30, HONEY)
        self._write(bytes([6]), standby.tobytes())

    def position(self, screen):
        # No per-frame backlog. Visit the next playable tick, even if a draw
        # took several seconds. PCM is consumed by C# throughout the wait.
        deadline = time.monotonic() + 14
        while screen.n > self.next:
            self.changed.wait(0.05)
            self.changed.clear()
            if self.obs.cancelled and self.obs.cancelled():
                raise InterruptedError("本场已取消")
            if self.obs.proc.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError("OBS 播放时钟未恢复")
        target = max(self.next, screen.n)
        self.skipped += target - screen.n
        screen.n = target
        return target

    def voice(self, tick, signal):
        if self.obs.cut_at is not None and signal is None:
            return
        pcm = (
            b""
            if signal is None
            else (np.clip(signal, -0.997, 0.997) * 32767).astype("<i2").tobytes()
        )
        if len(pcm) > 24000 * 2 * 120:
            raise ValueError("单条语音超长")
        self._write(struct.pack("<BII", 4, tick, len(pcm)), pcm)

    def before(self, screen):
        p = screen.p
        version = getattr(getattr(p, "entries", None), "version", None)
        # Discard art immediately on scene change, cancellation or withdrawal.
        key = (
            p.index,
            p.epoch,
            p.pause,
            p.recovery,
            version,
            p.approved,
            getattr(getattr(p, "reverse", None), "visible", None),
        )
        if key != self.identity:
            self._write(bytes([7]))
            self.identity = key

    def render(self, screen, delivery):
        self.before(screen)
        start = time.monotonic()
        frame = screen.frame(delivery)
        self.peak_render_ms = max(
            self.peak_render_ms, round(1000 * (time.monotonic() - start))
        )
        return frame

    def picture(self, frame, screen, header):
        if header:
            self._write(bytes([header]))
        stamp = screen.n - 1
        if frame is None or self.next - stamp > 5:
            self.skipped += 1
            return
        start = time.monotonic()
        self._write(struct.pack("<BI", 5, stamp), frame.tobytes())
        self.obs.peak_write_ms = max(
            self.obs.peak_write_ms, round(1000 * (time.monotonic() - start))
        )
        self.displayed += 1

    def summary(self):
        return dict(
            output_frames=self.obs.received,
            submitted=self.displayed,
            skipped=self.skipped,
            obsolete=self.stale,
            superseded=self.replaced,
            slate_frames=self.slates,
            pcm_frames=self.voice_ticks,
            speech_starts=self.utterances,
            render_peak_ms=self.peak_render_ms,
            write_peak_ms=self.obs.peak_write_ms,
        )
