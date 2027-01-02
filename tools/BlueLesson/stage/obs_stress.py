"""Private, real-time Blue V3 -> local OBS recording with bundled demo inputs."""

import os
import threading
import time
from pathlib import Path

import numpy as np
from blue_worker import BlueWorker
from directing import profile
from obs_check import decode, verify
from obs_pipe import ObsInput
from program import Program
from record import FPS, load_room, put, read, speech
from rundown import stage_lease
from showcase import SLOTS, Script

from studio import Screen
from stream_playout import StreamLine


def demo_packets(delivery):
    """Feed the recorded demo into the real V2 path. Never contact a provider."""
    obj, (sig, _), turn = delivery
    line = StreamLine()
    pcm = (np.clip(sig, -0.997, 0.997) * 32767).astype("<i2").tobytes()
    count = min(len(pcm), 16384)
    while count < len(pcm) and np.max(abs(sig[: count // 2])) <= 0.004:
        count += 8192
    line.accept(pcm[:count])

    def send():
        try:
            for j in range(count, len(pcm), 4096):
                if line.closed:
                    return
                time.sleep(0.032)
                line.accept(pcm[j : j + 4096])
            line.finish(dict(samples=len(pcm) // 2, dt=time.monotonic() - line.began))
        except (ValueError, OSError, RuntimeError):
            line.failed = True

    threading.Thread(target=send, daemon=True).start()
    turn.update(outcome="buffering")
    return obj, line, turn


def check_speech(samples, reference):
    # Compare the *recorded* waveform with the actual bundled clip on both
    # sides of the forced stall, including two windows during the pause.
    size = 1 << (len(samples) + 24000).bit_length()
    spectrum = np.fft.rfft(samples, size)
    energy = np.cumsum(np.r_[0.0, samples**2])
    offsets = []
    scores = []
    for t in (0.25, 1.0, 1.9, 2.7, 3.6, 5.0, 6.5):
        a = round(t * 24000)
        pattern = reference[a : a + 15600].astype(float)
        pattern -= pattern.mean()
        n = len(pattern)
        if n != 15600 or len(samples) < n:
            raise RuntimeError("测试语音不完整")
        corr = np.fft.irfft(spectrum * np.conj(np.fft.rfft(pattern, size)), size)[
            : len(samples) - n + 1
        ]
        score = corr / np.sqrt(
            np.maximum(1e-10, np.sum(pattern**2) * (energy[n:] - energy[:-n]))
        )
        j = int(np.argmax(score))
        scores.append(float(score[j]))
        offsets.append(j - a)
    drift = round((max(offsets) - min(offsets)) / 24, 2)
    return {
        "speech_shift_ms": drift,
        "minimum_match": round(min(scores), 4),
        "speech_windows": len(offsets),
    }


def inspect_recording(path, *, silent=False):
    # Decode the actual recording, never a microphone or a network protocol.
    colors = decode(
        path,
        [
            "-map",
            "0:v:0",
            "-vf",
            "fps=12,scale=64:36:flags=area",
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
        ],
    )
    frames = np.frombuffer(colors, np.uint8).reshape(-1, 36 * 64)
    pcm = decode(path, ["-map", "0:a:0", "-ar", "24000", "-ac", "1", "-f", "s16le"])
    samples = np.frombuffer(pcm, "<i2").astype(float) / 32768
    if len(frames) < 108 or len(samples) < 72000:
        raise RuntimeError("录制的音画长度不足")
    changes = np.max(np.abs(np.diff(frames.astype(float), axis=0)), axis=1)
    motion = int(np.count_nonzero(changes > 5))
    voice = int(np.count_nonzero(np.abs(samples) > 0.008))
    if silent:
        if motion < 12 or voice:
            raise RuntimeError("静音彩排检测到声音或缺少连续动作")
        return {"motion": motion, "voice_samples": voice, "speech_checked": False}
    if motion < 12 or voice < 800:
        raise RuntimeError("录制文件中未检测到连续的 Blue 动作或测试语音")
    reference, _ = speech(Path("demo/voice-1.pcm").read_bytes())
    return {
        "motion": motion,
        "voice_samples": voice,
        **check_speech(samples, reference),
    }


def exercise(exe, folder):
    if os.environ.get("HER_AIR_ARMED") or os.environ.get("HER_BILI_ROOM_FILE"):
        raise ValueError("压测需要关闭公开场次授权")
    folder.mkdir(parents=True, exist_ok=False)
    silent = not any(Path("demo/voice-1.pcm").read_bytes())
    report = {"public_broadcast": False, "passed": False, "silent_fixture": silent}
    print(
        "仅本地录制。校准音画后运行 40 秒 Blue 杂谈和画画测试，静音底包只验画面和时钟，OBS 校准会用测试音。",
        flush=True,
    )
    try:
        with stage_lease(Path.cwd()):
            check = verify(exe, folder / "obs-check.json")
            report["calibration"] = check
            harbor = os.getenv("XS_HARBOR") == "1"
            if harbor:
                from web_scene.live import WebActor

                actor = WebActor("Ready")
            else:
                actor = BlueWorker("Ready", air=False)
            try:
                p = Program(
                    [s for s in SLOTS if s.scene in ("talk", "draw", "outro")],
                    lambda *_: None,
                    hosted=True,
                    focused=True,
                )
                p.director.layouts = profile(os.environ["HER_STAGE_LAYOUTS"])
                screen = Screen(
                    p,
                    actor,
                    read("params.json"),
                    load_room(Path("room.png")),
                    Path("Ready"),
                    read("attention.json")["decision"],
                    True,
                    False,
                )
                script = Script("demo")
                scenes = set()
                stalled = False
                receipts = []
                with ObsInput(
                    exe, audio_master=True, harbor=actor if harbor else None
                ) as feed:
                    screen.clock = clock = feed.clock
                    t = time.monotonic()
                    while (n := clock.position(screen)) < 40 * FPS:
                        if not stalled and n >= FPS * 2.5 and p.current:
                            stalled = True
                            report["stall_at"] = n
                            print(
                                "模拟渲染停顿 1.85 秒，检查时钟和恢复位置。", flush=True
                            )
                            time.sleep(1.85)
                            n = clock.position(screen)
                            report["resumed_at"] = n
                            print(
                                f"时钟前进 {n - report['stall_at']} 帧，跳过过期画面。",
                                flush=True,
                            )
                        p.output_frame = n
                        p.advance(n / FPS)
                        screen.sync()
                        delivery = script.step(p)
                        if delivery and clock.pcm_v2 and not silent:
                            delivery = demo_packets(delivery)
                            receipts.append(delivery[2])
                        screen.sync()
                        if p.scene not in scenes:
                            print(f"本地录制 {n / FPS:.1f} 秒 · {p.scene}", flush=True)
                        scenes.add(p.scene)
                        feed.send(clock.render(screen, delivery), screen)
                        if time.monotonic() - t > 55:
                            raise RuntimeError("实际渲染速度不足")
                    report["elapsed"] = round(time.monotonic() - t, 3)
            finally:
                actor.close()
            report.update(
                frames=feed.received,
                streamed=bool(receipts),
                played_samples=[r.get("played_samples", 0) for r in receipts],
                gaps=feed.gap_frames,
                longest_gap=feed.peak_gap,
                peak_write_ms=feed.peak_write_ms,
                peak_render_ms=clock.peak_render_ms,
                held=feed.held_packets,
                clock=clock.summary(),
                renderer_restarts=actor.restarts,
                scenes=sorted(scenes),
                layouts=len(p.director.history),
            )
            print("本地录像", feed.recording, flush=True)
            report.update(inspect_recording(feed.recording, silent=silent))
            if silent:
                print("静音彩排，未测语音同步和流式回执。", flush=True)
            else:
                print(
                    f"语音对齐检查，{report['speech_windows']} 个片段相对偏移 {report['speech_shift_ms']} ms，最低相关度 {report['minimum_match']}。",
                    flush=True,
                )
            if (
                (not silent and (report["speech_shift_ms"] > 25 or report["minimum_match"] < 0.65))
                or (receipts and receipts[0]["outcome"] != "played")
                or not stalled
                or abs(feed.received - 40 * FPS) > 10
                or report["resumed_at"] - report["stall_at"] < 39
                or clock.voice_ticks < 6 * FPS
                or clock.slates > 4 * FPS
                or clock.displayed < 10 * FPS
                or feed.peak_gap > 3 * FPS
                or not {"talk", "draw"}.issubset(scenes)
                or len(p.director.history) < 2
            ):
                raise RuntimeError(
                    "未满足实时录制条件，请核对压测报告中的渲染、传输和布局数据"
                )
            report["passed"] = True
            print("本地压测通过，未向 B 站请求开播。", flush=True)
            return report
    except Exception as e:
        report["error"] = type(e).__name__
        raise
    finally:
        put(folder / "pacing.json", report)
        print("本机报告", folder / "pacing.json", flush=True)
