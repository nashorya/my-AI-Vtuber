"""Run a local, event-driven Blue V3 rehearsal; there is no Bilibili transport.

A live worker accepts simulated events after the renderer starts. Record uncut
frames and a timestamped take for deterministic, optional short re-renders.
"""

import argparse
import base64
import json
import re
import subprocess as sp
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from blue_mesh import MESH_REVISION
from PIL import Image

from motion import Blue, Rig
from panels import Panels
from performer import attention, respond
from stage_link import StageLink
from voice_expression import voice_fields

FPS = 24
RATE = 24000
BLOCK = RATE // FPS
SPEECH_GAP = 5


def finish_blink(rig, stop):
    """The last displayed frame is stop - 1. Allow up to half a second of tail."""
    if not rig.idle_blink((stop - 1) / FPS):
        return stop
    settled = 0
    for frame in range(stop, stop + FPS // 2):
        settled = 0 if rig.idle_blink(frame / FPS) else settled + 1
        if settled == 4:
            return frame + 1
    return stop + FPS // 2


def read(path):
    return json.loads(Path(path).read_text())


def put(path, value):
    path = Path(path)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    tmp.replace(path)


def speech(pcm):
    signal = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768
    if len(signal) <= RATE // 8 or np.max(abs(signal)) <= 0.004:
        raise ValueError("empty or silent stage audio")
    # Align playback clock to first / last audible sample; keep the natural tail.
    active = np.flatnonzero(np.abs(signal) > 0.004)
    signal = signal[max(0, active[0] - 1320) : active[-1] + 4800]
    signal = np.pad(signal, (0, (-len(signal)) % BLOCK))
    rms = (signal.reshape(-1, BLOCK) ** 2).mean(axis=1) ** 0.5
    lip = np.clip((rms - 0.003) / max(0.04, np.percentile(rms, 93)), 0, 1) ** 0.6
    return signal, np.convolve(lip, [0.21, 0.59, 0.2], mode="same")


def subtitle(text, frac):
    segments = re.findall(r"[^，。？！、…～,!?；]+[，。？！、…～,!?；]*", text)
    lines = []
    for part in segments:
        if lines and len(lines[-1]) + len(part) <= 15:
            lines[-1] += part
        else:
            lines.append(part)
    n = 0
    for line in lines:
        n += len(line)
        if n >= len(text) * frac:
            return line
    return ""


@contextmanager
def encoder(path, live):
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-s",
        "1600x900",
        "-pix_fmt",
        "rgb24",
        "-framerate",
        str(FPS),
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-threads",
        "3",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "ultrafast" if live else "veryfast",
        "-crf",
        "15" if live else "17",
        "-movflags",
        "+faststart",
        str(path),
    ]
    proc = sp.Popen(cmd, stdin=sp.PIPE)
    try:
        yield proc.stdin
    finally:
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("failed video encode")


def mux(folder, frames, sounds, markers):
    audio = np.zeros(frames * BLOCK, dtype=np.float32)
    for at, signal in sounds:
        n = at * BLOCK
        audio[n : n + len(signal)] += signal[: len(audio) - n]
    # Quiet dry pop on an incoming simulated card. No music.
    for frame, kind in markers:
        length = RATE // 6
        t = np.arange(length) / RATE
        f = 675 if kind == "gift" else 394
        pop = (
            np.sin(2 * np.pi * (f * t + 1450 * t * t))
            * np.minimum(1, t * 140)
            * np.exp(-t * 31)
            * 0.075
        )
        start = frame * BLOCK
        audio[start : start + length] += pop[: len(audio) - start]
    with wave.open(str(folder / "voice.wav"), "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        wav.writeframes((np.clip(audio, -0.997, 0.997) * 32767).astype("<i2").tobytes())
    sp.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-i",
            str(folder / "scene.mp4"),
            "-i",
            str(folder / "voice.wav"),
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            str(folder / "full.mp4"),
        ],
        check=True,
    )


def ask(link, mode, event, past, library, state):
    response = respond(link, mode, event, past, library, state)
    text = response["decision"]["text"]
    print(
        "AGY",
        response["turn"],
        round(response["dt"], 2),
        text,
        response["decision"]["take"],
        flush=True,
    )
    audio = link.request(
        op="voice", text=text, **voice_fields(link, response["decision"], library)
    )
    response["tts_s"] = audio["dt"]
    return response, base64.b64decode(audio["pcm"], validate=True)


class Recording:
    def __init__(
        self, root, blue, mode, params, ready, room, react, *, revision=MESH_REVISION
    ):
        self.root = root
        self.root.mkdir(exist_ok=True, parents=True)
        self.mode = mode
        self.rig = Rig(mode, ready, params, revision=revision)
        self.model = blue
        self.panels = Panels(mode, room)
        self.react = react
        self.tape = []
        self.sounds = []
        self.markers = []
        self.trace = []
        self.added = []
        self.vocal = None
        self.speaking_to = None
        self.glance_until = 0
        self.frame = 0

    @property
    def voice_end(self):
        return self.vocal[0] + len(self.vocal[1]) if self.vocal else 0

    def can_speak(self):
        return self.vocal is None or self.frame >= self.voice_end + SPEECH_GAP

    def receive(self, event):
        self.apply(
            {
                "kind": "event",
                "interactive": True,
                "glance": self.frame < self.voice_end,
                "value": event,
            }
        )

    def apply(self, e):
        event = e["kind"]
        t = self.frame / FPS
        obj = e["value"]
        self.tape.append(dict(e, frame=self.frame))
        if event == "enter" and self.mode == "desktop":
            self.panels.board.start(t, ["base"], obj["length"])
            self.rig.cue(t, 2, [{"t": 0, "look": "pen"}, {"t": 100, "look": "pen"}])
        if event == "won":
            self.winner = obj["id"]
            self.panels.board.freeze(t)
        if event == "event":
            self.panels.message(t, obj)
            self.markers.append((self.frame, obj["type"]))
            group = (
                "sketch"
                if self.mode == "desktop"
                else "gift"
                if obj["type"] == "gift"
                else "read"
            )
            if e.get("glance"):
                self.rig.glance(t, 3.0, self.react[group])
                self.glance_until = self.frame + 3 * FPS
            else:
                self.rig.cue(t, 3.0, self.react[group])
            if e.get("interactive"):
                self.panels.focus_id = obj["id"]
        if event == "respond":
            a = obj["decision"]
            signal, lip = speech((self.root / e["pcm"]).read_bytes())
            self.sounds.append((self.frame, signal))
            self.vocal = (self.frame, lip, a["text"])
            self.speaking_to = self.panels.focus_id = e.get("reply_to")
            self.glance_until = 0
            self.rig.cue(t, (len(lip) + 8) / FPS, a["keys"], a["take"], a["weight"])
            for key in a["draw"]:
                if key not in self.added:
                    self.panels.board.start(t, [key], 8.1)
                    self.added.append(key)
        put(self.root / "timeline.json", self.tape)

    def present(self):
        if self.glance_until and self.frame >= self.glance_until:
            if self.frame < self.voice_end:
                self.panels.focus_id = self.speaking_to
            self.glance_until = 0
        return self.panels.present(self.frame / FPS)

    def tick(self, writer):
        t = self.frame / FPS
        screen, targets = self.present()
        caption = ""
        level = None
        if self.vocal:
            at, lip, text = self.vocal
            i = self.frame - at
            if 0 <= i < len(lip):
                level = lip[i]
                caption = subtitle(text, (i + 0.5) / len(lip))
        pose, aim = self.rig.pose(t, level, targets)
        art = self.model.paint(self.panels.art, pose, t)
        frame = self.panels.finish(screen, art, caption)
        self.trace.append(
            [
                self.frame,
                aim,
                *[
                    round(float(pose[k]), 4)
                    for k in [
                        "EyeBallX",
                        "EyeBallY",
                        "Turn",
                        "AngleX",
                        "AngleZ",
                        "MouthOpenY",
                        "EyeLOpen",
                    ]
                ],
                *[round(z, 5) for z in targets.get("pen", (0, 0))],
            ]
        )
        writer.write(frame.tobytes())
        self.frame += 1
        return frame

    def finish(self):
        put(self.root / "renderer.json", {"mesh_revision": self.rig.revision})
        put(self.root / "trace.json", self.trace)
        mux(self.root, self.frame, self.sounds, self.markers)

    def live(self, link, events, past, executor):
        state = "今天是杂谈，海边的小房间里。"
        if self.mode == "desktop":
            state = "在逐笔画黑猫，开头是轮廓，接着眼睛胡子、猫爪。装饰可用 bow / game / spark，以新消息为准。"
        plan = list(events)
        if (self.root / "timeline.json").exists():
            raise FileExistsError(self.root)
        with encoder(self.root / "scene.mp4", True) as writer:
            self.apply({"kind": "enter", "value": {"length": 24.0}})
            trigger = round(1.05 * FPS) if self.mode == "talk" else 4 * FPS
            worker = None
            stop = None
            start = time.monotonic()
            while self.frame < 180 * FPS:
                time.sleep(max(0, start + self.frame / FPS - time.monotonic()))
                if trigger is not None and self.frame >= trigger:
                    event = plan.pop(0)
                    print(self.root, self.frame, "SIM", event, flush=True)
                    self.receive(event)
                    arrival = time.monotonic()
                    worker = executor.submit(
                        ask, link, self.mode, event, list(past), self.rig.library, state
                    )
                    trigger = None
                if worker and worker.done() and self.can_speak():
                    result, pcm = worker.result()
                    path = self.root / f"voice-{int(event['id'])}.pcm"
                    path.write_bytes(pcm)
                    response = result["decision"]
                    result["wait_s"] = round(time.monotonic() - arrival, 3)
                    self.apply(
                        {
                            "kind": "respond",
                            "value": result,
                            "pcm": path.name,
                            "reply_to": event["id"],
                        }
                    )
                    at, lip, _ = self.vocal
                    print(
                        self.root,
                        "VOICE",
                        at,
                        len(lip),
                        "frames",
                        result["wait_s"],
                        "s delay",
                        flush=True,
                    )
                    past.append([event["text"], response["text"]])
                    if plan:
                        trigger = self.frame + max(round(len(lip) * 0.73), 22)
                    else:
                        stop = self.frame + len(lip) + round(1.4 * FPS)
                        if self.panels.board:
                            stop = max(stop, round((self.panels.board.at + 1.3) * FPS))
                        stop = finish_blink(self.rig, stop)
                    worker = None
                self.tick(writer)
                if stop is not None and self.frame >= stop:
                    break
            else:
                raise TimeoutError("rehearsal over time limit")
        print("recorded", self.frame, round(time.monotonic() - start, 3), flush=True)
        self.finish()


def load_room(path):
    if not path.exists():
        sp.run(
            [
                "inkscape",
                str(Path(__file__).with_name("room.svg")),
                "-o",
                str(path.resolve()),
            ],
            check=True,
        )
    return Image.open(path).convert("RGB")


def launch(args):
    folder = Path(args.out)
    folder.mkdir(exist_ok=True, parents=True)
    library = read(args.library)
    room = load_room(Path("room.png"))
    cases = read(args.cases)
    history = []
    actor = Blue(args.ready)
    link = None
    try:
        link = StageLink()
        put(folder / "route.json", link.info)
        rules = (
            read(args.attention)
            if args.attention
            else dict(**link.info, **attention(link))
        )
        if rules["model"] != link.info["model"]:
            raise ValueError("wrong actor model")
        put(folder / "attention.json", rules)
        with ThreadPoolExecutor(max_workers=1) as worker:
            for case in cases:
                take = Recording(
                    folder / case["id"],
                    actor,
                    case["mode"],
                    library,
                    args.ready,
                    room,
                    rules["decision"],
                )
                take.live(link, case["events"], history, worker)
                put(folder / "conversation.json", history)
    finally:
        actor.close()
        if link is not None:
            link.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--ready", default="Ready")
    p.add_argument("--library", default="params.json")
    p.add_argument("--attention")
    p.add_argument("--cases", default=str(Path(__file__).with_name("scenes.json")))
    p.add_argument("--out", required=True)
    launch(p.parse_args())
