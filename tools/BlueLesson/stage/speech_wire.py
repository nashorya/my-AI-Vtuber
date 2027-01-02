"""Optional local-stage voice transport. 24 kHz, mono, signed little-endian PCM at both ends."""

import base64
import subprocess
import time


_RAW = ["-f", "s16le", "-ac", "1", "-ar", "24000"]
_MAX_PCM = 1440000


def _convert(data, args):
    try:
        run = subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "pipe", *args],
            input=data,
            capture_output=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("local voice codec unavailable") from exc
    return run.stdout


def pack_voice(pcm, codec):
    if len(pcm) % 2 or not 0 < len(pcm) <= _MAX_PCM or codec not in ("opus", "pcm"):
        raise ValueError("invalid stage voice")
    start = time.perf_counter()
    if codec == "opus":
        try:
            data = _convert(
                pcm,
                [
                    *_RAW,
                    "-i",
                    "pipe:0",
                    "-c:a",
                    "libopus",
                    "-b:a",
                    "48k",
                    "-frame_duration",
                    "20",
                    "-application",
                    "audio",
                    "-f",
                    "ogg",
                    "pipe:1",
                ],
            )
            if not data.startswith(b"OggS") or len(data) >= len(pcm):
                raise ValueError("no compression")
            return dict(
                opus=base64.b64encode(data).decode("ascii"),
                raw_bytes=len(pcm),
                encode_ms=round((time.perf_counter() - start) * 1000, 2),
            )
        except ValueError:
            # Use the same synthesized line. Never ask Fish to synthesize twice.
            pass
    return dict(pcm=base64.b64encode(pcm).decode("ascii"))


def receive_voice(data, requested):
    encoded = "opus" in data
    if ("pcm" in data) == encoded or (encoded and requested != "opus"):
        raise ValueError("invalid voice envelope")
    codec = "opus" if encoded else "pcm"
    field = data[codec]
    if not isinstance(field, str) or not 0 < len(field) <= _MAX_PCM * 4 // 3:
        raise ValueError("oversized voice envelope")
    payload = base64.b64decode(field, validate=True)
    if not payload or len(payload) > _MAX_PCM:
        raise ValueError("bad voice length")
    start = time.perf_counter()
    if encoded:
        count = data.get("raw_bytes")
        if (
            not payload.startswith(b"OggS")
            or b"OpusHead" not in payload[:100]
            or type(count) is not int
            or count % 2
            or not 0 < count <= _MAX_PCM
        ):
            raise ValueError("bad Opus envelope")
        raw = _convert(
            payload,
            ["-f", "ogg", "-i", "pipe:0", "-t", "30", "-map", "0:a:0", *_RAW, "pipe:1"],
        )
        if len(raw) != count:
            raise ValueError("audio length mismatch")
    elif len(payload) % 2:
        raise ValueError("incomplete PCM sample")
    else:
        raw = payload
    return raw, dict(
        codec=codec,
        pcm_fallback=requested == "opus" and not encoded,
        payload_bytes=len(payload),
        base64_bytes=len(field),
        encode_ms=data.get("encode_ms"),
        decode_ms=round((time.perf_counter() - start) * 1000, 2),
    )
