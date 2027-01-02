"""Offline V3 journal. Only the selected clips ship, all decisions remain in the journal."""

import json
import shutil, zipfile, argparse
from pathlib import Path
from audit_v3 import catalog, history, verify_remote, check_video
from workshop_v3 import ORDER, KEPT, BOOK, DIGEST, MODEL, save, sha, encode, controls
from concurrent.futures import ThreadPoolExecutor

SOURCE = Path(__file__).resolve().parent


def build(path, partial=False, validate=True):
    folder = path.with_suffix("")
    folder.mkdir(exist_ok=True, parents=True)
    library = catalog(not partial)
    rows = list(history())
    if validate:
        verify_remote(rows)
        with ThreadPoolExecutor(3) as pool:
            digest = list(pool.map(check_video, library.values()))
        print("Verified MP4s", len(digest))
    timeline = {}
    for row in rows:
        if row["code"] in KEPT:
            continue
        entry = {k: v for k, v in row.items() if k not in ("video", "source", "review_video")}
        label = f"第{row['attempt']}轮 {row['part']}" if "part" in row else "首次回看"
        if "series" in row:
            label = "分档练习 " + str(row["series"])
        if "ensemble" in row:
            label = "同强度练习 " + str(row["ensemble"])
        if "editorial" in row:
            label = "多次演法复盘"
        timeline.setdefault(row["code"], []).append(dict(entry, label=label))
    (folder / "clips").mkdir(exist_ok=True)
    for key, item in library.items():
        target = "clips/" + key + ".mp4"
        shutil.copyfile(item["video"], folder / target)
        item.pop("review_video", None)
        item["video"] = target
        if item["approved_on"] == "V3":
            item.pop("source", None)
        assert sha((folder / target).read_bytes()) == item["sha256"]
    extensions = {key: r for key, r in library.items() if r["extensions"]}
    notes = {c: [dict(r["verdict"], label=r["label"]) for r in rows] for c, rows in timeline.items()}
    data = encode(dict(library=library, notes=notes)).replace("<", r"\u003c")
    html = (SOURCE / "watch_v3.html").read_text(encoding="utf8").replace("__DATA__", data)
    (folder / "index.html").write_text(html, encoding="utf8")
    out = folder / "renderer"
    out.mkdir(exist_ok=True)
    for name in ("blue36.json", "replay.py", "study.py", "perform.py", "blue_mesh.py", "idle_v3.py"):
        shutil.copyfile(SOURCE / name, out / name)
    shutil.copyfile(SOURCE / "REPLAY.md", folder / "REPLAY.md")
    save(folder / "accepted-params.json", library)
    save(folder / "extensions-only.json", extensions)
    save(folder / "controls.json", controls)
    save(folder / "practice.json", timeline)
    root = Path("v3/picks")
    save(
        folder / "selections.json",
        {p.parent.name: json.loads(p.read_text()) for p in root.glob("*/result.json")},
    )
    save(folder / "observations.json", BOOK)
    save(
        folder / "summary.json",
        dict(
            model=MODEL,
            rig="Blue-R15-HD",
            idle="V3",
            idle_sha256=DIGEST,
            retained=len(KEPT),
            selected_on_v3=len(library) - len(KEPT),
            selected=len(library),
            used_extensions=len(extensions),
            v3_attempts=len(rows) - len(KEPT) - sum("editorial" in r for r in rows),
            v3_review_jobs=len(set(r["review"] for r in rows if r["code"] not in KEPT)),
            remaining=[c for c in ORDER if c not in library],
        ),
    )
    members = [f for f in sorted(folder.rglob("*")) if f.is_file() and f.name != "SHA256SUMS"]
    (folder / "SHA256SUMS").write_text(
        "".join(sha(f.read_bytes()) + "  " + f.relative_to(folder).as_posix() + "\n" for f in members)
    )
    members.append(folder / "SHA256SUMS")
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w") as z:
        for f in members:
            z.write(
                f,
                f.relative_to(folder).as_posix(),
                zipfile.ZIP_STORED if f.suffix == ".mp4" else zipfile.ZIP_DEFLATED,
            )
    with zipfile.ZipFile(tmp) as z:
        assert z.testzip() is None
        assert set(r["video"] for r in library.values()) == {
            name for name in z.namelist() if name.endswith(".mp4")
        }
    tmp.replace(path)
    print(path, path.stat().st_size, sha(path.read_bytes()), len(library), len(extensions))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--partial", action="store_true", help="local development sample only")
    args = parser.parse_args()
    build(args.path, args.partial, not args.partial)
