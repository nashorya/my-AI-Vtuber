import unittest

from drama_voice import plan


class DramaPlanTests(unittest.TestCase):
    def test_plain_baseline(self):
        text = "你这么一说，我倒是想起来了。"
        self.assertEqual(plan(text, "开心", 0).spoken, text)
        self.assertEqual(plan(text, "neutral", 1).spoken, text)
        self.assertEqual(plan(text, "happy", 0.7), plan(text, "开心", 0.7))
        self.assertNotEqual(
            plan(text, "happy", 0.2).spoken, plan(text, "happy", 0.9).spoken
        )

    def test_library_and_strength(self):
        import json
        from pathlib import Path

        from drama_voice import DIRECTIONS
        from voice_expression import GROUPS

        moods = json.loads(
            (Path(__file__).resolve().parents[1] / "blue36.json").read_text()
        )["emotions"]
        self.assertEqual(len(moods), 36)
        for _, mood, *_ in moods:
            self.assertTrue(plan("好呀。", mood, 0.7).direction)
        self.assertEqual(set(DIRECTIONS), set(GROUPS) - {"neutral"})
        for mood, labels in DIRECTIONS.items():
            for i, strength in enumerate([0.25, 0.5, 0.85, 1]):
                result = plan("好呀。", mood, strength)
                self.assertEqual(result.direction, labels[i])
                self.assertEqual(result.text, "好呀。")
                self.assertEqual(result.spoken, "[" + labels[i] + "]好呀。")
            self.assertEqual(plan("好呀。", mood, 0).spoken, "好呀。")

    def test_no_user_directions(self):
        for text in (
            "",
            "[笑]你好",
            "a\nb",
            "<shout>你好",
            "好" * 101,
            "https://example.org",
        ):
            with self.assertRaises(ValueError):
                plan(text)
        for val in (True, -1, 1.01, float("nan"), "1"):
            with self.assertRaises(ValueError):
                plan("你好", "开心", val)
        with self.assertRaises(ValueError):
            plan("你好", "开心]快说")

    def test_explicit_opt_in(self):
        from types import SimpleNamespace

        from voice_expression import voice_fields

        decision = {
            "take": "42",
            "weight": 0.75,
            "emotion": "生气",
            "intensity": 1,
            "direction": "喊出来",
        }
        library = {"42": {"emotion": "温柔", "intensity": 80}}
        for info in (
            {},
            {"voice": "drama-3"},
            {"voice": "drama-3", "directed": False},
            {"voice": "other", "directed": True},
        ):
            self.assertEqual(
                voice_fields(SimpleNamespace(info=info), decision, library), {}
            )
        live = SimpleNamespace(info={"voice": "drama-3", "directed": True})
        self.assertEqual(
            voice_fields(live, decision, library), {"emotion": "温柔", "intensity": 0.6}
        )


class DramaAudioTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_call(self):
        from unittest.mock import Mock

        from drama_voice import DramaVoice
        from test_moss_voice import Response

        class PCM(Response):
            async def aiter_bytes(self):
                yield b""
                async for chunk in super().aiter_bytes():
                    yield chunk

        r = PCM(b"ab" * 6000)
        first = Mock()
        voice = DramaVoice(r, "key", "fixed")
        out = await voice.synthesize("你好。", "开心", 0.8, on_first=first)
        first.assert_called_once_with()
        self.assertEqual(out, r.body)
        self.assertEqual(len(r.requests), 1)
        args, kw = r.requests[0]
        self.assertEqual(args, ("POST", "https://api.fish.audio/v1/tts"))
        self.assertFalse(kw["follow_redirects"])
        self.assertEqual(kw["headers"]["model"], "drama-3")
        self.assertEqual(
            kw["json"],
            {
                "text": plan("你好。", "开心", 0.8).spoken,
                "reference_id": "fixed",
                "sample_rate": 24000,
                "format": "pcm",
                "latency": "balanced",
            },
        )
        await voice.synthesize("早上好。")
        self.assertEqual(r.requests[1][1]["json"]["text"], "早上好。")
        self.assertEqual(r.requests[1][1]["json"]["reference_id"], "fixed")

    async def test_errors_no_automatic_retry(self):
        from drama_voice import DramaVoice
        from test_moss_voice import Response

        for body in (
            bytes(6002),
            b"a" * 7777,
            b"b" * 1440002,
            b"RIFF" + b"a" * 7000,
            b"abc",
        ):
            r = Response(body)
            with self.assertRaises(ValueError):
                await DramaVoice(r, "k", "ref").synthesize("你好。")
            self.assertEqual(len(r.requests), 1)
        r = Response(b"12" * 4000)
        r.headers["content-type"] = "application/json"
        with self.assertRaises(ValueError):
            await DramaVoice(r, "k", "ref").synthesize("你好。")
        with self.assertRaises(ValueError):
            DramaVoice(r, "k", " ")

        class Rejected(Response):
            def raise_for_status(self):
                raise RuntimeError("429")

        r = Rejected(b"")
        with self.assertRaisesRegex(RuntimeError, "429"):
            await DramaVoice(r, "k", "ref").synthesize("你好。")
        self.assertEqual(len(r.requests), 1)


class ConversationTests(unittest.TestCase):
    def test_zero_strength_is_the_everyday_voice(self):
        from drama_voice import BASE_ENERGY, CONVERSATION
        from voice_expression import GROUPS

        self.assertEqual(BASE_ENERGY, 70)
        self.assertEqual(CONVERSATION.keys(), GROUPS.keys())
        plain = plan("你好。", conversational=True)
        self.assertEqual(plain.energy, 70)
        self.assertNotEqual(plain.spoken, plain.text)
        for mood in GROUPS:
            self.assertEqual(plan("你好。", mood, 0, conversational=True), plain)

    def test_offsets_keep_mood_separate_from_energy(self):
        from drama_voice import CONVERSATION

        for mood, (offset, _) in CONVERSATION.items():
            for level in (0.1, 0.4, 0.7, 1):
                p = plan("好呀。", mood, level, conversational=True)
                self.assertEqual(p.energy, 70 + round(offset * level))
                self.assertNotIn("笑", p.spoken)
                self.assertFalse(p.chuckle)
        self.assertEqual(plan("好呀。", "开心", 0.8, conversational=True).energy, 78)
        shy = plan("好呀。", "害羞", 0.7, conversational=True)
        self.assertLess(shy.energy, 70)
        self.assertIn("迟疑", shy.direction)
        self.assertIn("越说越轻", shy.direction)

    def test_shy_delivery_keeps_the_display_text(self):
        line = "被你发现了！"
        shy = plan(line, "害羞", 0.7, conversational=True)
        self.assertEqual(shy.text, line)
        self.assertTrue(shy.spoken.endswith("被你发现了。"))
        self.assertTrue(plan(line, "开心", conversational=True).spoken.endswith(line))
        self.assertTrue(plan(line, "害羞").spoken.endswith(line))

    def test_an_intentional_chuckle_is_local_to_one_line(self):
        for mood in ("调皮", "开心"):
            base = plan("猜呀。", mood, 0.75, conversational=True)
            laugh = plan("猜呀。", mood, 0.75, conversational=True, chuckle=True)
            self.assertEqual(laugh.spoken, "[轻笑一声]" + base.spoken)
            self.assertEqual(laugh.energy, base.energy)
            self.assertEqual(plan("猜呀。", mood, 0.75, conversational=True), base)
        for options in (
            {"emotion": "难过", "conversational": True, "chuckle": True},
            {"emotion": "开心", "conversational": True, "chuckle": "false"},
            {
                "emotion": "开心",
                "conversational": True,
                "intensity": 0,
                "chuckle": True,
            },
            {"emotion": "开心", "chuckle": True},
            {"conversational": "false"},
        ):
            with self.assertRaises(ValueError):
                plan("你好。", **options)
        with self.assertRaises(ValueError):
            plan("[大笑]你好。", conversational=True)


class ConversationAudioTests(unittest.IsolatedAsyncioTestCase):
    async def test_conversation_request(self):
        from drama_voice import DramaVoice
        from test_moss_voice import Response

        r = Response(b"ab" * 6000)
        voice = DramaVoice(r, "key", "fixed")
        for chuckle in (True, False):
            opts = {
                "emotion": "开心",
                "intensity": 0.78,
                "conversational": True,
                "chuckle": chuckle,
            }
            await voice.synthesize("回家啦。", **opts)
            body = r.requests[-1][1]["json"]
            self.assertEqual(body["text"], plan("回家啦。", **opts).spoken)
            self.assertEqual(body["reference_id"], "fixed")
            self.assertEqual(body["text"].count("轻笑一声"), int(chuckle))
            self.assertNotIn("energy", body)
        self.assertEqual(len(r.requests), 2)


class PassageTests(unittest.TestCase):
    def test_natural_turn_preserves_text_and_boundaries(self):
        from drama_voice import plan_passage

        lines = [
            {"text": "我想起来了。", "emotion": "开心", "intensity": 0.78},
            {"text": "我忘记画脸了！", "emotion": "害羞", "intensity": 0.61},
        ]
        p = plan_passage(lines)
        self.assertEqual([q.text for q in p.lines], [q["text"] for q in lines])
        self.assertEqual([q.energy for q in p.lines], [78, 63])
        self.assertIn("我想起来了……", p.spoken)
        self.assertTrue(p.spoken.endswith("我忘记画脸了。"))
        self.assertNotIn("笑", p.spoken)
        self.assertEqual(plan_passage(lines[:1]).spoken, p.lines[0].spoken)

    def test_one_baseline_for_the_turn(self):
        from drama_voice import plan_passage

        mood = {"emotion": "开心", "intensity": 0.78}
        p = plan_passage(
            [{"text": "小猫醒啦", **mood}, {"text": "看它的爪子。", **mood}]
        )
        self.assertEqual(p.spoken.count("["), 2)
        self.assertIn("小猫醒啦，看它的爪子。", p.spoken)
        self.assertNotIn("笑", p.spoken)

    def test_chuckle_is_explicit(self):
        from drama_voice import plan_passage

        line = {"text": "我成猫窝了。", "emotion": "调皮", "chuckle": True}
        self.assertEqual(
            plan_passage([{"text": "你看。"}, line]).spoken.count("[轻笑一声]"), 1
        )
        with self.assertRaises(ValueError):
            plan_passage([line, line])

    def test_invalid_or_oversize_passage(self):
        from drama_voice import plan_passage

        for rows in (
            [],
            None,
            "你好",
            [{"text": "嗯。"}] * 7,
            [{"text": "嗯" * 61}] * 2,
            [{"text": "好。"}, {}],
            [{"text": "[轻笑]好"}],
            [{"text": "好", "direction": "[大喊]"}],
            [{"text": "好"}, {"text": "再见", "chuckle": True}],
        ):
            with self.assertRaises(ValueError):
                plan_passage(rows)


class PassageAudioTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_request_per_passage(self):
        from unittest.mock import Mock

        from drama_voice import DramaVoice, plan_passage
        from test_moss_voice import Response

        lines = [{"text": "先听我说。"}, {"text": "我想起来了。", "emotion": "开心"}]
        r = Response(b"ab" * 6000)
        v = DramaVoice(r, "key", "fixed")
        first = Mock()
        data = await v.synthesize_passage(lines, on_first=first)
        self.assertEqual(data, r.body)
        first.assert_called_once_with()
        self.assertEqual(len(r.requests), 1)
        request = r.requests[0][1]
        self.assertEqual(request["headers"]["model"], "drama-3")
        self.assertEqual(request["json"]["text"], plan_passage(lines).spoken)
        self.assertEqual(request["json"]["reference_id"], "fixed")
        with self.assertRaises(ValueError):
            await v.synthesize_passage([*lines, {"text": "[笑]"}])
        self.assertEqual(len(r.requests), 1)


class ShiftTests(unittest.TestCase):
    def test_recovery_to_neutral_does_not_replace_words(self):
        from drama_voice import plan_passage

        lines = [
            {"text": "我把伞给你。", "emotion": "gentle", "intensity": 0.7},
            {"text": "回家吧。"},
        ]
        p = plan_passage(lines)
        self.assertIn("接着轻声说", p.spoken)
        self.assertEqual(p.lines[-1].energy, 70)
        self.assertTrue(p.spoken.endswith("回家吧。"))

    def test_short_answer_does_not_hold_for_a_second_turn(self):
        from drama_voice import plan_passage

        self.assertIn(
            "后半句",
            plan_passage(
                [
                    {"text": "想起来了。", "emotion": "happy", "intensity": 0.8},
                    {"text": "我漏了。", "emotion": "shy", "intensity": 0.7},
                ]
            ).spoken,
        )
        self.assertNotIn(
            "后半句",
            plan_passage(
                [{"text": "想起来了。", "emotion": "happy", "intensity": 0.8}]
            ).spoken,
        )

    def test_mild_emotion_uses_baseline(self):
        from drama_voice import plan_passage

        passage = plan_passage(
            [
                {"text": "你猜。", "emotion": "angry", "intensity": 0.01},
                {"text": "怎么了？", "emotion": "upset", "intensity": 0.1},
            ]
        )
        self.assertEqual(passage.spoken.count("["), 1)
