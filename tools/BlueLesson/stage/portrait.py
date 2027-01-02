"""Optional high-resolution drawing review, driven by the same event frames and audio."""

import subprocess as sp
import sys
from pathlib import Path

from PIL import Image, ImageDraw

from panels import INK, MINT, chip, txt
from record import FPS, Blue, Recording, load_room, read, subtitle


def review(source, output):
    src = source / "draw"
    # The first stage recordings predate renderer metadata and used revision 6.
    metadata = src / "renderer.json"
    revision = read(metadata)["mesh_revision"] if metadata.exists() else 6
    room = load_room(Path("room.png"))
    rig = Blue("Ready")
    worker = Recording(
        src / "portrait",
        rig,
        "desktop",
        read("params.json"),
        "Ready",
        room,
        read(source / "attention.json")["decision"],
        revision=revision,
    )
    timeline = read(src / "timeline.json")
    trace = read(src / "trace.json")
    script = {}
    for item in timeline:
        if item["kind"] == "respond":
            target = worker.root / item["pcm"]
            target.write_bytes((src / item["pcm"]).read_bytes())
        script.setdefault(item["frame"], []).append(item)
    # Same rig viewport aspect and geometry as the desktop inset. No crop enlargement.
    stage = room.crop((320, 0, 1280, 900))
    proc = sp.Popen(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-s",
            "1280x1710",
            "-r",
            str(FPS),
            "-pix_fmt",
            "rgb24",
            "-i",
            "-",
            "-i",
            str(src / "voice.wav"),
            "-c:v",
            "libx264",
            "-threads",
            "3",
            "-crf",
            "16",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(output),
        ],
        stdin=sp.PIPE,
    )
    try:
        for i, row in enumerate(trace):
            worker.frame = i
            for e in script.get(i, []):
                worker.apply(e)
            t = i / FPS
            screen, targets = worker.present()
            level = None
            if worker.vocal:
                start, lip, _ = worker.vocal
                if i - start < len(lip):
                    level = lip[i - start]
            pose, aim = worker.rig.pose(t, level, targets)
            assert row[1] == aim and all(
                abs(pose[k] - row[j + 2]) < 0.000051
                for j, k in enumerate(
                    [
                        "EyeBallX",
                        "EyeBallY",
                        "Turn",
                        "AngleX",
                        "AngleZ",
                        "MouthOpenY",
                        "EyeLOpen",
                    ]
                )
            )
            art = rig.paint(stage, pose, t)
            output = Image.new("RGB", (1280, 1710), "#f7efe0")
            output.paste(art, (0, 810))
            output.paste(screen.crop((1280, 0, 1600, 600)), (960, 810))
            d = ImageDraw.Draw(output)
            chip(
                d,
                991,
                1461,
                "视线   /   " + {"pen": "画笔", "chat": "弹幕", "rest": "放松"}[aim],
                MINT,
                25,
            )
            txt(d, (990, 1550), "画室 · 动作特写", 27, INK, "lm")
            txt(d, (990, 1600), "同步重放   /   1×", 22, INK, "lm")
            output.paste(
                worker.panels.finish(
                    screen,
                    worker.panels.art,
                    subtitle(worker.vocal[2], (i - start + 0.5) / len(lip))
                    if level is not None
                    else "",
                ).crop((0, 0, 1280, 810)),
                (0, 0),
            )
            proc.stdin.write(output.tobytes())
    finally:
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("encoder exited")
    print(len(trace), "frames matched")


if __name__ == "__main__":
    review(Path(sys.argv[1]), sys.argv[2])
