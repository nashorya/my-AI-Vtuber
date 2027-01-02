import unittest

from moss_voice import VoiceBank, plan


class TestPlan(unittest.TestCase):
    def test_stable(self):
        bank = VoiceBank("base", happy="laugh", soft="quiet", shy="blush")
        self.assertEqual(plan("你来啦。", "开心", 0.75, bank=bank).voice_id, "laugh")
        self.assertEqual(plan("我到了。", "happy", 0.75, bank=bank).voice_id, "laugh")
        self.assertEqual(
            plan("我到了。", "happy", 0, bank=bank), plan("我到了。", bank=bank)
        )

    def test_no_per_line_markup(self):
        import json
        import re
        from pathlib import Path

        from moss_voice import STYLES

        bank = VoiceBank("original")
        lines = [
            "你看那只鸟，飞回来了。",
            "开播了吗？第一轮猜什么？",
            "一杯牛奶要三块五。",
            "刚走了3.14公里，再往前走一会儿。",
            "我猜是“十一”，对吗？",
        ]
        moods = json.loads(
            (Path(__file__).resolve().parents[1] / "blue36.json").read_text()
        )["emotions"]
        self.assertEqual(len(moods), 36)
        for _, mood, *_ in moods:
            self.assertEqual(plan("请看。", mood, 0.8, bank=bank).intensity, 0.8)
        for emotion in [m[1] for m in moods] + list(STYLES):
            for line in lines:
                p = plan(line, emotion, 0.81, bank=bank)
                self.assertEqual(p.voice_id, "original")
                self.assertEqual(p.text, line)
                self.assertEqual(
                    set(p.request()), {"input", "voice_id", "language", "model"}
                )
                self.assertEqual(
                    re.findall(r"\w+", line),
                    re.findall(r"\w+", re.sub(r"\[pause .*?\]", "", p.spoken)),
                )
                if line.endswith("？"):
                    self.assertTrue(p.spoken.endswith("？"))
                self.assertLessEqual(p.spoken.count("[pause "), 2)

    def test_controls(self):
        bank = VoiceBank("voice", happy="up")
        self.assertEqual(plan("好的。", "愉快", 0.2, bank=bank).slot, "base")
        self.assertEqual(plan("好的。", "愉快", 0.8, bank=bank).slot, "happy")
        self.assertEqual(plan("好的。", "shy", 0.8, bank=bank).slot, "base")
        self.assertNotEqual(
            plan("好的。", "shy", 0.8, bank=bank).filters,
            plan("好的。", "shy", 0.7, bank=bank).filters,
        )
        for v in (-1, None, True, 1.15, float("nan"), float("inf"), "0.6"):
            with self.assertRaises(ValueError):
                plan("好。", "gentle", v, bank=bank)
        for v in (
            "",
            "[pause 8.0s]换一条",
            "abc\nx",
            "a" * 101,
            "(…)",
            "https://a.b",
            "<whisper>哈",
        ):
            with self.assertRaises(ValueError):
                plan(v, bank=bank)
        with self.assertRaises(ValueError):
            plan("你好", "other", bank=bank)
        with self.assertRaises(ValueError):
            VoiceBank("")

    def test_no_overrides_from_model(self):
        from types import SimpleNamespace

        from moss_voice import MODEL, voice_fields

        library = {"08-80": {"emotion": "惊喜", "intensity": 80}}
        choice = {
            "take": "08-80",
            "weight": 0.75,
            "emotion": "生气",
            "voice_id": "other",
            "intensity": 1,
        }
        self.assertEqual(
            voice_fields(SimpleNamespace(info={"voice": MODEL}), choice, library),
            {"emotion": "惊喜", "intensity": 0.6},
        )
        self.assertEqual(
            voice_fields(SimpleNamespace(info={"voice": "drama-3"}), choice, library),
            {},
        )

    def test_ssh_helper(self):
        import os
        import shlex
        import subprocess
        import sys
        from unittest.mock import patch

        import stage_link

        with (
            patch.dict(
                os.environ,
                {
                    "BLUE_SSH": "ssh -T -o BatchMode=yes stage",
                    "MOSS_API_KEY": "not_in_the_arguments",
                },
            ),
            patch.object(
                stage_link.StageLink, "_connect", lambda x: setattr(x, "info", {})
            ),
        ):
            link = stage_link.StageLink()
            cmd = subprocess.list2cmdline(link.command)
            self.assertLess(len(cmd), 32767)
            self.assertNotIn("not_in_the_arguments", cmd)
            runner = shlex.split(link.command[-1])[-1]
            compile(runner, "worker", "exec")
        with patch.dict(sys.modules):
            exec(stage_link._embedded_module("moss_voice"), {})  # noqa: S102 - execute only the bundled, local helper under test
            mod = sys.modules["moss_voice"]
            self.assertEqual(
                mod.plan("再见。", bank=mod.VoiceBank("configured")).request()[
                    "voice_id"
                ],
                "configured",
            )


class Response:
    def __init__(self, body):
        self.body = body
        self.headers = {
            "content-type": "audio/pcm",
            "x-bit-depth": "16",
            "x-sample-rate": "48000",
            "x-channels": "2",
        }
        self.requests = []

    def stream(self, *args, **kwargs):
        self.requests.append((args, kwargs))
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    def raise_for_status(self):
        pass

    async def aiter_bytes(self):
        yield self.body[:117]
        yield self.body[117:]


class TestAudio(unittest.IsolatedAsyncioTestCase):
    async def test_format_and_roundtrip(self):
        import math
        import struct

        from moss_voice import MossVoice
        from speech_wire import pack_voice, receive_voice

        samples = b"".join(
            struct.pack("<h", int(8000 * math.sin(i * 0.05))) * 2 for i in range(24000)
        )
        r = Response(samples)
        engine = MossVoice(r, "fake", VoiceBank("base"))
        pcm = await engine.synthesize("换一句新台词。", "happy", 0.8)
        self.assertEqual(len(r.requests), 1)
        self.assertEqual(r.requests[0][1]["json"]["voice_id"], "base")
        self.assertFalse(r.requests[0][1]["follow_redirects"])
        self.assertNotIn("emotion", r.requests[0][1]["json"])
        self.assertTrue(21500 < len(pcm) < 28200)
        self.assertTrue(any(pcm))
        for codec in ("pcm", "opus"):
            out, _ = receive_voice(pack_voice(pcm, codec), codec)
            self.assertEqual(len(out), len(pcm))

    async def test_fail_once(self):
        from moss_voice import MossVoice

        for body in (b"", b"x", bytes(5760004)):
            r = Response(body)
            with self.assertRaises(ValueError):
                await MossVoice(r, "k", VoiceBank("test")).synthesize("你好。")
            self.assertEqual(len(r.requests), 1)
        r = Response(b"ABCD")
        r.headers["content-type"] = "application/json"
        with self.assertRaises(ValueError):
            await MossVoice(r, "k", VoiceBank("test")).synthesize("你好。")
        self.assertEqual(len(r.requests), 1)
        with self.assertRaises(ValueError):
            MossVoice(r, "", VoiceBank("test"))
