"""Offline playback from the Helium-authored keyframes, no server or network."""

from pathlib import Path
import argparse
import os
import shutil
import tempfile

from perform import boot, changed, read, render, save
from blue_mesh import MESH_REVISION


def main():
    parser = argparse.ArgumentParser(description="Render one accepted Blue expression locally")
    parser.add_argument("catalog", type=Path, help="accepted-params.json")
    parser.add_argument("code", help="emotion number and intensity, e.g. 30-80")
    parser.add_argument("model", type=Path, help="the user's original Ready directory")
    parser.add_argument("output", type=Path, help="new output MP4 file")
    parser.add_argument("--latest-mesh", action="store_true",
                        help="Use the latest renderer without modifying the saved take")
    args = parser.parse_args()
    entry = read(args.catalog)[args.code]
    plans = {str(entry["intensity"]): entry["plan"]}
    if changed(plans) != entry["extensions"]:
        raise ValueError("unexpected extension metadata")
    original = args.model.resolve()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(output)
    cwd = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="blue-replay-") as tmp:
        try:
            os.chdir(tmp)
            model = Path("Ready")
            model.mkdir()
            texture = "Blue-R15-HD.8192/texture_00.png"
            (model / texture).parent.mkdir()
            for rel in (
                "Blue-R15-HD.model3.json",
                "Blue-R15-HD.moc3",
                "Blue-R15-HD.cdi3.json",
                texture,
            ):
                shutil.copyfile(original / rel, model / rel)
            from idle_v3 import FILE

            if (original / FILE).is_file():
                shutil.copyfile(original / FILE, model / FILE)
            out = Path("recording")
            out.mkdir()
            save(
                out / "context.json",
                dict(
                    hold=entry["hold"],
                    seconds=entry["duration_ms"] // 1000,
                    mesh_revision=MESH_REVISION if args.latest_mesh else entry.get("mesh_revision", 1),
                    framing=entry["framing"],
                    idle_sha256=entry.get("idle_sha256"),
                    idle_start=entry.get("idle_start", 0),
                ),
            )
            movie = render(boot(), out, plans, [entry["intensity"]])
            with output.open("xb") as dest, movie.open("rb") as src:
                shutil.copyfileobj(src, dest)
        finally:
            os.chdir(cwd)


if __name__ == "__main__":
    main()
