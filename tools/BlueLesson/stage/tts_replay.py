"""CPU-only replay of a private L4 benchmark. Does not import CUDA or print text."""

import argparse
import asyncio
import hashlib
import json
import math
import re
import statistics
import time
import wave
from pathlib import Path

from drama_voice import plan_passage
from tts_l4 import L4Voice, Resampler, choose


def check_choice(row):
    """Check the routing knobs against a selected trial, without keying on its text."""
    refs = tuple(row["reference_order"])
    temp = row["temperature"]
    mood, strength = {
        (("v3",), 0.7): ("neutral", 0.6),
        (("v3", "playful"), 0.7): ("playful", 0.6),
        (("v3", "playful"), 0.85): ("playful", 0.8),
        (("v3", "hushed"), 0.85): ("curious", 0.6),
        (("v3", "hushed"), 1.04): ("curious", 0.9),
    }[refs, temp]
    text = re.sub(r"^\[[^\]]+\]", "", row["prompt"])
    line = {"text": text, "emotion": mood, "intensity": strength}
    take = choose(plan_passage([line]))
    if (
        take.prompt != row["prompt"]
        or take.references != refs
        or take.temperature != temp
        or take.top_p != row["top_p"]
        or row["top_k"] != 30
        or row["seed"] != 17
    ):
        raise ValueError("the replay does not match the selected acting profile")
    return line


class CapturedPool:
    """Use original callback boundaries, but no waiting or timing of cloud inference."""

    def register_voice(self, name, *args):
        pass

    def speak(self, prompt, sink, **kwargs):
        self.before_pcm = time.perf_counter()
        for part in self.parts:
            if not sink(part):
                return 2
        return 0


def check_capture(wav_file, info):
    with wave.open(str(wav_file)) as handle:
        if (handle.getframerate(), handle.getnchannels(), handle.getsampwidth()) != (
            44100,
            1,
            2,
        ):
            raise ValueError("unexpected capture format")
        raw = handle.readframes(handle.getnframes())
    if hashlib.sha256(raw).hexdigest() != info["sha"]:
        raise ValueError("invalid capture checksum")
    offset = 0
    parts = []
    for _, size in info["arrival"]:
        if size <= 0 or size % 2:
            raise ValueError("invalid packet size")
        parts.append(raw[offset : offset + size])
        offset += size
    if offset != len(raw) or not parts:
        raise ValueError("incomplete capture")
    with Resampler() as convert:
        expected = convert(raw, final=True)
    return parts, expected


def stats(values):
    ordered = sorted(values)
    return {
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": round(ordered[math.ceil(len(ordered) * 0.95) - 1], 3),
        "max_ms": round(max(values), 3),
    }


async def run(root, favorites):
    # Accept the raw L4 folder or the unpacked private audition ZIP.
    files = root / "wav" if (root / "wav").is_dir() else root
    logs = root / "timing" if (root / "timing").is_dir() else root
    wanted = {}
    if favorites:
        wanted = {
            r["id"]: r
            for r in json.loads(favorites.read_text(encoding="utf-8"))["selection"]
        }
    fake = CapturedPool()
    voice = L4Voice(fake, {key: () for key in ("v3", "playful", "hushed")})
    first, bridge = [], []
    total_out = 0
    seen = set()
    for path in sorted(files.glob("*.wav")):
        if path.stem == "ref-star":
            continue
        info = json.loads((logs / (path.stem + ".json")).read_text(encoding="utf-8"))
        fake.parts, expected = check_capture(path, info)
        chosen = wanted.get(path.stem)
        if chosen:
            if (
                chosen["prompt"] != info["prompt"]
                or chosen["reference_order"] != info["refs"]
            ):
                raise ValueError("selection and audio differ")
            line = check_choice(chosen)
        else:
            line = {"text": "测试。"}
        out = bytearray()
        started = time.perf_counter()
        async for block in voice.synthesize_stream(**line, conversational=True):
            if not out:
                now = time.perf_counter()
                first.append(1000 * (now - started))
                bridge.append(1000 * (now - fake.before_pcm))
            out.extend(block)
        if out != expected:
            raise ValueError(
                "packetized conversion differed from continuous conversion"
            )
        total_out += len(out) // 2
        seen.add(path.stem)
    if not first or wanted.keys() - seen:
        raise ValueError("missing captures")
    return {
        "captures": len(seen),
        "favorites_checked": len(wanted),
        "identical_single_pass": True,
        "samples_24k": total_out,
        "request_to_first_packet_cpu_only": stats(first),
        "source_callback_to_first_packet_cpu_only": stats(bridge),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path)
    parser.add_argument("--favorites", type=Path)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(run(args.captures, args.favorites)), indent=2))
