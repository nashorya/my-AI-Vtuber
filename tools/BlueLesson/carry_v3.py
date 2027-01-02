"""Offline compatibility playback only. Previous approvals retain their original provenance."""

from continue_v3 import KEPT, ROOT, read, save, sha, changed, compile_plan, gl, draw, MESH_REVISION
from idle_v3 import DIGEST, active_model
from pathlib import Path
from subprocess import run


def replay():
    assert active_model("Ready", DIGEST)
    output = {}
    for c, item in sorted(KEPT.items()):
        path = ROOT / "preserved" / c
        path.mkdir(exist_ok=True, parents=True)
        key = item["intensity"]
        plans = {str(key): item["plan"]}
        sec = item["duration_ms"] // 1000
        ctx = dict(
            seconds=sec,
            hold=item["hold"],
            framing=item["framing"],
            mesh_revision=MESH_REVISION,
            idle_sha256=DIGEST,
            idle_start=2.2,
        )
        assert item["verdict"]["satisfied"] and item["extensions"] == changed(plans)
        file = path / "context.json"
        if file.exists():
            assert read(file) == ctx
        save(file, ctx)
        compile_plan(plans, [key], item["hold"], sec)
        movie = gl.submit(draw, path, plans, [key]).result()
        run(
            ["ffmpeg", "-loglevel", "error", "-xerror", "-i", str(movie), "-f", "null", "-"],
            check=True,
        )
        entry = dict(item)
        source = Path(entry["video"])
        original = read(source.parent / "experience.json")
        assert original["sha256"] == sha(source.read_bytes())
        assert original["verdict"][str(key)] == item["verdict"]
        assert original["plans"][str(key)] == item["plan"]
        entry.update(
            idle_sha256=DIGEST,
            idle_start=ctx["idle_start"],
            video=str(movie),
            offset_ms=0,
            sha256=sha(movie.read_bytes()),
            approved_on="V2",
            review_sha256=original["sha256"],
            review_offset_ms=item["offset_ms"],
        )
        output[c] = entry
    gl.shutdown()
    save(ROOT / "preserved.json", output)
    print("retained", len(output))


if __name__ == "__main__":
    replay()
