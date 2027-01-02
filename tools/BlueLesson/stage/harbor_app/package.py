"""Build payload using the existing, verified PK Voice Windows kit."""

import base64
import hashlib
import json
import sys
import zipfile
import zlib
from pathlib import Path

from launcher import DIGEST

HERE = Path(__file__).resolve().parent
STAGE = HERE.parent


def sha(data):
    return hashlib.sha256(data).hexdigest()


def delta(win, old):
    shift = len(win) - len(old)
    changes = []
    for j in range(0, len(win), 1024):
        block = win[j : j + 1024]
        for offset in (j, j - shift):
            if offset >= 0 and old[offset : offset + len(block)] == block:
                if (
                    changes
                    and type(changes[-1][0]) is int
                    and changes[-1][0] + changes[-1][1] == offset
                ):
                    changes[-1][1] += len(block)
                else:
                    changes.append([offset, len(block)])
                break
        else:
            changes.append([base64.b64encode(block).decode(), len(block)])
    return changes


def build(original, exe, dest):
    """original 为 None 时不需要底包，给公开的 CI 用：音画模块整个带上，贴图由用户本机生成。"""
    win = exe.read_bytes()
    manifest, chunks = (None, None) if original is None else compare(original, win)
    assemble(win, manifest, chunks, dest)


def compare(original, win):
    with original.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != DIGEST:
            raise ValueError("Wrong base kit")
    with zipfile.ZipFile(original) as z:
        manifest = {
            name: sha(z.read(name)) for name in z.namelist() if not name.endswith("/")
        }
        old = z.read("win-x64/Rehearsal.exe")
    assert (
        sha(old) == "71b541654bd886950501f455178505c7ada049d03d3e0323ca50b0aa396d7261"
    )
    return manifest, delta(win, old)


def assemble(win, manifest, chunks, dest):
    mods = {
        name: (STAGE / name).read_text(encoding="utf8")
        for name in (
            "obs_pipe.py",
            "studio.py",
            "obs_stress.py",
            "blue_worker.py",
            "program.py",
            "presenter.py",
            "stream_playout.py",
            "colab_voice.py",
            "show_policy.py",
            "stage_research.py",
            "showcase.py",
            "showboard.py",
            "directing.py",
            "stage_link.py",
            "stage_memory.py",
            "voice_host.py",
            "voice_expression.py",
            "drama_voice.py",
            "moss_voice.py",
            "record.py",
            "speech_wire.py",
            "rundown.py",
            "obs_check.py",
        )
    }
    data = json.dumps(
        {"chunks": chunks, "modules": mods}, ensure_ascii=False
    ).encode()
    src = (
        (HERE / "launcher.py")
        .read_text(encoding="utf8")
        .replace("@relay_sha@", sha(win))
        .replace("@relay_payload@", base64.b64encode(zlib.compress(data, 9)).decode())
    )
    compile(src, "launcher.py", "exec")
    with zipfile.ZipFile(
        dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=7
    ) as z:
        if manifest is not None:
            z.writestr("kit.json", json.dumps(manifest))
        else:
            z.writestr("Rehearsal.exe", win)
        z.writestr("launcher.py", src)
        z.write(HERE / "desk.py", "desk.py")
        for path in sorted((HERE / "console").iterdir()):
            z.write(path, "console/" + path.name)
        for name in (
            "__init__.py",
            "geometry.py",
            "live.py",
            "night.html",
            "broadcast.html",
            "live.js",
            "night_view.js",
            "live.css",
            "screen.css",
            "stage.js",
            "webgl.js",
            "harbor-night.png",
            *(["atlas.webp"] if manifest is not None else []),
        ):
            z.write(STAGE / "web_scene" / name, "web_scene/" + name)
        pixel = STAGE / "web_scene" / "pixel"
        for path in sorted(p for p in pixel.rglob("*") if p.is_file()):
            z.write(path, "web_scene/pixel/" + path.relative_to(pixel).as_posix())


if __name__ == "__main__":
    build(*(None if p == "--no-kit" else Path(p) for p in sys.argv[1:]))
