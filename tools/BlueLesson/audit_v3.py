"""Read-only verification of parameter authorship and the actual videos sent to Helium."""

from pathlib import Path
import shlex, json, sys
from workshop_v3 import (
    ROOT,
    MODEL,
    ORDER,
    KEPT,
    records,
    rounds,
    series,
    best,
    parts,
    read,
    sha,
    changed,
    compile_plan,
    DIGEST,
)
from study import ssh, encode
from perform import stream_hash
import subprocess as sp

# Only exchange digests, including hashes of the exact branches of each raw AGY reply.
CHECK = r"""
import sys, re, base64, json, hashlib, functools
from pathlib import Path
root=Path('/var/lib/her/main/live_stage/blue36-v2')
def digest(data):return hashlib.sha256(data).hexdigest()
@functools.lru_cache(maxsize=10)
def job(job_id):
    assert re.fullmatch(r'b[a-f0-9]{16}', job_id)
    record=json.loads((root/(job_id+'.done')).read_text().split('BLUE_RESULT ')[-1])
    assert record['model']=='gemini-helium-low'
    return record['answer']
@functools.lru_cache(maxsize=10)
def hashes(job_id):
    assert re.fullmatch(r'b[a-f0-9]{16}',job_id)
    return [digest(base64.b64decode(item,validate=True)) for item in json.loads((root/(job_id+'.in')).read_bytes())['videos']]
for label,actor,branch,plan_hash,review,key,verdict_hash,full,slow in json.load(sys.stdin):
    def assert_value(value,expected):
        assert digest(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode())==expected,(label,actor,review)
    result=job(actor)
    for name in branch.split('.'): result=result[name]
    assert_value(result,plan_hash)
    assert_value(job(review)[key],verdict_hash)
    video=hashes(review)
    assert video[0]==full and (not slow or video[1]==slow),(label,review)
print('ok')
"""


def digest(a):
    return sha(json.dumps(a, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def evidence(r):
    key = r.get("review_key", r.get("part", str(r["intensity"])))
    return [
        r["code"],
        r["actor"],
        r.get("actor_path", key),
        digest(r["plan"]),
        r["review"],
        key,
        digest(r["verdict"]),
        r["review_sha256"],
        r.get("slow_sha256"),
    ]


def verify_remote(rows):
    todo = [evidence(r) for r in rows]
    for offset in range(0, len(todo), 36):
        assert (
            ssh(
                "python3 -c " + shlex.quote(CHECK),
                encode(todo[offset : offset + 36]).encode(),
                timeout=130,
            )
            == "ok"
        )
    print("Author, verdict, model and attachment checks", len(todo), flush=True)


def standard(c, r):
    raw = dict(r)
    raw.setdefault("code", c)
    raw.setdefault("model", MODEL)
    raw.setdefault("approved_on", "V3")
    raw.setdefault("review_sha256", raw["sha256"])
    raw.setdefault("review_offset_ms", 0)
    raw.setdefault("offset_ms", 0)
    if "duration_ms" not in raw:
        raw["duration_ms"] = 1000 * raw["seconds"]
    if "seconds" not in raw:
        raw["seconds"] = raw["duration_ms"] // 1000
    assert raw["code"] == c and raw["model"] == MODEL and raw["idle_sha256"] == DIGEST
    assert raw["verdict"]["seen"] is True and raw["intensity"] == parts(c)[1]
    plan = {str(raw["intensity"]): raw["plan"]}
    assert raw["extensions"] == changed(plan)
    compile_plan(plan, [raw["intensity"]], raw["hold"], raw["seconds"])
    assert sha(Path(raw["video"]).read_bytes()) == raw["sha256"]
    return raw


def history():
    for c, r in read(ROOT / "preserved.json").items():
        assert r["plan"] == KEPT[c]["plan"] and r["verdict"] == KEPT[c]["verdict"]
        yield standard(c, r)
    for c in ORDER:
        for r in records(c):
            yield standard(c, r)
        attempts = [t for session in rounds(c) for t in session["takes"].values()] + series(c)
        for r in sorted(attempts, key=lambda x: x["at"]):
            yield standard(c, r)


def catalog(complete=True):
    output = {c: standard(c, r) for c, r in read(ROOT / "preserved.json").items()}
    for c in ORDER:
        row = best(c)
        if row:
            output[c] = standard(c, row)
    expected = {f"{idx:02}-{n}" for idx in range(1, 37) for n in (20, 50, 80, 100)}
    if complete:
        assert output.keys() == expected
    assert set(output) <= expected and all(r["verdict"]["satisfied"] is True for r in output.values())
    assert len(set(r["sha256"] for r in output.values())) == len(output)
    return dict(sorted(output.items(), key=lambda entry: parts(entry[0])))


def frames(path):
    return sp.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(path),
            "-map",
            "0:v",
            "-pix_fmt",
            "yuv420p",
            "-f",
            "framemd5",
            "-",
        ]
    ).splitlines()


def check_video(r):
    src = Path(r["video"])
    decoded = [f.rsplit(b",", 1)[1] for f in frames(src) if not f.startswith(b"#")]
    assert len(decoded) == r["seconds"] * 24
    if r["approved_on"] == "V3":
        merged = (
            src.parent.parent / "full.mp4"
            if r.get("part") or "series" in r or "ensemble" in r
            else src
        )
        if r.get("editorial"):
            merged = ROOT / "picks" / r["code"] / "full.mp4"
        assert sha(merged.read_bytes()) == r["review_sha256"]
        slow = merged.with_name("slow.mp4")
        assert sha(slow.read_bytes()) == r["slow_sha256"] and stream_hash(slow) == stream_hash(merged)
        if merged != src:
            start = r["review_offset_ms"] * 24 // 1000
            viewed = [f.rsplit(b",", 1)[1] for f in frames(merged) if not f.startswith(b"#")]
            assert viewed[start : start + len(decoded)] == decoded
    return r["sha256"]


if __name__ == "__main__":
    rows = list(history())
    approved = catalog("--partial" not in sys.argv)
    print("Videos", len(rows), "approved", len(approved))
    if "--remote" in sys.argv:
        verify_remote(rows)
    if "--decode" in sys.argv:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(3) as pool:
            hashes = list(pool.map(check_video, approved.values()))
        print("Decoded selections", len(hashes))
