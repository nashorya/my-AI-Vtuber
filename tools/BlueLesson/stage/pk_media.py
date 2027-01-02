"""Bounded, peer-only receive buffer shared by local WebRTC and the PK adapter."""

from __future__ import annotations

import io
import threading
import time
from collections import deque
from fractions import Fraction

import numpy as np

RATE, HZ = 24000, 6
SIZE = (384, 216)


class Capture:
    """Keep track times on one clock. Never extend a stale face or synthesize speech."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.pictures = deque(maxlen=54)
        self.sounds = deque(maxlen=280)
        self.total = [0, 0]
        self.energy = 0.0
        self.began = clock()
        self.listener = None

    def listen(self, callback):
        with self.lock:
            self.listener = callback
            if callback:
                for end, samples in self.sounds:
                    if self.clock() - end <= 1:
                        callback(end, samples)

    def picture(self, image):
        from PIL import ImageOps

        now = self.clock()
        if self.pictures and now - self.pictures[-1][0] < 0.102:
            return
        image = ImageOps.pad(image.convert("RGB"), SIZE)
        with self.lock:
            self.pictures.append((now, image))
            self.total[0] += 1

    def audio(self, pcm):
        samples = np.frombuffer(pcm, dtype="<i2").copy()
        if not 0 < len(samples) <= RATE:
            return
        end = self.clock()
        with self.lock:
            if self.sounds:
                expected = self.sounds[-1][0] + len(samples) / RATE
                if abs(expected - end) < 0.10:
                    end = expected
            self.sounds.append((end, samples))
            if self.listener:
                self.listener(end, samples)
            self.total[1] += len(samples)
            self.energy += float(np.square(samples.astype("float64")).sum())

    def stats(self):
        with self.lock:
            return {
                "frames": self.total[0],
                "samples": self.total[1],
                "rms": round((self.energy / max(1, self.total[1])) ** 0.5, 2),
            }

    def fresh(self):
        t = self.clock()
        with self.lock:
            return (
                bool(self.pictures and t - self.pictures[-1][0] < 0.75),
                bool(self.sounds and t - self.sounds[-1][0] < 0.45),
            )

    def monitor(self, samples):
        """Return a playout block and camera frame on the same delayed media clock."""
        at = self.clock() - 0.095
        with self.lock:
            pictures, sounds = list(self.pictures), list(self.sounds)
        image = min(pictures, key=lambda item: abs(item[0] - at), default=None)
        out = np.zeros(samples, dtype=np.float32)
        for stamp, pcm in reversed(sounds):
            end = round((stamp - at) * RATE)
            if end <= 0:
                break
            start = end - len(pcm)
            i, j = max(start, 0), min(end, samples)
            if i < j:
                out[i:j] = pcm[i - start : j - start] / 32768
        return (image[1] if image and abs(image[0] - at) < 0.25 else None), out

    def clip(self, seconds=4):
        """Encode the time-aligned tail, only when media has actually arrived."""
        import av
        from PIL import Image

        end = self.clock()
        with self.lock:
            images, sounds = list(self.pictures), list(self.sounds)
        starts = ([images[0][0]] if images else []) + (
            [sounds[0][0] - len(sounds[0][1]) / RATE] if sounds else []
        )
        if not starts:
            return None
        count = int(min(seconds, end - min(starts)) * HZ)
        if count < HZ or not any(self.fresh()):
            return None
        begin = end - count / HZ
        signal = np.zeros(count * (RATE // HZ), dtype="<i2")
        have_audio = False
        for stamp, data in sounds:
            hi = round((stamp - begin) * RATE)
            lo = hi - len(data)
            left, right = max(0, lo), min(len(signal), hi)
            if right > left:
                signal[left:right] = data[left - lo : right - lo]
                have_audio = True
        output = io.BytesIO()
        with av.open(output, "w", format="mp4") as mux:
            video = mux.add_stream("libx264", rate=HZ)
            video.width, video.height = SIZE
            video.pix_fmt = "yuv420p"
            video.options = {"preset": "ultrafast", "crf": "21", "tune": "zerolatency"}
            if have_audio:
                stream = mux.add_stream("aac", rate=RATE)
                stream.layout = "mono"
            blank = Image.new("RGB", SIZE)
            for i in range(count):
                at = begin + (i + 0.5) / HZ
                img = min(images, key=lambda item: abs(item[0] - at), default=None)
                frame = av.VideoFrame.from_image(
                    img[1] if img and abs(img[0] - at) < 0.23 else blank
                )
                frame.pts, frame.time_base = i, Fraction(1, HZ)
                mux.mux(video.encode(frame))
            mux.mux(video.encode())
            if have_audio:
                for i in range(0, len(signal), 1024):
                    frame = av.AudioFrame.from_ndarray(
                        signal[None, i : i + 1024], format="s16", layout="mono"
                    )
                    frame.pts, frame.sample_rate, frame.time_base = (
                        i,
                        RATE,
                        Fraction(1, RATE),
                    )
                    mux.mux(stream.encode(frame))
                mux.mux(stream.encode())
        return output.getvalue()


class LocalPair:
    """Two in-process, bidirectional WebRTC endpoints. Host ICE only, no signalling service."""

    def __init__(self, peer, return_feed, *, audio=True, video=True, peer_video=None):
        import asyncio

        self.near, self.far = Capture(), Capture()
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.tasks = []
        self.pcs = []
        self.error = None
        try:
            self.run(self.connect(peer, return_feed, audio, video, peer_video))
        except BaseException:
            self.close()
            raise

    def run(self, coro):
        import asyncio

        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout=10)

    async def connect(self, peer, return_feed, audio, video, peer_video):
        import asyncio

        from aiortc import (
            AudioStreamTrack,
            RTCConfiguration,
            RTCPeerConnection,
            VideoStreamTrack,
        )
        from aiortc.mediastreams import MediaStreamError
        from av import AudioFrame, VideoFrame
        from av.audio.resampler import AudioResampler

        class Mic(AudioStreamTrack):
            def __init__(self, source):
                super().__init__()
                self.source, self.pos = source, 0
                self.start = None

            async def recv(self):
                if self.start is None:
                    self.start = time.monotonic()
                await asyncio.sleep(
                    max(0, self.start + self.pos / RATE - time.monotonic())
                )
                samples = self.source.audio(self.pos, 480)
                frame = AudioFrame.from_ndarray(
                    samples.reshape(1, -1), format="s16", layout="mono"
                )
                frame.sample_rate, frame.pts, frame.time_base = (
                    RATE,
                    self.pos,
                    Fraction(1, RATE),
                )
                self.pos += 480
                return frame

        class Cam(VideoStreamTrack):
            def __init__(self, source):
                super().__init__()
                self.source, self.pos = source, 0
                self.start = None

            async def recv(self):
                if self.start is None:
                    self.start = time.monotonic()
                await asyncio.sleep(
                    max(0, self.start + self.pos / 12 - time.monotonic())
                )
                frame = VideoFrame.from_image(self.source.picture(self.pos / 12))
                frame.pts, frame.time_base = self.pos, Fraction(1, 12)
                self.pos += 1
                return frame

        async def receive(track, output):
            resampler = AudioResampler(format="s16", layout="mono", rate=RATE)
            try:
                while True:
                    frame = await track.recv()
                    if track.kind == "video":
                        output.picture(frame.to_image())
                    else:
                        for block in resampler.resample(frame):
                            output.audio(block.to_ndarray().tobytes())
            except (MediaStreamError, asyncio.CancelledError):
                return
            except Exception as e:  # noqa: BLE001 - report codec failures to the desk
                self.error = type(e).__name__

        a, b = self.pcs = [
            RTCPeerConnection(RTCConfiguration(iceServers=[])) for _ in range(2)
        ]
        for pc, capture in [(a, self.near), (b, self.far)]:
            pc.on(
                "track",
                lambda track, c=capture: self.tasks.append(
                    asyncio.create_task(receive(track, c))
                ),
            )
        for pc, source in [(a, return_feed), (b, peer)]:
            if audio:
                pc.addTrack(Mic(source))
            if video and (pc is a or peer_video is not False):
                pc.addTrack(Cam(source))
            # Restrict candidate gathering on these test transports to loopback.
            # aioice excludes loopback in its default host enumeration.
            for tr in pc.getTransceivers():
                ice = tr.sender.transport.transport._connection
                collect = ice.get_component_candidates

                async def local_only(component, addresses, gather=collect):
                    return await gather(component=component, addresses=["127.0.0.1"])

                ice.get_component_candidates = local_only
        await a.setLocalDescription(await a.createOffer())
        await b.setRemoteDescription(a.localDescription)
        await b.setLocalDescription(await b.createAnswer())
        await a.setRemoteDescription(b.localDescription)
        for _ in range(120):
            if all(pc.connectionState == "connected" for pc in self.pcs):
                return
            await asyncio.sleep(0.03)
        raise TimeoutError("local WebRTC handshake")

    async def shutdown(self):
        import asyncio

        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        for pc in self.pcs:
            await pc.close()

    def close(self):
        if self.loop.is_closed():
            return
        try:
            self.run(self.shutdown())
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join(3)
            if not self.thread.is_alive():
                self.loop.close()


class Fixture:
    """Short, local MP4 used as the remote camera and microphone in rehearsal."""

    def __init__(self, path):
        import av

        if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("a short local MP4 is required")
        with av.open(io.BytesIO(path.read_bytes()), format="mp4") as src:
            if not src.streams.audio:
                raise ValueError("fixture needs a microphone track")
            video = src.streams.video[0] if src.streams.video else None
            if video and not 0 < video.width * video.height <= 1920 * 1080:
                raise ValueError("fixture resolution")
            self.frames = []
            parts = []
            audio = av.AudioResampler(format="s16", layout="mono", rate=RATE)
            for frame in src.decode(
                *([src.streams.audio[0], video] if video else [src.streams.audio[0]])
            ):
                if frame.time is None or not -0.1 <= frame.time <= 12:
                    raise ValueError("fixture must start at zero and be under 12s")
                if isinstance(frame, av.VideoFrame):
                    if not self.frames or self.frames[-1][0] + 0.07 <= frame.time:
                        self.frames.append(
                            (frame.time, frame.to_image().resize((640, 360)))
                        )
                else:
                    parts.extend(x.to_ndarray().ravel() for x in audio.resample(frame))
            if not parts or (video and not self.frames):
                raise ValueError("empty media track")
            self.samples = np.concatenate(parts)
            self.duration = len(self.samples) / RATE
            if not 1 <= self.duration <= 12 or (
                self.frames and abs(self.frames[-1][0] - self.duration) > 0.65
            ):
                raise ValueError("fixture duration or sync")

    def picture(self, t):
        return min(self.frames, key=lambda item: abs(item[0] - t % self.duration))[1]

    def audio(self, pos, n):
        return self.samples[(pos + np.arange(n)) % len(self.samples)]
