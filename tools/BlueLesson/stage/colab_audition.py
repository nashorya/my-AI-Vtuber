"""Metered end-to-end L4 smoke test through the studio adapter. No broadcast."""

import argparse
import json
import os
import time
import wave
from pathlib import Path

from colab_voice import ColabVoice
from stream_playout import StreamLine
from voice_expression import GROUPS

LINES = (
    ("neutral", 0.55, "我刚把画板摆好了。等你们坐好，我们就开始吧。"),
    ("playful", 0.68, "等一下，我连耳朵都没画呢，你们怎么知道是兔子呀？"),
    ("curious", 0.65, "你看，树枝又动了一下。嘘，小鸟好像睡着了。"),
)


def emotion_examples():
    """Controlled tests. None of these words determine production routing."""
    base = "你终于来了。我还以为你把我忘了呢。"
    rabbit = "等一下，我好像忘了给兔子画脸。你们居然就这么猜出来了？"
    bird = "刚才窗边好像有什么东西在响。哎，它嘴里还叼了一小根树枝！好，我往后退一点，咱们就站这儿看。"

    def case(name, text, mood, level, *path):
        req = {
            "op": "voice",
            "text": text,
            "emotion": mood,
            "intensity": level,
            "stream": 2,
        }
        if path:
            req["voice_arc"] = [{"emotion": m, "intensity": s} for m, s in path]
        return name, req

    cases = [
        *(case(m, base, m, 0.72 if m != "neutral" else 0.0) for m in GROUPS),
        case("rabbit-s1", rabbit, "playful", 0.8),
        case("bird-o1", bird, "curious", 0.9),
        case(
            "rabbit-arc", rabbit, "playful", 0.8, ("surprised", 0.54), ("playful", 0.80)
        ),
        case(
            "bird-arc",
            bird,
            "curious",
            0.9,
            ("curious", 0.53),
            ("happy", 0.74),
            ("gentle", 0.67),
        ),
        case(
            "base-arc",
            base,
            "happy",
            0.78,
            ("upset", 0.55),
            ("happy", 0.78),
            ("shy", 0.56),
        ),
        *(
            case(f"{m}-{n}", base, m, v)
            for m in ("playful", "shy", "angry", "curious", "sad", "happy")
            for n, v in [("low", 0.22), ("high", 0.95)]
        ),
        case(
            "new-arc",
            "等一下，我连耳朵都没画呢，你们怎么知道是兔子呀？",
            "playful",
            0.8,
            ("surprised", 0.54),
            ("playful", 0.80),
        ),
        case(
            "new-bird",
            "你看，树枝又动了一下。嘘，小鸟好像睡着了。",
            "curious",
            0.9,
            ("curious", 0.73),
            ("gentle", 0.88),
        ),
    ]
    return cases


def audition(out, command, *, emotions=False):
    examples = (
        emotion_examples()
        if emotions
        else [
            (
                mood,
                {
                    "op": "voice",
                    "text": words,
                    "emotion": mood,
                    "intensity": intensity,
                    "stream": 2,
                },
            )
            for mood, intensity, words in LINES
        ]
    )
    backend = ColabVoice(
        command, 240 if emotions else 120, out / "lease.jsonl", lambda: False
    )
    out.mkdir(mode=0o700, exist_ok=False)
    try:
        backend.start()
        for name, task in examples:
            line = StreamLine()
            packets = 0

            def accept(chunk, line=line):
                nonlocal packets
                packets += 1
                line.accept(chunk)

            ack = backend.request(task, accept)
            line.finish(ack)
            if not line.complete or line.first is None or packets < 2:
                raise ValueError("expected a non-silent stream")
            result = dict(
                at=time.time(),
                mood=task["emotion"],
                model_first_s=ack["first_pcm"],
                model_finish_s=ack["dt"],
                packets=packets,
                duration_s=ack["samples"] / 24000,
                **line.info,
            )
            if emotions:
                result.update(id=name, request=task)
            with wave.open(str(out / (name + ".wav")), "wb") as wf:
                wf.setparams((1, 2, 24000, 0, "NONE", ""))
                wf.writeframes(bytes(line.data))
            with (out / "metrics.jsonl").open("a", encoding="utf8") as f:
                print(json.dumps(result), file=f)
            print(json.dumps(result), flush=True)
    finally:
        backend.close()
    if not backend.released:
        raise RuntimeError("release not verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New private directory")
    parser.add_argument(
        "--emotions",
        action="store_true",
        help="30 metered lines with fixed text, strengths and transitions",
    )
    args = parser.parse_args()
    os.umask(0o077)
    audition(
        args.output,
        json.loads(os.environ["BLUE_COLAB_COMMAND"]),
        emotions=args.emotions,
    )
