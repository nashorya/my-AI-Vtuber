"""Local, private A/V test through the same OBS pipe as the program. No model or TTS."""

import argparse
import time
import os
import subprocess
from pathlib import Path

import numpy as np

from obs_pipe import ObsInput
from record import BLOCK, FPS, put

SEQUENCE = (0, 1, 2, 1, 0)
WIDTH = FPS // 2


def packets():
    fields = [
        bytes(color) * (1600 * 900)
        for color in ((166, 45, 57), (35, 162, 100), (38, 61, 172))
    ]
    # Two identical low-level identification pulses, no microphone.
    # A 1000-sample packet is not an integer number of 1 kHz periods at 24 kHz.
    # Keep phase continuous even when the decoder starts between two packets.
    pulse = (
        (3100 * np.sin(2 * np.pi * np.arange(BLOCK * WIDTH) / 24))
        .astype("<i2")
        .reshape(WIDTH, BLOCK)
    )
    quiet = bytes(BLOCK * 2)
    for color in SEQUENCE:
        for frame in pulse:
            yield fields[color], frame.tobytes() if color == 1 else quiet


def decode(path, options):
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-protocol_whitelist",
        "file",
        "-format_whitelist",
        "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2",
        "-i",
        str(path),
        "-t",
        "12",
        *options,
        "pipe:1",
    ]
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("HER_", "BLUE_")) and not k.endswith(("_KEY", "_TOKEN"))
    }
    return subprocess.run(
        cmd, check=True, stdout=subprocess.PIPE, timeout=15, env=env
    ).stdout


def measure(colors, pcm):
    colors = np.asarray(colors, dtype=float)
    if len(colors) < len(SEQUENCE) * WIDTH - 5 or len(pcm) < BLOCK * 30:
        raise ValueError("short OBS test recording")
    channels = np.sort(colors, axis=1)
    tags = np.where(
        channels[:, 2] - channels[:, 1] >= 32, np.argmax(colors, axis=1), -1
    )
    # Allow for initial encoder latency. Search only the known calibration pattern.
    pattern = np.repeat(SEQUENCE, WIDTH)
    scores = np.correlate(
        (tags[:, None] == np.arange(3)).astype(int).ravel(),
        (pattern[:, None] == np.arange(3)).astype(int).ravel(),
        "valid",
    )[::3]
    if len(tags) < len(pattern) or max(scores) < 0.85 * len(pattern):
        raise ValueError("OBS video pattern missing or frozen")
    start = int(np.argmax(scores))
    blocks = pcm[: len(pcm) // BLOCK * BLOCK].reshape(-1, BLOCK).astype(float) / 32768
    level = np.sqrt((blocks**2).mean(axis=1))
    # Require actual 1 kHz test signal and quiet gaps, not just a nonempty track.
    tone = np.abs(blocks @ np.exp(2j * np.pi * np.arange(BLOCK) / 24)) / BLOCK
    detected = (tone > 0.004) & (tone > level * 0.42)
    indexes = np.flatnonzero(detected)
    if len(indexes) < 2 * WIDTH - 5 or len(indexes) > 2 * WIDTH + 5:
        raise ValueError("OBS test tone missing or clipped")
    if np.any(level[~detected] > 0.04) or np.max(level) > 0.45:
        raise ValueError("OBS test has unexpected audio")
    offsets = []
    for i in (1, 3):
        at = start + i * WIDTH
        found = indexes[
            (indexes >= at - WIDTH // 2) & (indexes < at + WIDTH + WIDTH // 2)
        ]
        if len(found) < WIDTH - 3 or np.any(np.diff(found) > 2):
            raise ValueError("OBS audio interrupted")
        offsets.extend([int(found[0]) - at, int(found[-1]) + 1 - at - WIDTH])
    if max(map(abs, offsets)) > 4:
        raise ValueError("OBS audio/video timing discrepancy")
    return dict(
        video_lead_frames=start,
        pattern_frames=int(max(scores)),
        expected_frames=len(pattern),
        tone_frames=len(indexes),
        offset_ms=[round(1000 * x / FPS) for x in offsets],
        peak_dbfs=round(20 * np.log10(np.max(level)), 1),
    )


def analyze(path):
    pixels = decode(
        path,
        [
            "-map",
            "0:v:0",
            "-vf",
            "fps=24:start_time=0,scale=8:6:flags=area",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
        ],
    )
    sound = decode(
        path,
        [
            "-map",
            "0:a:0",
            "-af",
            "aresample=24000:first_pts=0",
            "-ac",
            "1",
            "-f",
            "s16le",
        ],
    )
    return measure(
        np.frombuffer(pixels, dtype=np.uint8).reshape(-1, 48, 3).mean(axis=1),
        np.frombuffer(sound, dtype="<i2"),
    )


def verify(exe, report, cancelled=lambda: False, tier_port=None):
    result = dict(mode="local_recording", public_broadcast=False, passed=False)
    try:
        if os.getenv("XS_HARBOR") == "1":
            from web_scene.live import WebActor

            actor = WebActor("Ready", calibration=True)
            try:
                with ObsInput(
                    exe, tier_port=tier_port, harbor=actor, cancelled=cancelled
                ) as obs:
                    actor.control("verify")
                    deadline = time.monotonic() + 7
                    while not actor.complete.wait(0.05):
                        if cancelled():
                            raise InterruptedError("cancelled before program")
                        if time.monotonic() > deadline:
                            raise RuntimeError("夜港音画校准超时")
            finally:
                actor.close()
        else:
            with ObsInput(exe, tier_port=tier_port) as obs:
                for frame, packet in packets():
                    if cancelled():
                        raise InterruptedError("cancelled before program")
                    obs.write(frame, packet)
        result.update(analyze(obs.recording))
        result.update(passed=True, file_bytes=obs.recording.stat().st_size)
        return result
    except Exception as err:
        result["error"] = type(err).__name__
        raise
    finally:
        put(report, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--obs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=False, parents=True, mode=0o700)
    print(verify(args.obs, args.out / "obs-check.json"))
