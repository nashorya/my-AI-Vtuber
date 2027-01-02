"""Optional local Drama 3 Q4_K voice for a pre-provisioned Linux GPU worker.

The host chooses the backend and private bank. Neither reference paths nor
sampling parameters come from chat. Importing this module never allocates a GPU.
"""

import asyncio
import ctypes as C
import ctypes.util
import hashlib
import io
import json
import sys
import threading
import time
import wave
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from drama_voice import DramaVoice, _StagePCM, plan, plan_passage
from voice_expression import normalize_arc

_REQUIRED = ("v3", "playful", "hushed")
# Reuse a voice anchor. Extra references colour a performance, never replace it.
_REFS = {
    "playful": "playful",
    "curious": "hushed",
    "happy": "bright",
    "surprised": "startled",
    "shy": "shy",
    "upset": "upset",
    "sad": "sad",
    "gentle": "gentle",
    "focused": "focused",
    "angry": "firm",
}
_OPTIONAL = tuple(key for key in _REFS.values() if key not in _REQUIRED)
_LEGACY_HUSHED = {"shy", "gentle", "sad", "upset"}
# The three short cues can also be combined into a single direction for a turn.
_CUES = {
    "neutral": ("自然放松",) * 3,
    "focused": ("稍微认真起来", "认真确认，吐字清楚", "专注地逐字确认，重音清晰"),
    "gentle": (
        "声音稍微放软",
        "温柔地靠近说，尾音放轻",
        "像在耐心安慰人，贴近耳边轻轻说",
    ),
    "happy": ("嘴角有点笑意", "忍不住开心，语调轻快", "惊喜又雀跃，语速加快，别喊"),
    "playful": ("带点笑意打趣", "憋着笑逗对方", "故意停一下，得意地反问"),
    "shy": (
        "有点不好意思",
        "害羞地迟疑一下，声音放轻",
        "羞得说不出口，犹豫着越说越小声",
    ),
    "surprised": ("有点意外", "惊讶地一顿，语调扬起", "一下子愣住，急着确认，别尖叫"),
    "curious": ("试探着轻声问", "好奇地凑近，等对方接话", "忍不住追问，突然有了发现"),
    "upset": ("有点不安", "有些委屈，想说又犹豫", "忍住委屈，尾音微颤"),
    "sad": ("略显失落", "难过地慢下来，尾音低下去", "强忍着难过，停顿后轻轻说完"),
    "angry": ("略带不满", "生气但克制，重音压实", "压着怒气，一字一句说，别喊"),
}
_FAVORITE = {
    "playful": "先愣一下，随即带笑反问，像是被对方逗到了",
    "curious": "好奇地听，发现时眼前一亮，再自然放轻声音",
}


@dataclass(frozen=True)
class Take:
    prompt: str
    references: tuple[str, ...]
    temperature: float
    top_p: float


def _sample(mood, strength):
    # Interpolate through listening-test settings. Randomness alone does not
    # encode emotional strength, which also changes the spoken direction.
    if mood == "neutral":
        return 0.7, 0.7
    end = {
        "playful": ((0.6, 0.70, 0.70), (0.8, 0.85, 0.82), (1.0, 0.92, 0.86)),
        "curious": ((0.6, 0.85, 0.82), (0.9, 1.04, 0.94), (1.0, 1.04, 0.94)),
    }.get(
        mood,
        ((1.0, 0.87, 0.83) if mood in ("happy", "surprised") else (1.0, 0.78, 0.77),),
    )
    x, t, p = 0.0, 0.64, 0.66
    for y, u, q in end:
        if strength <= y:
            k = (strength - x) / (y - x)
            return round(t + k * (u - t), 4), round(p + k * (q - p), 4)
        x, t, p = y, u, q
    raise ValueError("invalid intensity")


def _cue(mood, strength):
    return _CUES[mood][int(strength >= 0.35) + int(strength >= 0.78)]


def choose(passage, arc=None, available=None):
    """One direction, one reference set and one streamed synthesis per turn."""
    first = passage.lines[0]
    prompt = passage.spoken
    mood, strength = first.emotion, first.intensity
    if arc:
        # The caller has validated the steps. Keep the original words intact.
        peak = max(arc, key=lambda row: row["intensity"])
        mood, strength = peak["emotion"], peak["intensity"]
        sequence = [_cue(step["emotion"], step["intensity"]) for step in arc]
        labels = ("先", "再") if len(sequence) == 2 else ("先", "接着", "最后")
        direction = "，".join(a + b for a, b in zip(labels, sequence, strict=True))
        if first != plan(
            first.text, first.emotion, first.intensity, conversational=True
        ):
            direction = first.direction.split("，")[0] + "，" + direction
        prompt = f"[{direction}]{first.text}"
    elif len(passage.lines) == 1 and not first.chuckle:
        direct = plan(
            first.text, mood, strength, conversational=first.energy is not None
        )
        if first == direct:
            if mood == "neutral":
                prompt = plan(first.text, conversational=True).spoken
            else:
                direction = _cue(mood, strength)
                if mood in _FAVORITE and 0.5 <= strength <= 0.9:
                    direction = _FAVORITE[mood]
                prompt = f"[{direction}]{first.delivery}"
    ref = _REFS.get(mood)
    if available is not None and ref not in available and mood in _LEGACY_HUSHED:
        ref = "hushed"
    refs = ("v3",)
    if ref and strength >= 0.25 and (available is None or ref in available):
        refs += (ref,)
    return Take(prompt, refs, *_sample(mood, strength))


def warmups(bank):
    rows = [
        ("neutral", "今天一起聊聊吧。"),
        ("playful", "等一下，你猜到了吗？"),
        ("curious", "看，那边有什么在动？"),
        ("happy", "我就知道你会来。"),
        ("surprised", "你已经猜到了吗？"),
        ("shy", "我有点不好意思。"),
        ("upset", "可我已经很努力了。"),
        ("sad", "今天就到这里吧。"),
        ("gentle", "慢慢来，别着急。"),
        ("focused", "我来核对一遍。"),
        ("angry", "这次真的不行。"),
    ]
    return [(m, t) for m, t in rows if m == "neutral" or _REFS[m] in bank]


def read_bank(root):
    """Read the private recipe directory used for the user's audition. No uploads."""
    root = Path(root)
    manifest = json.loads((root / "refs.json").read_text(encoding="utf-8"))
    refs = {}
    for key in _REQUIRED + tuple(k for k in _OPTIONAL if k in manifest):
        path = root / "refs" / (key + ".wav")
        meta = manifest.get(key, {})
        text = meta.get("text")
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 400:
            raise ValueError(f"invalid reference transcript: {key}")
        if path.stat().st_size > 4 * 1024 * 1024:
            raise ValueError(f"reference too large: {key}")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != meta.get("sha"):
            raise ValueError(f"reference checksum mismatch: {key}")
        with wave.open(io.BytesIO(raw)) as w:
            if (
                w.getnchannels() != 1
                or w.getsampwidth() != 2
                or w.getframerate() != 44100
                or not 0 < w.getnframes() <= 30 * 44100
                or len(w.readframes(w.getnframes())) != 2 * w.getnframes()
            ):
                raise ValueError(f"invalid voice reference: {key}")
        refs[key] = raw, text
    return refs


# libsamplerate, same continuous SRC_SINC_FASTEST conversion as the offline replay.
# libsamplerate buffers filter history. Resampling each packet separately loses it.
_Float = C.POINTER(C.c_float)
_Short = C.POINTER(C.c_short)


class _Data(C.Structure):
    _fields_ = [
        ("data_in", _Float),
        ("data_out", _Float),
        ("input_frames", C.c_long),
        ("output_frames", C.c_long),
        ("input_frames_used", C.c_long),
        ("output_frames_gen", C.c_long),
        ("end_of_input", C.c_int),
        ("src_ratio", C.c_double),
    ]


@lru_cache(maxsize=1)
def _library():
    name = ctypes.util.find_library("samplerate")
    if not name or sys.byteorder != "little":
        raise RuntimeError("L4 voice requires libsamplerate on a little-endian host")
    lib = C.CDLL(name)
    lib.src_new.argtypes = [C.c_int, C.c_int, C.POINTER(C.c_int)]
    lib.src_new.restype = C.c_void_p
    lib.src_delete.argtypes = [C.c_void_p]
    lib.src_delete.restype = C.c_void_p
    lib.src_process.argtypes = [C.c_void_p, C.POINTER(_Data)]
    lib.src_process.restype = C.c_int
    lib.src_short_to_float_array.argtypes = [_Short, _Float, C.c_int]
    lib.src_short_to_float_array.restype = None
    lib.src_float_to_short_array.argtypes = [_Float, _Short, C.c_int]
    lib.src_float_to_short_array.restype = None
    return lib


class Resampler:
    """One context per utterance, from mono s16le 44.1 kHz to mono s16le 24 kHz."""

    def __enter__(self):
        self.lib = _library()
        self.handle = self.lib.src_new(2, 1, C.byref(C.c_int()))
        if not self.handle:
            raise RuntimeError("L4 resampler unavailable")
        self.finished = False
        return self

    def __exit__(self, *exc):
        self.handle = self.lib.src_delete(self.handle)

    def __call__(self, data, *, final=False):
        if self.finished or not self.handle or len(data) % 2:
            raise ValueError("unexpected L4 PCM packet")
        n = len(data) // 2
        source = (C.c_float * n)()
        dest = (C.c_float * (n + 512))()
        self.lib.src_short_to_float_array(
            (C.c_short * n).from_buffer_copy(data), source, n
        )
        d = _Data(source, dest, n, len(dest), 0, 0, int(final), 24000 / 44100)
        if self.lib.src_process(self.handle, C.byref(d)) or d.input_frames_used != n:
            raise RuntimeError("L4 resampling failed")
        self.finished = final
        pcm = (C.c_short * d.output_frames_gen)()
        self.lib.src_float_to_short_array(dest, pcm, len(pcm))
        return bytes(pcm)


class L4Voice(DramaVoice):
    """A single dedicated pool. Load/register once, outside the playback loop."""

    def __init__(self, pool, bank):
        self.pool = pool
        self._warmed = {}
        self._lock = asyncio.Lock()
        self.bank = bank
        for key in _REQUIRED + tuple(k for k in _OPTIONAL if k in bank):
            self.pool.register_voice(key, *bank[key])

    async def prewarm(self):
        """Prime every ordered combination, discarding audio before admission."""
        async with self._lock:
            for mood, line in warmups(self.bank):
                if mood in self._warmed:
                    continue
                start = time.monotonic()
                first_ms = None
                async for _ in self.synthesize_stream(
                    line, mood, 0.6, conversational=True
                ):
                    if first_ms is None:
                        first_ms = (time.monotonic() - start) * 1000
                if first_ms is None:
                    raise ValueError("L4 produced no audio during warmup")
                self._warmed[mood] = {
                    "emotion": mood,
                    "first_ms": round(first_ms, 3),
                    "elapsed_ms": round((time.monotonic() - start) * 1000, 3),
                }
        return [dict(row) for row in self._warmed.values()]

    def synthesize_turn(self, task):
        arc = normalize_arc(task.get("voice_arc"))
        first = (
            arc[0]
            if arc
            else {
                "emotion": task.get("emotion", "neutral"),
                "intensity": task.get("intensity", 0.6),
            }
        )
        passage = plan_passage(
            [{"text": task["text"], **first}], previous=task.get("previous")
        )
        return self._packets(passage, None, 30, arc)

    async def _packets(self, passage, on_first, seconds, arc=None):
        take = choose(passage, arc, self.bank)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 42
        stopped = threading.Event()
        slots = threading.BoundedSemaphore(2)
        packets = asyncio.Queue()
        pcm = _StagePCM(on_first, seconds)

        def produce(data):
            if not data:
                return True
            while not stopped.is_set():
                if slots.acquire(timeout=0.05):
                    loop.call_soon_threadsafe(packets.put_nowait, bytes(data))
                    return True
            return False

        def generate():
            try:
                finish = self.pool.speak(
                    take.prompt,
                    produce,
                    references=take.references,
                    cancelled=stopped.is_set,
                    top_k=30,
                    seed=17,
                    temperature=take.temperature,
                    top_p=take.top_p,
                    max_frames=750,
                )
                # faster-drama3 0.1.0 returns Finish.EOS (0), LIMIT or CANCELLED.
                if finish != 0:
                    raise RuntimeError("incomplete L4 voice")
            except Exception:
                if not stopped.is_set():
                    raise
            finally:
                loop.call_soon_threadsafe(packets.put_nowait, None)

        with Resampler() as convert:
            worker = asyncio.create_task(asyncio.to_thread(generate))
            tail = b""
            try:
                while True:
                    async with asyncio.timeout_at(deadline):
                        part = await packets.get()
                    if part is None:
                        break
                    slots.release()
                    # Keep one sample, not one entire packet, for the final filter flush.
                    data = tail + part
                    tail = data[-2:]
                    for block in pcm.feed(convert(data[:-2])):
                        yield block
            finally:
                stopped.set()
                await worker
            for block in pcm.feed(convert(tail, final=True)):
                yield block
            pcm.finish()


@contextmanager
def open_l4(refs_dir):
    """Local opt-in only. This opens a model on the current worker, never a VM."""
    from faster_drama3 import cuda_pool

    bank = read_bank(refs_dir)
    _library()
    # The default 512 MiB host prefix LRU evicts early combinations while
    # warming the fine bank. Keep the GPU placement and legacy budget intact.
    cache_mib = 1536 if len(bank) > 5 else 512
    with cuda_pool(
        "drama-3",
        positions=1536,
        sessions=1,
        vram_mib=21300,
        compact_tower=True,
        cache_mib=cache_mib,
    ) as pool:
        yield L4Voice(pool, bank)
