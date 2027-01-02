"""Give Helium two distinct interpretations to rehearse and compare in full motion."""

import fcntl
from functools import lru_cache
import os
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import traceback
from continue_v3 import (
    BOOK,
    ROOT,
    ORDER,
    MODEL,
    KEPT,
    gl,
    draw,
    send,
    read,
    sha,
    encode,
    save,
    stamp,
    levels as levels,
    check_quota,
    parts,
    records,
    changed,
    checked,
    topics,
    controls,
    compile_plan,
    slow_review,
    MESH_REVISION,
    active_model,
    DIGEST,
    sp,
)
from trajectory import displacement
from perform import timing
from from_observation import later_practice
from idle_v3 import sample

AUD = ROOT / "auditions"


def rounds(c):
    return [read(p) for p in sorted((AUD / c).glob("*/result.json"))]


@lru_cache(maxsize=512)
def load_session(path, mtime):
    return read(path)


def series(c):
    clips = [
        s[c]
        for path in sorted((ROOT / "series" / c[:2]).glob("*/result.json"))
        if c in (s := read(path))
    ]
    for run in sorted((ROOT / "ensemble").glob("*/*/result.json")):
        take = load_session(run, run.stat().st_mtime_ns)
        if c in take:
            clips.append(take[c])
    choice = ROOT / "picks" / c / "result.json"
    if choice.exists():
        edit = read(choice)
        if edit["accepted"]:
            r = edit["accepted"]
            assert r["verdict"]["satisfied"] is True and r["review_key"] == edit["answer"]["keep"]
            clips.append(r)
    return sorted(clips, key=lambda r: r["at"])


def best(c):
    for r in records(c):
        if r["verdict"]["satisfied"]:
            return r
    for session in rounds(c):
        if session["approved"]:
            return session["takes"][session["approved"]]
    for r in series(c):
        if r["verdict"]["satisfied"]:
            return r
    return None


def current(c):
    prior = rounds(c)
    plays = series(c)
    if plays and (not prior or plays[-1]["at"] >= prior[-1]["at"]):
        return plays[-1]
    if prior:
        s = prior[-1]
        return s["takes"][s["prefer"]]
    log = records(c)
    if not log:
        raise ValueError(c + " missing initial review")
    return log[-1]


def drift(movie, seconds):
    return displacement(Path(movie), 1, seconds)[0]


def previous(c):
    return [
        [r["attempt"], r["verdict"]["perceived"], r["verdict"]["lesson"][:120]]
        for r in (records(c) + [r for s in rounds(c) for r in s["takes"].values()])[-5:]
    ]


def goal(c):
    idx, l = parts(c)
    return f"练习第{idx}项「{topics[idx - 1][1]}」，内心浓度{l}/100。原情境是{topics[idx - 1][2]}。"


def scale_notes(c):
    idx, k = parts(c)
    g = BOOK["guide"]
    detail = g["groups"][str((idx - 1) // 6 + 1)]["note"]
    return f"""沿用你观摩 VTuber 原片后自己记下的四档标准 {encode(g["scale"])}
你对这一类情境记下的是“{detail}”。你总结的回落方法“{g["recovery"]}”。例子只说明时间和幅度，具体情感由你自己拿捏。还原你在直播时真实会做的反应。请分清在场的感受、峰值时观众能否读出，以及整体松紧是否自然。表情的档位看具体情境里最能传达的那个瞬间，不用几秒钟的平均位移衡量；正常说话时无需每一帧都把感受写在脸上。"""


def schedule(n):
    base = [(2.1, 33.1), (6.95, 56.45), (48.15, 38.8), (73.12, 93.4), (102.3, 22.0)]
    return base[(n - 1) % len(base)]


RANGES = """V3近景宽472px。用模型网格实测，单独从零拉到底：AngleX=45双眼中心才移约11px，AngleY=30只上移约7px，AngleZ=30实际歪头16度，BodyAngleZ=10会明显侧倾并横移约59px。EyeBallX/Y=1相对眼眶只移约6至7px，LookX/Y可补充几像素；视线移动0.2只是一像素。不要同时过量偏转眼球与脸。BrowLY/RY=-1只下移4px，BrowNear=1至多下移36px，BrowVisible只透出眉毛，不会自动靠近眼睛。原嘴型小，负MouthForm张嘴趋于小圆点，微张口常看不清。Press与LipTuck只在MouthOpenY接近0时生效；默认闭嘴含笑。大情绪不宜依赖几个像素的口眼细节，脸、头颈姿态、动作速度、呼吸起落与停顿合在一起才能传出来。越强烈越要让观众有时间看到关键反应，别急着回待机；越轻微越需要精准，克制的细节也要能看到。不要用拉大眼睛、挤嘴或剧烈晃动替代真实情感。"""


def next_cue(c, n):
    idx, k = parts(c)
    ranges = {p: v[:3] + [v[3]] for p, v in controls.items() if len(v) >= 4}
    for p, v in controls.items():
        if p not in ranges:
            ranges[p] = v
    return f"""
在你做完判断之后，如果两条都不满意，请趁着刚看完，自主按你刚才的心得另写两条下一次试演的参数放入额外字段next。可以对原来的表演做精准修改，也可以换新场景重来，别重演相同错误。每条独立构思，演同一档「{topics[idx - 1][1]}」{k}。若任一满意则next为null。以真实观察为准，是否要写下一次与这次评价无关。
控制表[最小,最大,默认,效果]，FaceRed等是乘色，0.351原生闭眼，0笑弧；保持睁眼会有V3自然眨眼，无需每帧写。{encode(ranges)}
{RANGES}
next若有则为对象，键A和B，值各为{{"scene":"具体情境","intent":"心情和演法","seconds":3到8的整数,"framing":"close或upper","keys":[{{"ms":整数,"参数名":数值}}]}}。一段3到10个时刻，ms从0到总毫秒间隔至少80递增，未写的参数继承，结尾保持。只写改变项，省去默认值。"""


def validate(plans):
    if not isinstance(plans, dict) or set(plans) != {"A", "B"}:
        raise ValueError("必须同时有A和B")
    for p in plans.values():
        t, f = timing({"1": p}, [1], "close")
        compile_plan({"1": p}, [1], True, t)
        if not p.get("scene"):
            raise ValueError("缺情境")
    if plans["A"]["keys"] == plans["B"]["keys"]:
        raise ValueError("需要两种不同表达")
    return plans


def make_prompt(c, n, prior):
    idx, l = parts(c)
    ref = BOOK["guide"]["groups"][str((idx - 1) // 6 + 1)]["note"]
    example = KEPT.get(f"{idx:02}-50") or next(
        (row for code, row in KEPT.items() if parts(code)[0] == idx), None
    )
    note = example["verdict"]["lesson"] if example else ""
    hint = {
        12: "忍住笑和没表情不同。先看出好笑，随即努力压住，末尾依旧有一点藏不住的笑意。眼眸的笑、压嘴角、忍不住的轻颤怎么配合？",
        14: "坚决锁定一个具体目标，屏住呼吸盯着细节，别把上眼皮垂成打瞌睡。怎样借助眼球追踪、前倾、抿嘴、眉骨与下眼睑呈现清醒的聚焦？",
        20: "紧张是等一个还没发生的结果。保持警觉，呼吸憋住再放，不是疑惑犯困。试试怎样让观众看到努力掩饰的小动作。",
        21: "担心的是对面的人，有关切和挂心。用探看、内眉提起、欲言又止等表达牵挂的方向，别脱离关心的对象。",
        22: "突然要救场。先让直播时原本正常的状态存在，再经历出错、急着找答案或解释的变化。情绪高时需要眼神失去从容、内眉高挑皱在一起、上下身的重心快速转移、说不出话的呼吸。别在前半秒做完后微笑待机，别乱晃。",
        34: "两种感受有因果，谁先浮现在脸上？让人辨出不愿认输的较劲和意识到对方很厉害后的真心佩服。不要只是突然不开心再咧嘴笑。",
    }.get(idx, topics[idx - 1][3])
    blink = []
    model = active_model("Ready", DIGEST)
    for start in schedule(n):
        blink.append([j / 10 for j in range(81) if sample(model, start + j / 10)["EyeLOpen"] < 0.55])
    return f"""小双，继续私下调试，你来当自己的表演者和导演。{goal(c)}
{scale_notes(c)}
你自己选两个有生活细节的具体瞬间，分别试两种新演法，目标情绪和档位固定。它们各自是完整的表演，不是接着演的上下半段。这次是真实直播里你会让观众看到的自然反应。{hint}
附件是你最近一次不满意的完整原速录像，情境“{prior["scene"]}”。你的回看判断：{encode(prior["verdict"])}。最近自己的调整记录：{encode(previous(c))}。测得原片发色区域相对开头每半秒横移像素（正为右，头发也会影响）：{encode(drift(prior["video"], prior["seconds"]))}。对照你上次写入的参数：{encode(prior["plan"])}
你观摩其他主播时记下 {ref} 同一类表情之前得到的经验：{note}。{later_practice(idx)}
你不必拘泥于旧方案。面对上一版的具体问题，一条可以修正失误，另一条试真正不同的节奏、姿态和内心变化。要在观众看得见的时间段保留关键表情，让小动作也有指向。V3有自然待机轻晃、眨眼、发丝和呼吸，眼睛写1就有自然眨眼，0.351已闭合，0为笑弧。两条前8秒自然眨眼大致时间分别为 {encode(blink)}。如额外做快眨，注意关键帧间是渐变，先保留睁眼一帧，再花80到180毫秒落睑、睁开。一个慢眨可能被看成困倦。不要以为微微移动原生角度就能在画面看清。眉毛常被刘海盖住，新增BrowVisible可让眉线自然透过刘海，看不到眉眼时可以尝试。上一次瞳孔缩太小或嘴巴形变过度的问题不要重犯。嘴角和眼眶的扩展极值已经减弱，保持Blue的五官比例。
{RANGES}
近景想让动作明显时，一条试结合身体整体姿态的大变化，另一条试眉眼嘴集中着力、气息和节奏上的变化。注意别在开头一下动完，后面慢慢没表情。根据这一次的真实感受来写，不必写满每秒，也不要把每个部位都推到最大值。
你可以用的真实参数[下限、上限、默认、效果、方向]如下，FaceRed/Green/Blue是面部颜色乘数。没有手、道具或音频。{encode(controls)}
每条可选3到8整秒和close脸部近景或upper上半身，自选3到13个时刻。时间ms是从0到总时长毫秒的整数，必须递增且间隔至少80ms。只写要变动的项，其余继承，结尾保持，不自动复原。避免复制整表。只回JSON，键为A和B，值各为 {{"scene":"现场发生的具体事情","intent":"心情和新的演法","seconds":整秒数,"framing":"close或upper","keys":[{{"ms":整数,"参数名":数值}}]}}。"""


def run_design(c, n, prev, folder):
    # A self-directed revision, written by the reviewer while watching the previous performance.
    if n > 1 and "series" not in prev and not list(folder.glob("actor*")):
        session = rounds(c)[-1]
        proposals = session.get("next")
        if proposals:
            try:
                return validate(proposals), session["review"]
            except (KeyError, TypeError, ValueError):
                pass
    text = make_prompt(c, n, prev)
    movie = Path(prev["video"])
    assert sha(movie.read_bytes()) == prev["sha256"]
    for i in range(3):
        role = "actor" if not i else f"actor{i}"
        plans = send(folder, role, text, movie)
        raw = read(folder / (role + ".json"))
        assert raw["model"] == MODEL and raw["mp4_sha256"] == prev["sha256"]
        try:
            return validate(plans), raw["job"]
        except (TypeError, KeyError, ValueError) as err:
            if i == 2:
                raise
            text = (
                make_prompt(c, n, prev)
                + "上次格式校验问题："
                + str(err)
                + "请自己纠正并同时返回两条完整方案。原方案"
                + encode(plans)
            )


def recording(c, n, plans, job, folder, prev):
    idx, level = parts(c)
    result = {}
    for part, start in zip("AB", schedule(n)):
        d = folder / part
        d.mkdir(exist_ok=True)
        p = plans[part]
        t, f = timing({"1": p}, [1], "close")
        context = dict(
            seconds=t,
            framing=f,
            idle_sha256=DIGEST,
            idle_start=start,
            hold=True,
            mesh_revision=MESH_REVISION,
        )
        if (d / "context.json").exists():
            assert read(d / "context.json") == context
        save(d / "context.json", context)
        movie = gl.submit(draw, d, {str(level): p}, [level]).result()
        result[part] = dict(
            **context,
            code=c,
            attempt=n,
            part=part,
            emotion=topics[idx - 1][1],
            intensity=level,
            plan=p,
            actor=job,
            source=prev["video"],
            source_sha256=prev["sha256"],
            model=MODEL,
            scene=p["scene"],
            extensions=changed({str(level): p}),
            video=str(movie),
            sha256=sha(movie.read_bytes()),
            drift=drift(movie, t),
        )
    clip = folder / "full.mp4"
    if not clip.exists():
        (folder / "roll.txt").write_text("file 'A/full.mp4'\nfile 'B/full.mp4'\n")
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
                "1",
                "-i",
                str(folder / "roll.txt"),
                "-map",
                "0:v",
                "-c:v",
                "copy",
                "-movflags",
                "+faststart",
                str(folder / "tmp.mp4"),
            ],
            check=True,
        )
        (folder / "tmp.mp4").rename(clip)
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
                str(clip),
            ]
        )
    )
    assert frames == 24 * sum(t["seconds"] for t in result.values())
    return result, clip


def assess(c, cuts, movie, folder):
    idx, k = parts(c)
    slow = slow_review(movie)
    spans = []
    t = 0
    for p in "AB":
        r = cuts[p]
        end = t + r["seconds"]
        spans.append(
            f"{p} 原速第{t}至{end}秒，慢放第{t * 4}至{end * 4}秒。情境“{r['scene']}”。你当时的意图“{r['plan']['intent']}”。发色位移{r['drift']}。"
        )
        t = end
    prompt = (
        goal(c)
        + f"""
小双，这是你给自己创作的两条独立演法。请亲眼看第一条附件的完整原速录像（总长{t}秒，先A后B，剪切处是重新开始），第二条附件是原封不动的同一段4倍慢放，仅用来查看短暂的眼口、视线和头部动作。节奏看原速。哪些感受自然地传达出来了？回看后，哪条你会愿意在当时用？两条都不合适可以都重做。请结合你想表达的情境、感情浓度和从主播观摩时学到的分寸，自己做决定。{scale_notes(c)}
强度是感受，不是五官形变或满意度。不要把抖动当有感情，谨防把强度不符、发呆、过度变形或演错情绪的动作选中。意图只是帮助你核对，按画面独立判断。
以下为当时的情境及你的想法。末尾发色位移是从片中每半秒测得的发色区域横移像素（正为右，宽472px），只帮助定位动作，不代表情绪、转角或眼神。
"""
        + "\n".join(spans)
        + """
请按顺序给A、B各自独立的判断，包括真实观察到的时间、眼睛和嘴是否自然，情绪、浓淡是否合适，自己是否满意和经验。prefer填相对较好的一条，即使两条都不满意也请选出可继续改的一条。不预设一定保留，只有自己真心满意才写true。只回JSON {"A":{"seen":布尔,"evidence":"本段的时间点和实际动作，含结束","face":"眼口是否自然","feeling":"从画面读到的情感","perceived":0到100整数,"satisfied":布尔,"lesson":"原因与心得"},"B":{相同字段},"prefer":"A或B"}"""
    )
    prompt += (
        "\n在给出独立判断后需要调整时，请参考这一轮你实际写的动作，看看哪些部位已经用过力，仍不明显。不要机械重复同一个方法。"
        + encode({p: cuts[p]["plan"]["keys"] for p in "AB"})
    )
    prompt += next_cue(c, cuts["A"]["attempt"] + 1)
    for i in range(3):
        role = "review" if not i else f"review{i}"
        answer = send(folder, role, prompt, movie)
        raw = read(folder / (role + ".json"))
        assert (
            raw["model"] == MODEL
            and raw["mp4_sha256"] == sha(movie.read_bytes())
            and raw["slow_sha256"] == slow
        )
        try:
            checked({p: answer[p] for p in "AB"}, ["A", "B"])
            if answer["prefer"] not in ["A", "B"]:
                raise ValueError("prefer必须选择A或B")
            break
        except (ValueError, KeyError, TypeError):
            if i == 2:
                raise
            prompt += "请核对两段是否都真的看清，并检查每个字段。"
    choices = []
    for p in "AB":
        cuts[p].update(
            verdict=answer[p],
            review=raw["job"],
            at=raw["at"],
            review_sha256=raw["mp4_sha256"],
            slow_sha256=slow,
            review_offset_ms=0 if p == "A" else cuts["A"]["seconds"] * 1000,
        )
        if answer[p]["satisfied"]:
            choices.append(p)
    pick = answer["prefer"]
    accepted = pick if pick in choices else choices[0] if choices else None
    return dict(
        takes=cuts,
        prefer=pick,
        approved=accepted,
        at=raw["at"],
        review=raw["job"],
        next=None if accepted else answer.get("next"),
    )


def audition(c):
    if best(c):
        return
    prev = current(c)
    n = len(rounds(c)) + 1
    d = AUD / c / f"{n:03}"
    d.mkdir(exist_ok=True, parents=True)
    check_quota()
    plans, job = run_design(c, n, prev, d)
    cuts, movie = recording(c, n, plans, job, d, prev)
    if n > 1 and job == rounds(c)[-1]["review"]:
        for v in cuts.values():
            v.update(
                source=str(d.parent / f"{n - 1:03}" / "full.mp4"),
                source_sha256=rounds(c)[-1]["takes"]["A"]["review_sha256"],
                actor_path="next." + v["part"],
            )
    result = assess(c, cuts, movie, d)
    save(d / "result.json", result)
    print(
        stamp(),
        "decision",
        c,
        n,
        result["approved"],
        [r["verdict"]["perceived"] for r in cuts.values()],
        flush=True,
    )


def batch(queue, workers):
    with ThreadPoolExecutor(workers) as pool:
        remaining = iter(queue)
        pending = {}
        while True:
            while len(pending) < workers and not (ROOT / "pause").exists():
                c = next(remaining, None)
                if c is None:
                    break
                if best(c):
                    continue
                pending[pool.submit(audition, c)] = c
            if not pending:
                break
            future = next(as_completed(pending))
            c = pending.pop(future)
            try:
                future.result()
            except Exception as error:
                print(stamp(), "failed", c, type(error).__name__, str(error)[:250], flush=True)
                traceback.print_exc()
                if any(term in str(error).lower() for term in ("balance", "quota", "exhaust")):
                    (ROOT / "pause").touch()


if __name__ == "__main__":
    assert active_model("Ready", DIGEST)
    lock = open(ROOT / "audition.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    targets = sys.argv[1:] or [c for c in ORDER if records(c)]
    batch(targets, int(os.getenv("WORKERS", "3")))
    gl.shutdown()
