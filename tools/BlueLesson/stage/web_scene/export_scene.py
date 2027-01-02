"""Private local fixture. No platform, model, TTS or OBS calls."""

import argparse
import base64
import gzip
import json
import subprocess
import time
import wave
from pathlib import Path

import numpy as np
from geometry import WebMesh
from motion import Rig
from record import BLOCK, FPS, RATE, read, speech, subtitle
from showboard import curve
from showcase import CAT

HERE = Path(__file__).resolve().parent
CUT = 10
DURATION = 19


def pack(data):
    return base64.b64encode(data).decode("ascii")


def compact(obj):
    return json.dumps(
        obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False, default=float
    ).encode()


def build_data(kit, dest):
    ready = kit / "Ready"
    source = WebMesh(ready)
    library = read(kit / "params.json")
    rules = read(kit / "attention.json")["decision"]
    rig = Rig("talk", ready, library)
    desktop = Rig("desktop", ready, library)
    rows = read(kit / "demo/events.json")["events"]
    pcm = np.zeros(DURATION * RATE, dtype=np.float32)
    cues = {}
    for start, i in [(13, 0), (CUT * FPS + 36, 2)]:
        signal, lips = speech((kit / f"demo/voice-{i + 1}.pcm").read_bytes())
        pcm[start * BLOCK : start * BLOCK + len(signal)] = signal
        cues[start] = (rows[i]["decision"], lips)
    with wave.open(str(dest / "audio.wav"), "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", ""))
        wav.writeframes((pcm * 32767).astype("<i2").tobytes())

    frames = []
    timed = []
    pixels = []
    previous = np.zeros(source.uv.shape, "<i2")
    paths = []
    for stroke in CAT:
        pts, color = curve(stroke)
        paths.append(
            [color, [[round(x * 1000 / 960, 2), round(y * 1.2, 2)] for x, y in pts]]
        )
    offsets = []
    accents = bytearray()
    active = None
    rig.cue(0, 2, rules["read"])
    for n in range(FPS * DURATION):
        t = n / FPS
        if n == CUT * FPS:
            rig = desktop
            rig.cue(t, DURATION - CUT, rules["sketch"])
        if n in cues:
            d, lips = cues[n]
            active = n
            rig.cue(t, len(lips) / FPS, d["keys"], d["take"], d["weight"])
        if n == 7 * FPS:
            rig.glance(t, 1.7, rules["gift"])
        if n == 15 * FPS:
            rig.glance(t, 3.8, rules["sketch"])
        caption, level = "", None
        if active is not None and n - active < len(lips):
            level = lips[n - active]
            caption = subtitle(d["text"], (n - active + 0.5) / len(lips))
        progress = min(len(paths), max(0, (t - CUT) * 1.32))
        row = min(len(paths) - 1, int(progress))
        pts = paths[row][1]
        x, y = pts[round((progress - row) * (len(pts) - 1))]
        start = time.perf_counter()
        pose, _ = rig.pose(
            t,
            level,
            {"chat": (0.55, 0.49), "gift": (0.5, 0.23), "pen": (x / 1000, y / 600)},
        )
        xy, extra, meta = source.packet(pose, t)
        timed.append((time.perf_counter() - start) * 1000)
        offsets.append(len(accents) // 4)
        accents.extend(extra.tobytes())
        meta.update(caption=caption, progress=progress)
        frames.append(meta)
        pixels.append((xy - previous).astype("<i2").tobytes())
        previous = xy
    offsets.append(len(accents) // 4)
    out = {
        "uv": pack(source.uv.tobytes()),
        "indices": pack(source.indices.tobytes()),
        "meshes": source.topology,
        "xy": pack(b"".join(pixels)),
        "frames": frames,
        "accents": pack(accents),
        "offsets": offsets,
        "paths": paths,
        "fps": FPS,
        "cut": CUT,
        "talk": [
            [0, "晴空", "小双今天也在海边呀"],
            [0.25, "汽水", rows[0]["event"]["text"]],
            [3.3, "栗子", "我投小鱼干一票！"],
            [6.4, "白露", "我也想要午睡权！"],
        ],
        "draw": [
            [CUT, "小耳朵", "这一笔像个饭团"],
            [CUT + 0.6, "阿栗", rows[2]["event"]["text"]],
            [CUT + 3.3, "晴空", "耳朵出来啦！"],
            [CUT + 5, "月牙", "是刚刚的黑猫助播吧"],
        ],
        "gift": [7, CUT - 0.12, rows[1]["event"]["sender"], rows[1]["event"]["text"]],
    }
    payload = gzip.compress(compact(out), compresslevel=5, mtime=0)
    (dest / "motion.gz").write_bytes(payload)
    print(
        f"{len(frames)} poses, motion archive {len(payload)} bytes, "
        f"CPU pose + mesh (ms) p50/p95 {np.percentile(timed, [50, 95])}; "
        f"max accents {max(np.diff(offsets)) * 4} B"
    )


def render_html(dest):
    def src(name):
        return (HERE / name).read_text(encoding="utf-8")

    html = src("night.html").replace(
        "<head>",
        '<head>\n<meta name="viewport" content="width=device-width,initial-scale=1">',
    )
    # Keep a single self-contained file for local playback and OBS browser sources.
    background = pack((HERE / "harbor-night.png").read_bytes())
    html = html.replace(
        'src="harbor-night.png"', f'src="data:image/png;base64,{background}"'
    )
    html = html.replace(
        "</head>", "<style>\n" + src("screen.css") + "\n</style></head>"
    )
    html = html.replace(">LIVE</span>", ">DEMO</span>").replace("</i>LIVE", "</i>DEMO")
    data = {
        k: pack((dest / name).read_bytes())
        for k, name in [
            ("atlas", "atlas.webp"),
            ("motion", "motion.gz"),
            ("audio", "audio.wav"),
        ]
    }
    script = "\n".join(
        [
            src("webgl.js"),
            src("harbor.js"),
            src("stage.js"),
            "startPreview(" + compact(data).decode() + ").catch(previewError);",
        ]
    )
    (dest / "Night.html").write_text(
        "<!DOCTYPE html>\n"
        + html.replace("</body>", "<script>\n" + script + "\n</script></body>"),
        encoding="utf-8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--html-only", action="store_true")
    parser.add_argument("--assets-only", action="store_true")
    args = parser.parse_args()
    args.dest.mkdir(exist_ok=True, parents=True)
    if not args.html_only:
        build_data(args.kit, args.dest)
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-i",
                str(args.kit / "Ready/Blue-R15-HD.8192/texture_00.png"),
                "-vf",
                "scale=4096:4096:flags=lanczos",
                "-pix_fmt",
                "yuva420p",
                "-quality",
                "95",
                "-c:v",
                "libwebp",
                "-y",
                str(args.dest / "atlas.webp"),
            ],
            check=True,
        )
    if not args.assets_only:
        render_html(args.dest)
