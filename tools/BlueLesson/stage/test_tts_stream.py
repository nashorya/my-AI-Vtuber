"""Offline contract tests. No real speech API, credentials or cloud instance."""

import asyncio
import unittest
from contextlib import aclosing
from unittest.mock import Mock

from drama_voice import DramaVoice
from test_moss_voice import Response


class Segments(Response):
    def __init__(self, *parts):
        super().__init__(b"")
        self.parts = parts
        self.closed = False
        self.sent = 0

    async def aiter_bytes(self):
        for part in self.parts:
            self.sent += 1
            if isinstance(part, Exception):
                raise part
            yield part

    async def __aexit__(self, *args):
        self.closed = True


class StreamContract(unittest.IsolatedAsyncioTestCase):
    async def test_returns_data_before_download_ends_and_closes_early(self):
        response = Segments(b"", b"1", b"23456", b"xy" * 4000)
        voice = DramaVoice(response, "test", "private")
        first = Mock()
        async with aclosing(
            voice.synthesize_stream("你好。", on_first=first)
        ) as stream:
            self.assertEqual(await anext(stream), b"123456")
            self.assertEqual(response.sent, 3)
            self.assertFalse(response.closed)
            first.assert_called_once_with()
        self.assertTrue(response.closed)
        self.assertEqual(len(response.requests), 1)

    async def test_no_packet_loses_samples_across_odd_http_reads(self):
        parts = [b"ab", b"cde", b"f", b"", b"gh" * 9400, b"ij"]
        response = Segments(*parts)
        voice = DramaVoice(response, "test", "private")
        first = Mock()
        blocks = [b async for b in voice.synthesize_stream("你好。", on_first=first)]
        self.assertTrue(all(0 < len(b) <= 4096 and len(b) % 2 == 0 for b in blocks))
        first.assert_called_once_with()
        self.assertEqual(b"".join(blocks), b"".join(parts))
        self.assertEqual(await voice.synthesize("你好。"), b"".join(parts))
        self.assertEqual(len(response.requests), 2)

    async def test_passage_stream_is_one_request(self):
        response = Segments(b"ab" * 2048, b"cd" * 1024)
        voice = DramaVoice(response, "test", "private")
        lines = [{"text": "你好。"}, {"text": "刚才那只兔子跑去哪里了？"}]
        result = [b async for b in voice.synthesize_passage_stream(lines)]
        self.assertEqual(result, list(response.parts))
        self.assertEqual(len(response.requests), 1)
        self.assertIn("兔子", response.requests[0][1]["json"]["text"])

    async def test_error_after_start_never_retries(self):
        response = Segments(b"ab" * 2048, RuntimeError("interrupted"))
        voice = DramaVoice(response, "test", "private")
        stream = voice.synthesize_stream("你好。")
        self.assertEqual(len(await anext(stream)), 4096)
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            await anext(stream)
        self.assertEqual(len(response.requests), 1)
        self.assertTrue(response.closed)

    async def test_header_rejected_before_first_audio(self):
        response = Segments(b"R", b"I", b"FF", b"ab" * 4000)
        first = Mock()
        with self.assertRaises(ValueError):
            await anext(
                DramaVoice(response, "test", "ref").synthesize_stream(
                    "你好。", on_first=first
                )
            )
        first.assert_not_called()
        self.assertTrue(response.closed)

    async def test_cancel_while_receiving(self):
        started = asyncio.Event()

        class Waiting(Segments):
            async def aiter_bytes(self):
                started.set()
                await asyncio.Event().wait()
                yield b""

        response = Waiting()
        task = asyncio.create_task(
            DramaVoice(response, "test", "ref").synthesize("再试一遍。")
        )
        await asyncio.wait_for(started.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(response.closed)
