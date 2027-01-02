"""Read-only audit of the saved OBS demo, matched against the three local voice notes."""

import argparse
import os
import subprocess
from pathlib import Path

import numpy as np

from record import FPS, RATE, put, read, speech

AUDIO_RATE = 8000
BINS = 50
VIDEO_RATE = 4


def energy(signal, rate):
    n = rate // BINS
    blocks = signal[: len(signal) // n * n].reshape(-1, n).astype("float32")
    return np.sqrt(np.mean(blocks * blocks, axis=1))


def match(observed, pattern, at):
    start = max(0, round((at - 0.65) * BINS))
    end = min(len(observed), round((at + 0.65) * BINS) + len(pattern))
    section = observed[start:end]
    if len(section) < len(pattern) or np.std(pattern) < 0.0001:
        return None, 0.0
    # Compare short-time volume, allowing for AAC gain and resampling differences.
    ref = pattern - pattern.mean()
    ref /= np.linalg.norm(ref)
    windows = np.lib.stride_tricks.sliding_window_view(section, len(pattern))
    scores = np.correlate(section, ref) / np.maximum(
        0.0001, np.std(windows, axis=1) * np.sqrt(len(pattern))
    )
    best = int(np.argmax(scores))
    return (start + best) / BINS, round(float(scores[best]), 3)


def check(luma, levels, notes, summary):
    if (
        summary.get("fixture") is not True
        or summary["public_broadcast"] is not False
        or summary["turns"]
    ):
        raise ValueError("expected a local archive demo")
    lit = np.flatnonzero(luma > 24)
    if len(lit) < 2:
        raise ValueError("empty program")
    lead = lit[0] / VIDEO_RATE
    measured = (lit[-1] + 1 - lit[0]) / VIDEO_RATE
    expected = summary["frames"] / FPS
    dark = np.flatnonzero(luma[lit[0] : lit[-1]] <= 24)
    starts = [
        e["frame"] / FPS for e in summary["timeline"] if e["event"] == "play_start"
    ]
    failed = []
    if (
        abs(measured - expected) > 0.6
        or abs(len(levels) / BINS - len(luma) / VIDEO_RATE) > 0.6
    ):
        failed.append("duration")
    if len(dark):
        failed.append("black_frame")
    if not summary["events"].get("finished") or len(starts) not in (3, 49):
        failed.append("incomplete_demo")
    rows = []
    scope = np.zeros(len(levels), dtype=bool)
    for i, at in enumerate(starts):
        index = 0 if i == 0 else 1 + (i - 1) % 2
        ref = notes[index]
        actual, score = match(levels, ref, lead + at)
        offset = None if actual is None else round((actual - lead - at) * 1000)
        if score < 0.76 or offset is None or abs(offset) > 450:
            failed.append("voice_" + str(i + 1))
        if actual is not None:
            j = round(actual * BINS)
            scope[max(0, j - 12) : j + len(ref) + 12] = True
        rows.append(
            dict(
                note=index + 1,
                expected_s=round(at, 3),
                detected_s=actual,
                offset_ms=offset,
                similarity=score,
            )
        )
    extra = int(np.count_nonzero(levels[~scope] > 0.008))
    if extra >= 4:
        failed.append("unexpected_sound")
    return dict(
        passed=not failed,
        scope="local_OBS_archive",
        expected_s=round(expected, 3),
        sampled_s=float(measured),
        lead_s=float(lead),
        video_sample_fps=VIDEO_RATE,
        black_samples=len(dark),
        unexpected_loud_ms=extra * 20,
        voices=rows,
        issues=failed,
    )


def audit(path, summary, folder):
    path = Path(path)
    if not path.is_file() or (path.drive and path.drive.startswith("\\\\")):
        raise ValueError("need a local recording")

    def read_media(options):
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-threads",
            "2",
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2",
            "-i",
            str(path.resolve()),
            "-t",
            "1820",
            "-filter_threads",
            "1",
            *options,
            "pipe:1",
        ]
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("HER_", "BLUE_"))
            and not k.endswith(("_KEY", "_TOKEN"))
        }
        return subprocess.run(
            cmd, env=env, stdout=subprocess.PIPE, timeout=300, check=True
        ).stdout

    video = read_media(
        [
            "-map",
            "0:v:0",
            "-vf",
            f"fps={VIDEO_RATE}:start_time=0,scale=16:9:flags=area",
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
        ]
    )
    sound = read_media(
        [
            "-map",
            "0:a:0",
            "-af",
            f"aresample={AUDIO_RATE}:first_pts=0",
            "-ac",
            "1",
            "-f",
            "s16le",
        ]
    )
    luma = np.frombuffer(video, dtype=np.uint8).reshape(-1, 144).mean(axis=1)
    signal = np.frombuffer(sound, dtype="<i2").astype("float32") / 32768
    notes = [
        energy(speech((Path(folder) / f"voice-{n}.pcm").read_bytes())[0], RATE)
        for n in range(1, 4)
    ]
    return check(luma, energy(signal, AUDIO_RATE), notes, summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recording", type=Path, required=True)
    parser.add_argument("--take", type=Path, required=True)
    parser.add_argument("--demo", type=Path, default=Path("demo"))
    args = parser.parse_args()
    target = args.take / "obs-audit.json"
    if target.exists():
        parser.error("audit already saved")
    result = audit(args.recording, read(args.take / "report.json"), args.demo)
    put(target, result)
    print(
        "PASS" if result["passed"] else "FAIL", len(result["voices"]), result["issues"]
    )
    if not result["passed"]:
        raise SystemExit(1)
