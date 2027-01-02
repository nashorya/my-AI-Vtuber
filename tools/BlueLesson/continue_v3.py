"""Continue just the unresolved Blue expressions. Every approval needs a V3 MP4 review."""

from pathlib import Path
import os as os, sys, fcntl as fcntl, threading, traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from course import (
    results,
    progress,
    read,
    save,
    stamp,
    encode as encode,
    sha,
    send,
    gl,
    draw,
    checked,
    levels as levels,
    topics,
    controls as controls,
    changed,
    compile_plan,
    slow_review,
    sp as sp,
    MESH_REVISION,
    FACE_NOTE as FACE_NOTE,
)
from new_round import check_quota
from idle_v3 import DIGEST, active_model

ROOT = Path("v3")
BASE = ROOT / "base"
RUNS = ROOT / "takes"
PENDING = read(BASE / "pending.json")
KEPT = read(BASE / "accepted-params.json")
BOOK = read(BASE / "observations.json")
MODEL = "gemini-helium-low"
PRIORITY = [
    22,
    14,
    12,
    20,
    21,
    34,
    30,
    19,
    27,
    26,
    3,
    35,
    8,
    16,
    9,
    31,
    2,
    5,
    7,
    11,
    15,
    17,
    23,
    24,
    25,
    28,
    29,
    32,
    33,
]
ORDER = sorted(
    PENDING, key=lambda c: (PRIORITY.index(int(c[:2])), [50, 80, 20, 100].index(int(c[3:])))
)
assert len(KEPT) == 78 and set(KEPT).isdisjoint(PENDING) and len(ORDER) == 66
loglock = threading.Lock()


def parts(c):
    return int(c[:2]), int(c[3:])


def records(c):
    return [read(p) for p in sorted((RUNS / c).glob("*/record.json"))]


def freeze():
    dst = ROOT / "seeds.json"
    if dst.exists():
        return read(dst)
    history = results()
    passed = progress(history)
    by = {r["folder"]: r for r in history}
    seeds = {}
    for c in ORDER:
        idx, level = parts(c)
        if c not in passed:
            continue
        r = by[passed[c]]
        folder = Path(r["folder"])
        context = read(folder / "context.json")
        actor = read(folder / (r["plan_source"] + ".json"))
        plan = r["plans"][str(level)]
        assert actor["model"] == MODEL and actor["answer"][str(level)] == plan
        seconds = context.get("seconds", 5)
        hold = context.get("hold", False)
        compile_plan({str(level): plan}, [level], hold, seconds)
        seeds[c] = dict(
            plan=plan,
            actor=actor["job"],
            source=str(folder),
            seconds=seconds,
            hold=hold,
            framing=context.get("framing", "upper"),
            scene=r.get("scene") or topics[idx - 1][2],
        )
    save(dst, seeds)
    return seeds


def review_text(c, info):
    idx, level = parts(c)
    intent = info["plan"]["intent"]
    return f"""小双，这是你自己用新 Blue V3 演出来的完整无声表演。第一个附件是原速{info["seconds"]}秒的 Live2D 录像，第二个是相同画面的4倍慢放，帮助核对一闪而过的细节。只按原速判断节奏。先仔细看完整动作，描述眼神、表情和上半身的前后变化。再结合直播当时的情境，自己决定是否满意。情境：{info["scene"]}。你想传达的是「{topics[idx - 1][1]}」内心强度{level}/100。你演之前的想法：{intent}。这些是意图，不能代替画面证据。
你已看过真实主播如何把握分寸。20是刚刚流露、旁人结合情境能察觉的微小反应，50是清楚的日常表达，80很强烈，100是当时你最强的一刻。浓度与五官几何幅度分开判断。眼睛嘴巴保持原有比例，注意收放和余韵。V3有自然呼吸和眨眼，普通眨眼不等于笑。请用自己的标准，是否愿意在这个场景用它？情绪、程度和自然度都满意才保留，明显读错、太淡、过头、变形、或你自己不喜欢就说不满意，具体说下一次动哪儿。不要猜画面、不凑分。
只回JSON {{"{level}":{{"seen":是否清楚看到完整录像的布尔值,"evidence":"原速片的具体时间点和可见动作，含结尾","face":"眼口形状是否自然","feeling":"真正读出的情绪","perceived":你实际感到的浓度整数0到100,"satisfied":是否满意的布尔值,"lesson":"保留理由或你想如何具体重做"}}}}。"""


def perform(c, n, info):
    idx, level = parts(c)
    folder = RUNS / c / f"{n:03}"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / "record.json"
    if dest.exists():
        return read(dest)
    context = dict(
        hold=info["hold"],
        seconds=info["seconds"],
        framing=info["framing"],
        mesh_revision=MESH_REVISION,
        idle_sha256=DIGEST,
        idle_start=info.get("idle_start", 0),
    )
    instruction = dict(**info, **{k: v for k, v in context.items() if k not in info})
    if (folder / "task.json").exists():
        assert read(folder / "task.json") == instruction
    save(folder / "task.json", instruction)
    save(folder / "context.json", context)
    plan = {str(level): info["plan"]}
    movie = gl.submit(draw, folder, plan, [level]).result()
    slow = slow_review(movie)
    text = review_text(c, info)
    for j in range(3):
        role = "review" + (str(j) if j else "")
        candidate = send(folder, role, text, movie)
        try:
            verdict = checked(candidate, [level])[str(level)]
            break
        except ValueError:
            if j == 2:
                raise
            text += "请确认你能看到原片，再检查字段，确实没看清请如实写。"
    raw = read(folder / (role + ".json"))
    assert (
        raw["model"] == MODEL
        and raw["mp4_sha256"] == sha(movie.read_bytes())
        and raw["slow_sha256"] == slow
    )
    out = dict(
        **instruction,
        code=c,
        emotion=topics[idx - 1][1],
        intensity=level,
        model=MODEL,
        at=raw["at"],
        verdict=verdict,
        review=raw["job"],
        video=str(movie),
        sha256=raw["mp4_sha256"],
        slow_sha256=slow,
        extensions=changed(plan),
        attempt=n,
    )
    save(dest, out)
    with loglock:
        print(
            stamp(),
            c,
            n,
            out["emotion"],
            verdict["satisfied"],
            verdict["perceived"],
            verdict["feeling"][:42],
            flush=True,
        )
    return out


def seed(c):
    if c not in seeds or records(c):
        return
    check_quota()
    perform(c, 0, seeds[c])


def run_many(fn, codes, workers=3):
    with ThreadPoolExecutor(workers) as pool:
        futures = [pool.submit(fn, c) for c in codes]
        for f in as_completed(futures):
            try:
                f.result()
            except Exception:
                traceback.print_exc()


if __name__ == "__main__":
    assert active_model("Ready", DIGEST)
    seeds = freeze()
    run_many(seed, sys.argv[1:] or ORDER)
    gl.shutdown()
