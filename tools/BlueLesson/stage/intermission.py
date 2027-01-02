"""Private intermission, isolated from chat, gifts, avatars and active game inputs."""

import argparse
import hashlib
import math
from pathlib import Path

from PIL import Image, ImageDraw

from panels import INK, MINT, CREAM, HONEY, box, txt
from showboard import cat
from record import FPS, read, put, speech
from stage_link import StageLink

LINE = "等我一下，马上回来。"


def slate(art, t, speaking, replay):
    """Only accepts freshly rendered idle art from the talk rig, never a previous program frame."""
    frame = Image.new("RGB", (1600, 900), "#f9eddb")
    frame.paste(art, (0, 0))
    d = ImageDraw.Draw(frame)
    box(d, (1000, 42, 1560, 858), 42, CREAM)
    txt(d, (1280, 122), "小双的海边画室", 35, MINT)
    d.line((1080, 181, 1480, 181), fill="#dfd8c8", width=3)
    x = 1280
    cat(d, x, 370 + 7 * math.sin(t * 3), 83)
    for j in range(3):
        y = 487 - 13 * math.sin(t * 4 - j * 0.9)
        u = x + 48 * (j - 1)
        d.ellipse((u - 10, y - 10, u + 10, y + 10), [MINT, HONEY, "#f08977"][j])
    txt(d, (1280, 604), "正在重新连接", 53, INK)
    txt(d, (1280, 677), "等我一下，马上回来", 31, MINT)
    txt(
        d,
        (1280, 797),
        "AI 小双  /  " + ("离线演示" if replay else "本地彩排"),
        23,
        "#697582",
    )
    if speaking:
        box(d, (264, 790, 696, 852), 26, INK)
        txt(d, (480, 821), LINE, 33, CREAM)
    return frame


def decode(raw):
    if not 6000 < len(raw) <= 144000 or len(raw) % 2:
        raise ValueError("transition must be a short 24 kHz mono PCM")
    sig, lips = speech(raw)
    if len(lips) > FPS * 3:
        raise ValueError("transition exceeds the recovery window")
    return sig, lips


def prepare(folder, connect=StageLink):
    """Explicit, standalone voice-note synthesis. Never called by a rehearsal."""
    folder.mkdir(mode=0o700, exist_ok=False)
    link = connect()
    try:
        from presenter import voice

        raw, elapsed, first = voice(link, LINE)
        _, lips = decode(raw)
        (folder / "line.pcm").write_bytes(raw)
        put(
            folder / "line.json",
            dict(
                text=LINE,
                chars=len(LINE),
                frames=len(lips),
                model=link.info.get("voice"),
                use="voice_note",
                voice_s=elapsed,
                first_pcm_s=first,
                sha256=hashlib.sha256(raw).hexdigest(),
            ),
        )
    finally:
        link.close()


def load(folder, model):
    if not folder:
        return None
    data = read(folder / "line.json")
    raw = (folder / "line.pcm").read_bytes()
    if (
        not model
        or data.get("model") != model
        or data.get("use") != "voice_note"
        or data.get("text") != LINE
        or data.get("sha256") != hashlib.sha256(raw).hexdigest()
    ):
        raise ValueError("transition note mismatch")
    return decode(raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--prepare",
        type=Path,
        required=True,
        help="synthesize one billed voice_note via BLUE_SSH",
    )
    prepare(parser.parse_args().prepare)
