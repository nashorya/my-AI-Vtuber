"""All L4 contracts exercise a CPU replay of PCM callbacks, no GPU or model."""

import asyncio
import ctypes.util
import hashlib
import io
import json
import math
import struct
import sys
import tempfile
import threading
import unittest
import wave
from contextlib import aclosing, nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from drama_voice import plan_passage
from tts_l4 import L4Voice, Resampler, choose, open_l4, read_bank
from voice_expression import GROUPS, normalize_arc


def samples(n=44100):
    return b"".join(struct.pack("<h", int(8200 * math.sin(i * 0.09))) for i in range(n))


class Routing(unittest.TestCase):
    def test_fine_bank_expands_host_cache_without_changing_gpu_budget(self):
        package = Mock()
        keys = ["v3", "playful", "hushed", "bright", "startled", "upset"]
        for n, expected in ((3, 512), (5, 512), (6, 1536)):
            bank = {key: (b"audio", "参考") for key in keys[:n]}
            package.cuda_pool.return_value = nullcontext(Mock())
            with (
                patch.dict(sys.modules, {"faster_drama3": package}),
                patch("tts_l4.read_bank", return_value=bank),
                patch("tts_l4._library"),
                open_l4("fixture"),
            ):
                options = package.cuda_pool.call_args.kwargs
                self.assertEqual(options["cache_mib"], expected)
                self.assertEqual(options["vram_mib"], 21300)

    def test_fine_references_and_partial_banks(self):
        legacy = {"v3", "playful", "hushed", "bright", "startled"}
        for mood in ("shy", "upset", "sad", "gentle", "focused", "angry"):
            key = "firm" if mood == "angry" else mood
            fallback = ("v3",) if mood in ("angry", "focused") else ("v3", "hushed")
            for text in ("你终于来了。", "明天我们再试试吧。"):
                line = {"text": text, "emotion": mood, "intensity": 0.25}
                passage = plan_passage([line])
                previous = choose(passage, available=legacy)
                current = choose(passage, available=legacy | {key})
                self.assertEqual(previous.references, fallback)
                self.assertEqual(current.references, ("v3", key))
                self.assertEqual(current.prompt, previous.prompt)
                self.assertEqual(current.temperature, previous.temperature)
                self.assertEqual(current.top_p, previous.top_p)
                line["intensity"] = 0.249
                self.assertEqual(choose(plan_passage([line])).references, ("v3",))

    def test_three_steps_still_use_one_emotion_reference(self):
        text = "你终于来了。我还以为你把我忘了呢。"
        passage = plan_passage([{"text": text, "emotion": "委屈", "intensity": 0.5}])
        for mood, key in (("委屈", "upset"), ("开心", "bright"), ("害羞", "shy")):
            arc = normalize_arc(
                [
                    {"emotion": step, "intensity": 0.8 if step == mood else 0.5}
                    for step in ("委屈", "开心", "害羞")
                ]
            )
            take = choose(passage, arc)
            self.assertEqual(take.references, ("v3", key))
            self.assertTrue(take.prompt.endswith(text))
            self.assertEqual(take.prompt.count("]"), 1)

    def test_favorite_families_and_unseen_text(self):
        examples = [
            ("neutral", 1, ("v3",), 0.70, 0.70),
            ("调皮", 0.6, ("v3", "playful"), 0.70, 0.70),
            ("playful", 0.8, ("v3", "playful"), 0.85, 0.82),
            ("好奇", 0.6, ("v3", "hushed"), 0.85, 0.82),
            ("curious", 0.9, ("v3", "hushed"), 1.04, 0.94),
        ]
        for mood, strength, refs, temp, mass in examples:
            for text in ("怎么可能呀？", "看，那里有一只毛毛虫。"):
                a = choose(
                    plan_passage(
                        [{"text": text, "emotion": mood, "intensity": strength}]
                    )
                )
                self.assertEqual(
                    (a.references, a.temperature, a.top_p), (refs, temp, mass)
                )
                self.assertTrue(a.prompt.endswith(text))
                self.assertNotIn("[轻笑一声]", a.prompt)

    def test_prior_context_zero_intensity_and_passage(self):
        p = {"text": "好呀。", "emotion": "调皮", "intensity": 0.8}
        stable = choose(plan_passage([p]))
        prior = {"gap_ms": 180, "emotion": "sad", "intensity": 0.9}
        transition = plan_passage([p], previous=prior)
        self.assertNotEqual(stable.prompt, choose(transition).prompt)
        self.assertEqual(choose(transition).prompt, transition.spoken)
        joined = plan_passage([p, {"text": "真的。", "emotion": "害羞"}])
        self.assertEqual(choose(joined).prompt, joined.spoken)
        p["intensity"] = 0
        self.assertEqual(choose(plan_passage([p])).references, ("v3",))

    def test_every_mood_keeps_words_and_changes_with_strength(self):
        def lookup(mood, intensity):
            return choose(
                plan_passage(
                    [{"text": "你来了。", "emotion": mood, "intensity": intensity}]
                )
            )

        neutral = lookup("neutral", 1.0)
        cues = set()
        for mood in GROUPS:
            self.assertEqual(lookup(mood, 0.0), neutral)
            low, mid, high = [lookup(mood, value) for value in (0.21, 0.55, 0.92)]
            if mood != "neutral":
                self.assertEqual(len({low.prompt, mid.prompt, high.prompt}), 3)
                self.assertNotEqual(lookup(mood, 0.41), lookup(mood, 0.49))
            for chosen in (low, mid, high):
                self.assertTrue(chosen.prompt.endswith("你来了。"))
                self.assertEqual(chosen.references[0], "v3")
                self.assertNotIn("轻笑一声", chosen.prompt)
            cues.add(mid.prompt)
        self.assertEqual(len(cues), len(GROUPS))

    def test_invalid_arcs_are_ignored_in_full(self):
        one = {"emotion": "害羞", "intensity": 0.65}
        for bad in (
            None,
            [],
            [one],
            [one] * 4,
            [one, "hello"],
            [one, dict(one, text="不应读出")],
            [one, dict(one, emotion="[开心]")],
            [one, dict(one, intensity=True)],
            [one, dict(one, intensity=float("nan"))],
        ):
            self.assertIsNone(normalize_arc(bad))

    def test_local_bank_rejects_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "refs").mkdir()
            raw = io.BytesIO()
            with wave.open(raw, "wb") as f:
                f.setparams((1, 2, 44100, 0, "NONE", ""))
                f.writeframes(samples(9000))
            data = raw.getvalue()
            meta = {}
            for name in ("v3", "playful", "hushed", "shy"):
                meta[name] = {"text": "测试", "sha": hashlib.sha256(data).hexdigest()}
                (root / "refs" / (name + ".wav")).write_bytes(data)
            (root / "refs.json").write_text(json.dumps(meta))
            self.assertEqual(set(read_bank(root)), set(meta))
            for name in ("v3", "shy"):
                path = root / "refs" / (name + ".wav")
                path.write_bytes(data + b"!")
                with self.assertRaises(ValueError):
                    read_bank(root)
                path.write_bytes(data)


class ReplayPool:
    def __init__(self, packets, gate=None, error=None, result=0):
        self.packets = packets
        self.result = result
        self.gate = gate
        self.error = error
        self.registered = []
        self.calls = []
        self.released = threading.Event()
        self.accepted = 0

    def register_voice(self, name, *_):
        self.registered.append(name)

    def speak(self, prompt, sink, *, cancelled, **kw):
        self.calls.append((prompt, kw))
        try:
            for i, packet in enumerate(self.packets):
                if i and self.gate is not None:
                    while not self.gate.wait(0.01):
                        if cancelled():
                            return
                if not sink(packet):
                    return
                self.accepted += 1
            if self.error:
                raise self.error
            return self.result
        finally:
            self.released.set()


BANK = {name: (b"fixture", "测试") for name in ("v3", "playful", "hushed")}


@unittest.skipUnless(
    ctypes.util.find_library("samplerate"), "libsamplerate not installed"
)
class Streaming(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = samples()
        cls.packets = [cls.raw[i : i + 4096] for i in range(0, len(cls.raw), 4096)]

    async def test_stream_matches_single_continuous_conversion_including_tail(self):
        pool = ReplayPool(self.packets)
        voice = L4Voice(pool, BANK)
        parts = [p async for p in voice.synthesize_stream("看见了吗？", "好奇", 0.9)]
        self.assertTrue(all(0 < len(p) <= 4096 and not len(p) % 2 for p in parts))
        pcm = b"".join(parts)
        self.assertAlmostEqual(len(pcm) / 2, 24000, delta=1)
        with Resampler() as convert:
            self.assertEqual(pcm, convert(self.raw, final=True))
        self.assertEqual(len(pool.calls), 1)
        self.assertEqual(pool.calls[0][1]["references"], ("v3", "hushed"))
        self.assertEqual(pool.calls[0][1]["seed"], 17)
        self.assertEqual(pool.calls[0][1]["top_k"], 30)
        self.assertEqual(pool.calls[0][1]["temperature"], 1.04)

    async def test_first_packet_arrives_without_waiting_for_second(self):
        pool = ReplayPool(self.packets, gate=threading.Event())
        voice = L4Voice(pool, BANK)
        async with aclosing(voice.synthesize_stream("你好。")) as stream:
            self.assertTrue(await asyncio.wait_for(anext(stream), 1.0))
            self.assertFalse(pool.released.is_set())
        self.assertTrue(pool.released.is_set())

    async def test_bounded_backlog_is_released_when_consumer_breaks(self):
        pool = ReplayPool(self.packets)
        voice = L4Voice(pool, BANK)
        async with asyncio.timeout(1):
            async with aclosing(voice.synthesize_stream("你好。")) as stream:
                self.assertTrue(await anext(stream))
                # The producer may enqueue at most two further native callbacks.
                while pool.accepted < 3:
                    await asyncio.sleep(0.002)
                self.assertEqual(pool.accepted, 3)
                self.assertFalse(pool.released.is_set())
        self.assertTrue(pool.released.is_set())

    async def test_cancel_before_first_packet(self):
        gate = threading.Event()
        pool = ReplayPool([b"", *self.packets], gate=gate)
        voice = L4Voice(pool, BANK)
        task = asyncio.create_task(voice.synthesize("你好。"))
        async with asyncio.timeout(1):
            while not pool.calls:
                await asyncio.sleep(0.002)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(pool.released.is_set())

    async def test_error_no_retry_and_no_partial_success(self):
        pool = ReplayPool(self.packets, error=RuntimeError("interrupted"))
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            await L4Voice(pool, BANK).synthesize("你好。")
        self.assertEqual(len(pool.calls), 1)

    async def test_incomplete_native_finish_never_marks_success(self):
        for result in (1, 2):
            pool = ReplayPool(self.packets, result=result)
            with self.assertRaisesRegex(RuntimeError, "incomplete"):
                await L4Voice(pool, BANK).synthesize("你好。")

    async def test_single_stream_for_a_directed_turn(self):
        pool = ReplayPool(self.packets)
        v = L4Voice(pool, BANK)
        task = {
            "text": "咦，真的是你呀。",
            "emotion": "neutral",
            "intensity": 0,
            "voice_arc": [
                {"emotion": "惊讶", "intensity": 0.51},
                {"emotion": "俏皮", "intensity": 0.8},
            ],
        }
        blocks = [part async for part in v.synthesize_turn(task)]
        self.assertGreater(len(blocks), 1)
        self.assertEqual(len(pool.calls), 1)
        prompt, kw = pool.calls[0]
        self.assertIn("先惊讶", prompt)
        self.assertIn("反问", prompt)
        self.assertEqual(prompt.split("]")[-1], task["text"])
        self.assertEqual(kw["references"], ("v3", "playful"))
        self.assertEqual(kw["temperature"], 0.85)

    async def test_extended_bank_warms_all_and_legacy_falls_back(self):
        pool = ReplayPool(self.packets)
        bank = dict(BANK, bright=BANK["v3"], startled=BANK["v3"])
        v = L4Voice(pool, bank)
        await v.prewarm()
        await v.prewarm()
        self.assertEqual(len(pool.calls), 5)
        self.assertEqual(
            {call[1]["references"] for call in pool.calls},
            {("v3",)} | {("v3", key) for key in bank if key != "v3"},
        )
        old = L4Voice(pool, BANK)
        await old.synthesize("我来啦。", "开心", 0.8)
        self.assertEqual(pool.calls[-1][1]["references"], ("v3",))

    async def test_fine_bank_warms_one_distinct_combo_per_mood(self):
        pool = ReplayPool(self.packets)
        names = [
            "bright",
            "startled",
            "shy",
            "sad",
            "upset",
            "focused",
            "gentle",
            "firm",
        ]
        bank = {**BANK, **{key: BANK["v3"] for key in names}}
        voice = L4Voice(pool, bank)
        timings = await voice.prewarm()
        self.assertEqual(await voice.prewarm(), timings)
        self.assertEqual({row["emotion"] for row in timings}, set(GROUPS))
        self.assertEqual(len(pool.calls), len(GROUPS))
        self.assertEqual(set(pool.registered), set(bank))
        self.assertEqual(
            {kw["references"] for _, kw in pool.calls},
            {("v3",)} | {("v3", key) for key in bank if key != "v3"},
        )

    async def test_prewarms_each_combination_once(self):
        pool = ReplayPool(self.packets)
        voice = L4Voice(pool, BANK)
        timings = await voice.prewarm()
        self.assertEqual(len(timings), 3)
        self.assertTrue(all(x["first_ms"] > 0 for x in timings))
        self.assertEqual(set(pool.registered), set(BANK))
        self.assertEqual(
            {c[1]["references"] for c in pool.calls},
            {("v3",), ("v3", "playful"), ("v3", "hushed")},
        )
        await voice.prewarm()
        self.assertEqual(len(pool.calls), 3)
