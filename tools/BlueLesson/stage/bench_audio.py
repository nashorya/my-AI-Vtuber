"""Size and offline encode/decode comparison for the stage's own 24 kHz voice fixture."""

import json, subprocess, time
from pathlib import Path
import numpy as np


def measure(pcm):
    raw = ["-f", "s16le", "-ar", "24000", "-ac", "1"]

    def ff(args, data):
        start = time.perf_counter()
        out = subprocess.run(
            ["ffmpeg", "-hide_banner", "-v", "error", "-nostdin", *args],
            input=data,
            capture_output=True,
            check=True,
        ).stdout
        return out, round(1000 * (time.perf_counter() - start), 1)

    result = {"pcm_bytes": len(pcm), "seconds": len(pcm) / 48000, "offline_only": True}
    for bitrate in ("24k", "48k", "64k"):
        compressed, enc = ff(
            [
                *raw,
                "-i",
                "pipe:0",
                "-c:a",
                "libopus",
                "-b:a",
                bitrate,
                "-application",
                "audio",
                "-frame_duration",
                "20",
                "-f",
                "ogg",
                "pipe:1",
            ],
            pcm,
        )
        decoded, dec = ff(["-i", "pipe:0", *raw, "pipe:1"], compressed)
        src = np.frombuffer(pcm, "<i2").astype(float)
        out = np.frombuffer(decoded, "<i2").astype(float)
        size = min(len(src), len(out))
        result[bitrate] = dict(
            bytes=len(compressed),
            encode_process_ms=enc,
            decode_process_ms=dec,
            reduced_percent=round(100 * (1 - len(compressed) / len(pcm)), 2),
            length_delta_ms=(len(out) - len(src)) / 24,
            correlation=round(float(np.corrcoef(src[:size], out[:size])[0, 1]), 4),
        )
    return result


if __name__ == "__main__":
    import sys

    print(json.dumps(measure(Path(sys.argv[1]).read_bytes()), indent=2))
