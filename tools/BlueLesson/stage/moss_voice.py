"""小双的情绪语音适配器。音色 ID 只由服务器配置，表演端只给文字、情绪和强度。"""

import asyncio
import os
import re
from dataclasses import dataclass, field

from voice_expression import MOSS_MODEL as MODEL
from voice_expression import performance, validate_line, voice_fields

__all__ = [
    "MODEL",
    "MossVoice",
    "Plan",
    "VoiceBank",
    "performance",
    "plan",
    "voice_fields",
]

ENDPOINT = "https://api.moss.cn/v1/audio/speech"


# 这些是预设的语速、暖度、清晰度和分句停顿目标，不是 MOSS 原生控制字段。
# 0 强度回到 V3 悠闲底色。多个情绪共用同一参考音，避免每个表情都换人。
@dataclass(frozen=True)
class Style:
    slot: str
    tempo: float
    warmth: float
    presence: float
    pause: float
    ending: str = ""


STYLES = {
    "neutral": Style("base", 0.90, 0, 0, 0.2),
    "focused": Style("base", 0.94, 0.2, 0.6, 0.14),
    "gentle": Style(
        "soft",
        0.86,
        1.2,
        -1.4,
        0.4,
    ),
    "happy": Style("happy", 1.01, -0.3, 1.6, 0.12, "！"),
    "playful": Style("happy", 0.95, 0.5, 0.7, 0.3, "！"),
    "shy": Style("shy", 0.88, 0.6, -0.4, 0.4, "……"),
    "surprised": Style("happy", 0.99, -0.5, 1.3, 0.25, "！"),
    "curious": Style("base", 0.94, 0, 0.5, 0.21),
    "upset": Style("base", 0.89, 0.55, -0.4, 0.3),
    "sad": Style("soft", 0.84, 1.1, -1.7, 0.42, "……"),
    "angry": Style("base", 0.98, 0.7, 1.6, 0.11, "！"),
}


@dataclass(frozen=True)
class VoiceBank:
    base: str = field(repr=False)
    soft: str = field(default="", repr=False)
    happy: str = field(default="", repr=False)
    shy: str = field(default="", repr=False)

    def __post_init__(self):
        if not self.base.strip():
            raise ValueError("MOSS_VOICE_ID is required")

    @classmethod
    def from_env(cls):
        return cls(
            *(
                os.getenv("MOSS_VOICE_ID" + suffix, "").strip()
                for suffix in ("", "_SOFT", "_HAPPY", "_SHY")
            )
        )


@dataclass(frozen=True)
class Plan:
    text: str
    emotion: str
    intensity: float
    slot: str
    voice_id: str = field(repr=False)
    spoken: str
    filters: str

    def request(self):
        return {
            "model": MODEL,
            "language": "Chinese",
            "voice_id": self.voice_id,
            "input": self.spoken,
        }


def plan(text, emotion="neutral", intensity=0.6, *, bank):
    """Pure planning. Preserve words and question marks. Only insert breaks at punctuation."""
    text, emotion, intensity = validate_line(text, emotion, intensity)
    target = STYLES[emotion]
    origin = STYLES["neutral"]
    # 弱情绪仍用同一声线，未配置某种私有音色时只做节奏和均衡变化。
    slot = target.slot if intensity >= 0.55 and getattr(bank, target.slot) else "base"
    tempo = origin.tempo + (target.tempo - origin.tempo) * intensity
    gap = origin.pause + (target.pause - origin.pause) * intensity
    line = text
    if intensity >= 0.6 and target.ending:
        if line.endswith("。"):
            line = line[:-1] + target.ending
        elif line[-1].isalnum():
            line += target.ending
    # 不在专名、数字、英文单词或已有连续标点中间切开。
    pieces = []
    start = 0
    for match in re.finditer(r"[，。！？；…]+", line):
        end = match.end()
        if len(line) - end < 3 or end - start < 4 or line[end] in "’”」』）":
            continue
        pieces.append(line[start:end] + f"[pause {gap:.1f}s]")
        start = end
        if len(pieces) == 2:
            break
    spoken = "".join(pieces) + line[start:]
    filters = (
        "highpass=f=95,equalizer=f=1380:width_type=q:width=1.45:g=-1.7,"
        "equalizer=f=6100:width_type=q:width=1.25:g=-1.4,treble=f=9000:g=1.2,"
        f"equalizer=f=470:t=q:w=1.1:g={target.warmth * intensity:.2f},"
        f"equalizer=f=2740:t=q:w=1.2:g={target.presence * intensity:.2f},"
        f"volume=-4.5dB,atempo={tempo:.4f}"
    )
    return Plan(
        text, emotion, float(intensity), slot, getattr(bank, slot), spoken, filters
    )


def pcm_format(headers):
    if (
        headers.get("content-type", "").split(";")[0].strip().lower() != "audio/pcm"
        or headers.get("x-bit-depth") != "16"
        or headers.get("x-channels") not in ("1", "2")
        or headers.get("x-sample-rate") not in ("24000", "48000")
    ):
        raise ValueError("unsupported MOSS PCM")
    return int(headers["x-sample-rate"]), int(headers["x-channels"])


async def to_stage_pcm(raw, rate, channels, filters):
    """The Windows renderer and its lip clock consume 24 kHz mono signed PCM."""
    if (
        rate not in (24000, 48000)
        or channels not in (1, 2)
        or not raw
        or len(raw) % (2 * channels)
        or len(raw) > rate * channels * 60
    ):
        raise ValueError("invalid MOSS audio")
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-protocol_whitelist",
        "pipe",
        "-f",
        "s16le",
        "-ar",
        str(rate),
        "-ac",
        str(channels),
        "-i",
        "pipe:0",
        "-af",
        "aformat=channel_layouts=mono," + filters,
        "-ar",
        "24000",
        "-ac",
        "1",
        "-f",
        "s16le",
        "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        pcm, _ = await asyncio.wait_for(proc.communicate(raw), 5)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode or not 6000 < len(pcm) <= 1440000 or len(pcm) % 2:
        raise ValueError("invalid stage voice")
    return pcm


class MossVoice:
    """The host owns the HTTP client. No second synthesis on errors or cancellation."""

    def __init__(self, client, key, bank):
        if not key.strip():
            raise ValueError("MOSS_API_KEY is required")
        self.client = client
        self.key = key.strip()
        self.bank = bank

    @classmethod
    def from_env(cls, client):
        return cls(client, os.getenv("MOSS_API_KEY", ""), VoiceBank.from_env())

    async def synthesize(self, text, emotion="neutral", intensity=0.6):
        take = plan(text, emotion, intensity, bank=self.bank)
        body = dict(
            take.request(), stream=True, stream_format="audio", response_format="pcm"
        )
        headers = {"Authorization": "Bearer " + self.key, "Accept-Encoding": "identity"}
        async with asyncio.timeout(42):
            async with self.client.stream(
                "POST",
                ENDPOINT,
                json=body,
                headers=headers,
                follow_redirects=False,
                timeout=36,
            ) as resp:
                resp.raise_for_status()
                rate, channels = pcm_format(resp.headers)
                raw = bytearray()
                async for part in resp.aiter_bytes():
                    if len(raw) + len(part) > rate * channels * 60:
                        raise ValueError("MOSS response too long")
                    raw.extend(part)
            return await to_stage_pcm(bytes(raw), rate, channels, take.filters)
