"""GPU-only child. A single CUDA pool, sequential turns and a private pipe."""

import asyncio
import base64
import json
import sys
import time

from colab_notebook import report
from tts_l4 import open_l4


async def main():
    with open_l4(".") as voice:
        metrics = await voice.prewarm()
        report("warm", presets=metrics)
        for line in sys.stdin.buffer:
            task = json.loads(line)
            count = 0
            start = time.monotonic()
            first = None
            async for data in voice.synthesize_turn(task):
                if first is None:
                    first = time.monotonic() - start
                report("audio", offset=count, chunk=base64.b64encode(data).decode())
                count += len(data) // 2
            report("done", samples=count, dt=time.monotonic() - start, first_pcm=first)


if __name__ == "__main__":
    asyncio.run(main())
