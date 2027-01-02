"""One retrospective viewing per outstanding intensity. No implied selection."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import fcntl, traceback
from ensemble_v3 import last
from series_v3 import joint
from workshop_v3 import (
    ROOT,
    ORDER,
    MODEL,
    parts,
    read,
    save,
    sha,
    send,
    checked,
    encode,
    stamp,
    scale_notes,
    best,
    check_quota,
    slow_review,
)

DIR = ROOT / "picks"


def slate(c):
    goal = parts(c)[1]
    past = last(c)
    assert not any(r["verdict"]["satisfied"] for r in past)
    # Always show a variety of tempos, framings and dates. Do not sort the screening by ratings.
    order = sorted(past, key=lambda r: (abs(r["verdict"]["perceived"] - goal), -r["attempt"]))
    pool = [past[-1]]
    criteria = [
        lambda r: r["framing"] != pool[0]["framing"],
        lambda r: r["seconds"] != pool[0]["seconds"],
        lambda r: True,
    ]
    for f in criteria:
        options = [r for r in order if r not in pool]
        if not options:
            break
        pool.append(next((r for r in options if f(r)), options[0]))
    return dict(zip("ABCD", sorted(pool, key=lambda r: r["at"])))


def run(c):
    d = DIR / c
    if (ROOT / "pause").exists() or best(c) or (d / "result.json").exists():
        return
    d.mkdir(exist_ok=True, parents=True)
    check_quota()
    rows = slate(c)
    movie = d / "full.mp4"
    cuts = joint(rows, movie)
    slow = slow_review(movie)
    for v in cuts:
        r = rows[v["code"]]
        v.pop("intent")
        v["before"] = r["verdict"]["lesson"]
    goal = parts(c)[1]
    prompt = f"""小双，这是一次完整的私下选片和复盘，针对你自己「{rows["A"]["emotion"]}」内心浓度{goal}这一档。我们把你不同时间、不同情境亲自写出来的几种演法原封不动接起来了。之前单独看时你对它们都不满意。现在一起看，找出真正传达到的细节、哪里一再跑偏、下一步该试什么。没有必须选中的数量，全部重做也完全可以。
第一个视频为整段原速，第二个为完全相同的4倍慢放。每个小片段在自己特定的当时情境中发生，各自独立，剪切处重新开始。原速起止秒数和你之前的具体意见如下，先看清真实录像再判断。{encode(cuts)}
{scale_notes(c)}
逐条说明你看到的具体过程和眼口是否自然、情感是否真切、分寸是否合适。只有你这次回看后确实对它在这个场景中表达该情绪和强度的效果满意，自己愿意用，并且能具体说明为什么改变了之前意见时，才可以选择保留。只能说哪种较好、适合其他情绪或仍想调整时一律不算满意。看不清要说看不清，别为了过关敷衍。
只回一个JSON对象。{encode(list(rows))}每个键的值都是{{"seen":清楚看完的布尔值,"evidence":"有时间点的真实动作与结尾","face":"眼口和头身的自然程度","feeling":"实际读出的情感","perceived":读出的强度整数0至100,"satisfied":自己是否满意的布尔值,"lesson":"为何仍需重做，或原先不满意之处现在如何看、有何新证据"}}。同一对象另含"keep"键填你明确满意且决定保留的一段编号，没满意则填null；"direction"键写你作为导演的具体决定，措辞直接，如果没选上，请针对这几次的录像给出一个你希望尝试的不同思路或还缺什么控制，能复用哪几个时间段。"""
    role = "review"
    answer = send(d, role, prompt, movie)
    raw = read(d / "review.json")
    assert (
        raw["model"] == MODEL
        and raw["mp4_sha256"] == sha(movie.read_bytes())
        and raw["slow_sha256"] == slow
    )
    checked({p: answer[p] for p in rows}, list(rows))
    pick = answer.get("keep")
    result = dict(
        code=c,
        review=raw["job"],
        review_sha256=raw["mp4_sha256"],
        slow_sha256=slow,
        at=raw["at"],
        cuts=cuts,
        files={k: r["sha256"] for k, r in rows.items()},
        answer=answer,
        accepted=None,
    )
    if isinstance(pick, str) and pick in rows and answer[pick]["satisfied"] is True:
        earlier = rows[pick]
        item = dict(earlier)
        item.update(
            verdict=answer[pick],
            review=raw["job"],
            review_sha256=raw["mp4_sha256"],
            slow_sha256=slow,
            review_key=pick,
            review_offset_ms=next(v["start"] for v in cuts if v["code"] == pick) * 1000,
            at=raw["at"],
            actor_path=earlier.get("actor_path", earlier.get("part", str(goal))),
            editorial=pick,
            original_review=earlier["review"],
            review_video=str(movie),
        )
        result["accepted"] = item
    save(d / "result.json", result)
    print(
        stamp(),
        c,
        "selected",
        pick if result["accepted"] else None,
        answer.get("direction", "")[:44],
        flush=True,
    )


if __name__ == "__main__":
    lease = open(ROOT / "audition.lock", "w")
    fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with ThreadPoolExecutor(2) as pool:
        futures = {pool.submit(run, c): c for c in ORDER if not best(c)}
        for f in as_completed(futures):
            try:
                f.result()
            except Exception as e:
                print("failed", futures[f], str(e)[:104])
                traceback.print_exc()
                if "balance" in str(e) or "quota" in str(e).lower():
                    (ROOT / "pause").touch()
