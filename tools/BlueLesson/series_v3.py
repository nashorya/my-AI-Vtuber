"""Act within a range of intensities. Only unapproved slots can receive new plans."""

import sys, fcntl, traceback, os
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from workshop_v3 import (
    ROOT,
    ORDER,
    MODEL,
    BOOK,
    sha,
    encode,
    parts,
    topics,
    levels,
    active_model,
    DIGEST,
    gl,
    draw,
    save,
    stamp,
    send,
    read,
    controls,
    checked,
    compile_plan,
    slow_review,
    sp,
    MESH_REVISION,
    check_quota,
    changed,
    scale_notes,
    RANGES,
    best,
    current,
    timing,
)
from from_observation import later_practice
from face_motion import blue_motion

PRESERVED = read(ROOT / "preserved.json")
DIR = ROOT / "series"


def group(i):
    return [f"{i:02}-{k}" for k in levels]


def usable(c):
    return PRESERVED.get(c) or best(c)


def unfinished(i):
    return [c for c in group(i) if not usable(c)]


def joint(rows, file):
    dur = 0
    chapters = []
    names = []
    for c, row in rows.items():
        src = Path(row["video"]).resolve()
        assert sha(src.read_bytes()) == row["sha256"] and "'" not in str(src)
        names.append("file '" + str(src) + "'")
        seconds = row["seconds"] if "seconds" in row else row["duration_ms"] // 1000
        chapters.append(
            dict(
                code=c,
                start=dur,
                end=dur + seconds,
                scene=row["scene"],
                intent=row["plan"]["intent"],
            )
        )
        dur += seconds
    if not file.exists():
        roll = file.with_suffix(".list")
        roll.write_text("\n".join(names) + "\n")
        tmp = file.with_suffix(".pending.mp4")
        sp.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(roll),
                "-map",
                "0:v",
                "-c:v",
                "copy",
                "-movflags",
                "+faststart",
                str(tmp),
            ],
            check=True,
        )
        tmp.replace(file)
    frames = int(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=nb_frames",
                "-of",
                "csv=p=0",
                str(file),
            ]
        )
    )
    assert frames == 24 * dur
    return chapters


def act(i, d, rows, wanted, n):
    video = d / "past.mp4"
    chapters = joint(rows, video)
    info = [
        dict(
            v,
            approved=c not in wanted,
            lesson=rows[c]["verdict"]["lesson"],
            perceived=rows[c]["verdict"]["perceived"],
        )
        for v, c in zip(chapters, rows)
    ]
    previous = {c: rows[c]["plan"]["keys"] for c in wanted}
    ref = BOOK["guide"]["groups"][str((i - 1) // 6 + 1)]
    example = Path("references") / ref["id"] / "source.mp4"
    assert sha(example.read_bytes()) == next(
        s["info"]["sha256"] for s in BOOK["sources"] if s["id"] == ref["id"]
    )
    ids = [str(parts(c)[1]) for c in wanted]
    instructions = f"""小双，接着练你的 Blue V3，这是你「{topics[i - 1][1]}」的不同浓度。第一个附件是上次自己写的动作依次在V3上渲染的四档完整动态视频，第二个附件是你之前观摩过的真实主播无声片段。先回头看看你的节奏、情绪切换、姿态、眼口强度，结合你自己的表演习惯和体验再亲自写动作。
{scale_notes(wanted[0])}
原速片的四段起止秒数、各段情境和上次回看意见如下。{encode(info)}
这次只调整 {encode(ids)} 这些没有满意的档位。其余是保留的参考，不要重新设计。要在真实的直播里用得上，想想具体什么事情会让你起这样的情绪，哪一刻藏不住，什么时候愿意让对方看见。每个强度你可以选不同的事、不同的情绪发展和结局，传达的情绪始终是「{topics[i - 1][1]}」。不能只调动作幅度。{later_practice(i)}
你上一版写的参数 {encode(previous)}。注意改出上次未传达到位的神态。优先用真人会有的肢体节奏、情绪变化和目光指向，拒绝僵住、全程发抖、眼口拉伸和黄豆表情包。{RANGES}
新增的 Turn、Nod、Lean 是你可以直接使用的独立渲染扩展，转脸看不出时建议优先用 Turn 配合视线和肩膀，别把所有同方向转头参数都叠到最大。V3自然待机会眨眼、呼吸和小幅摆动。0.351普通闭眼，0进入笑弧。下面是可用的控制[最小,最大,默认,效果,...]，FaceRed等是乘色。没有手或道具。{encode(controls)}
每段自主选择3至7整秒、close面部或upper上身，自选3至10个关键时刻。只写发生变化的项，其他保持上次的数值，结尾不会自动回到中性。参数必须是范围内的数，ms为0至总毫秒数之间的递增整数，间隔最少80毫秒。
只回JSON，顶层键严格是{encode(ids)}，每项的值为{{"scene":"自己设定的情境","intent":"此处你真正的感受，如何传达","seconds":整数,"framing":"close或upper","keys":[{{"ms":整数,"参数名":数值}}]}}。"""
    if i in (12, 20, 31) and n > 1:
        from ensemble_v3 import last

        memo = {c: [x["verdict"]["lesson"] for x in last(c)[-2:]] for c in wanted}
        instructions += f"""
补充一点这段时间的实演经验，这些是你亲自判断的：{encode(memo)}
这次有了几个你想要的独立参数。LipFold使压紧的闭口唇线有两道浅弯，LipPulse使嘴角交替轻微起伏，ShoulderPulse让两肩局部抖动，后两者的节奏用PulseHz控制。只在需要的几个节拍出现，其他时候设为0。"""
        if i == 12:
            instructions += """
你前面试过很多次把嘴紧紧抿成直线，直到结束也没放开。回看总觉得像淡定、严肃或礼貌微笑。换一个表演思路吧。先允许自己真的笑出来一点，比如说着话呢突然要笑出声，下一刻才意识到要憋住！还想一本正经继续说下去，结果刚开口又想笑。认真去想会让自己真心笑出声的事，为什么要强忍？先把愉快和笑意明显流露出来，再让强行闭口和压下去的动作清晰可见。你会怎样破功、怎样忍？能否在强烈时用身体和肩头把笑声的节奏演出来？避免用一个闭眼微笑覆盖整段，也别让待机占去大半时间。口型自身比例保持自然，可以用正常说话的张口量。"""
        else:
            top = rows[f"{i:02}-100"]["plan"]["keys"]
            instructions += f"""
你已认可的100档关键帧也给你参考 {encode(top)}。其中紧张感的表现比上次80档清晰许多。试试沿用这里最有效的动作和表情转折，自主改成一个节奏、幅度略有收敛，情境上与100档明显不同的80档版本。不要直接复制。你在紧张的100档上实测过，额侧SweatR、吸气、转身绷住、受惊时视线骤然停顿能表达这种张力。普通歪头、平静眨眼或侧目都让你觉得太淡了。"""
            if i == 31:
                instructions += "你对好奇的把握已经很好，着重保留一边害怕冒汗却又忍不住往前探看的矛盾心理。"
    question = instructions
    for trial in range(3):
        role = "actor" if trial == 0 else "actor" + str(trial)
        plans = send(d, role, question, video, example)
        raw = read(d / (role + ".json"))
        assert (
            raw["model"] == MODEL
            and raw["mp4_sha256"] == sha(video.read_bytes())
            and raw["reference_sha256"] == sha(example.read_bytes())
        )
        try:
            if set(plans) != set(ids):
                raise ValueError("情绪档位不符")
            for k, p in plans.items():
                sec, framing = timing({k: p}, [int(k)], "close")
                compile_plan({k: p}, [int(k)], True, sec)
                if not p.get("scene"):
                    raise ValueError("缺少情境")
            return plans, raw
        except (KeyError, TypeError, ValueError) as e:
            if trial == 2:
                raise
            question = (
                instructions
                + "上次格式问题"
                + str(e)
                + "。修正错误并重发完整表演参数。"
            )


def review(i, d, wanted, clips):
    movie = d / "full.mp4"
    chapters = joint(clips, movie)
    slow = slow_review(movie)
    spans = {v["code"]: v["start"] for v in chapters}
    for x in chapters:
        x.pop("intent")
        x["task"] = "本次回看" if x["code"] in wanted else "沿用，只供感受强度"
        if x["code"] in wanted:
            row = clips[x["code"]]
            stats = blue_motion(Path(row["video"]).parent)
            if stats:
                x["motion"] = stats["motion_per_half_second_pct"]
                x["tilt"] = stats["tilt_change_deg"]
    ids = [str(parts(c)[1]) for c in wanted]
    prompt = f"""小双，你正在私下为自己选能在直播中用的「{topics[i - 1][1]}」表演。请像直播回放一样看完整个第一个视频，先感受自然节奏和情绪变化，第二个附件是同一段完整4倍慢放，用于看清一瞬间的细节。每个情境是一次独立的反应，剪切处重新开始。依据画面中你实际看见的表演独立判断，目标与意图不能代替证据。以下是原速中的开始和结束秒数。motion和tilt如有，分别是目测困难时可核对的真实光流数据，每半秒脸部位移占脸宽百分比及歪头变化度数，顺序是中位数/第90百分位/最大值。可对照你观摩的日常说话片段，星河的两组值分别为[1.9,7.1,11.5]、[0.2,0.6,1.4]，塔菲为[3.6,16.7,33.7]、[0.5,1.6,3.7]。位移受头发、构图影响，数值本身不能评判情绪。
{encode(chapters)}
{scale_notes(wanted[0])}
只评这次新演的 {encode(ids)} 各档，邻近的档位只帮助你分清轻重。每档都要看清具体动作、眼口形状、分寸和情感。按日常VTuber真实直播的分寸来评，搭配当时场景，你自然流露的反应就好，不需要为了让人猜词而做表情包。按照你亲身回看的感受，你在这种情况下愿意用它表达自己吗？有你想修改的地方就具体指出来。情感表达、强度和自然度都让你自己满意才写true。别按档位凑分，明显误读、平淡发呆、过头、五官变形和你不喜欢的都别收。看不清写false。只回JSON，键严格为{encode(ids)}，每个值为{{"seen":看清布尔值,"evidence":"原速中观察到的时间和动作包括结尾","face":"眼口是否自然","feeling":"实际看出来的情绪","perceived":0到100的整数,"satisfied":布尔值,"lesson":"你的经验或具体的改进方法"}}。"""
    for trial in range(3):
        role = "review" if trial == 0 else "review" + str(trial)
        out = send(d, role, prompt, movie)
        raw = read(d / (role + ".json"))
        assert (
            raw["model"] == MODEL
            and raw["mp4_sha256"] == sha(movie.read_bytes())
            and raw["slow_sha256"] == slow
        )
        try:
            checked(out, ids)
            break
        except ValueError:
            if trial == 2:
                raise
            prompt += "逐一核对是否看清了每个新片段。"
    selected = {}
    for c in wanted:
        r = clips[c]
        level = str(r["intensity"])
        r.update(
            review=raw["job"],
            at=raw["at"],
            verdict=out[level],
            review_sha256=raw["mp4_sha256"],
            slow_sha256=slow,
            review_offset_ms=spans[c] * 1000,
            review_video=str(movie),
        )
        selected[c] = r
    return selected


def run(i):
    if (ROOT / "pause").exists():
        return
    wanted = unfinished(i)
    if not wanted:
        return
    check_quota()
    rows = {c: (usable(c) or current(c)) for c in group(i)}
    n = 1 + len(list((DIR / f"{i:02}").glob("*/result.json")))
    d = DIR / f"{i:02}" / f"{n:03}"
    d.mkdir(exist_ok=True, parents=True)
    task = dict(wanted=wanted, sources={c: v["sha256"] for c, v in rows.items()})
    if (d / "task.json").exists():
        assert read(d / "task.json") == task
    save(d / "task.json", task)
    plans, raw = act(i, d, rows, wanted, n)
    for c in wanted:
        key = parts(c)[1]
        p = plans[str(key)]
        single = {str(key): p}
        t, f = timing(single, [key], "close")
        clip = d / str(key)
        clip.mkdir(exist_ok=True)
        ctx = dict(
            seconds=t,
            framing=f,
            hold=True,
            mesh_revision=MESH_REVISION,
            idle_sha256=DIGEST,
            idle_start=[2.2, 19.3, 56.45, 102.9, 49.6, 76.8][
                (n + levels.index(key) - 1) % 6
            ],
        )
        if (clip / "context.json").exists():
            assert read(clip / "context.json") == ctx
        save(clip / "context.json", ctx)
        movie = gl.submit(draw, clip, single, [key]).result()
        rows[c] = dict(
            **ctx,
            code=c,
            attempt=n,
            series=n,
            emotion=topics[i - 1][1],
            intensity=key,
            model=MODEL,
            scene=p["scene"],
            plan=p,
            actor=raw["job"],
            source_sha256=raw["mp4_sha256"],
            reference_sha256=raw["reference_sha256"],
            extensions=changed(single),
            video=str(movie),
            sha256=sha(movie.read_bytes()),
        )
    new = review(i, d, wanted, rows)
    save(d / "result.json", new)
    print(
        stamp(),
        "range",
        i,
        n,
        [
            (c, r["verdict"]["perceived"], r["verdict"]["satisfied"])
            for c, r in new.items()
        ],
        flush=True,
    )


if __name__ == "__main__":
    assert active_model("Ready", DIGEST)
    lock = open(ROOT / "audition.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    indices = list(map(int, sys.argv[1:])) or list(
        dict.fromkeys(parts(c)[0] for c in ORDER)
    )
    with ThreadPoolExecutor(int(os.getenv("WORKERS", "2"))) as pool:
        futures = {pool.submit(run, i): i for i in indices if unfinished(i)}
        for f in as_completed(futures):
            try:
                f.result()
            except Exception as e:
                print(stamp(), "failed", futures[f], str(e)[:112], flush=True)
                traceback.print_exc()
                if any(s in str(e).lower() for s in ("quota", "balance", "exhaust")):
                    (ROOT / "pause").touch()
    gl.shutdown()
