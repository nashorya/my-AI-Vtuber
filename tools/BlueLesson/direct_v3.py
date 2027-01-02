"""Respond to the actual editing notes, without redefining the requested feeling."""

import fcntl, sys, traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from workshop_v3 import (
    ROOT,
    AUD,
    ORDER,
    MODEL,
    sha,
    read,
    save,
    encode,
    stamp,
    parts,
    topics,
    controls,
    send,
    recording,
    validate,
    rounds,
    checked,
    slow_review,
    best,
    gl,
    check_quota,
    scale_notes,
)
from edit_v3 import DIR
from ensemble_v3 import last
from idle_v3 import active_model, DIGEST


def act(c, n, d, notes, reference):
    idx, k = parts(c)
    archive = {r["sha256"]: r for r in last(c)}
    takes = {p: archive[h] for p, h in notes["files"].items()}
    footage = {p: r["plan"]["keys"] for p, r in takes.items()}
    reports = [
        dict(
            name=v["part"],
            feeling=v["verdict"]["feeling"],
            lesson=v["verdict"]["lesson"],
        )
        for r in rounds(c)
        if r.get("directed")
        for v in r["takes"].values()
    ]
    brief = f"""小双，你刚复盘了自己在不同情境下演的「{topics[idx - 1][1]}」{k}档。你是本次的导演，附件是当时看到的四条原速录像组成的原片，对应的起止秒数如下。{encode(notes["cuts"])}
这是你自己看完后的明确导演意见：{notes["answer"]["direction"]}
四段的真实关键帧都在这里，可根据你希望复用的时间点取自己要的部分。每个片段内的ms从0起算。{encode(footage)}
{scale_notes(c)}
请根据自己的复盘做出两种不同的新演法，表达同一档、同一种情感。A把刚才你说的修改办法具体落实到参数，想复用的骨架可以从上面原稿中提取再亲自改。B完全靠你自己的想法，选一个最能让你产生这种强度的具体直播情境，演得有生命力，让关键处的眼神、头肩和嘴部变化都能清晰看见。动作时机要符合真实反应。要么长时间平嘴、要么一直笑着都很难传达复杂情感。看清你需要的分寸，克制时也别退到脸上什么都没有，激动时靠情绪的起伏和身体的节奏，不靠拉大五官。保持原来的眼睛和嘴巴比例。
最近按这个思路实演得到的补充经验 {encode(reports[-4:])}。
每段自己选择4至7整秒，framing填close胸部以上的近景或者upper上身。建议有意识地使用近景。V3会自然呼吸眨眼。原生眼睑0.351自然闭合，0笑弧。控制表[下限,上限,默认,效果]如下，三种Face颜色是乘数。{encode(controls)}
特别注意Press只能将嘴唇压成直线；要在压紧时看见嘴角运动可考虑写LipCurve和LipSlant。ShrugL、ShrugR可明确带动左右肩外侧，适合做快速的耸起、微抖、卸力和呼吸。Tremor仅有几像素。看清想法是否能在这些像素里传达，别把关键变化压到一两帧里。自选4到14个时间点，ms是0到总毫秒之间的整数，至少间隔80毫秒，关键帧之间一直渐变。省略保持项，结尾保持。只回JSON，键A和B，值各为{{"scene":"具体发生了什么","thought":"心里冒出的那句话","intent":"内心和表演设计","seconds":整秒数,"framing":"close或upper","keys":[{{"ms":整数,"参数名":数值}}]}}。"""
    if idx == 12:
        brief += """
你在几次复盘里提出的嘴角短促抽动和肩膀震颤，这次已经有新的独立控制。LipFold给抿紧的唇线加上很浅的两道压弯，LipPulse轻微交替起落两侧嘴角，ShoulderPulse局部颤肩，和晃动整张脸的Tremor分开。这些都由你自己控制振幅、出现和消退；PulseHz设为1至5之间的常量调节频率。你可以试着真把担心一开口就笑出来的气息憋在喉咙里。注意只抿唇会演成严肃或生气，只做弯弯笑眼又会像平常温柔微笑。想笑的感觉能在哪一拍看出来，强忍的感觉又在哪里？别压到只剩呆站，眼口不过分变形。可以试试让一种状态流露、另一种随即打断，甚至没完全藏好就露馅。"""
    elif idx in (20, 31):
        brief += """
注意你之前过度依赖微调眉眼，而Blue模型的天然样子过于淡定，几次回看你自己都觉得像放空或纯好奇。试试用身体明显的空间、节奏变化和停顿传达紧张感，真正拉开松弛状态与紧张时刻的距离。新增ShoulderPulse和LipPulse可独立控制短促肩颤和闭口时嘴角微颤，和Tremor分开，PulseHz设为1至5之间的常量调节频率，LipFold使抿紧的唇线有轻微压弯。你自己决定使用。"""
    prompt = brief
    for j in range(3):
        role = "actor" if not j else "actor" + str(j)
        p = send(d, role, prompt, reference)
        raw = read(d / (role + ".json"))
        assert raw["model"] == MODEL and raw["mp4_sha256"] == notes["review_sha256"]
        try:
            return validate(p), raw["job"]
        except (TypeError, ValueError, KeyError) as e:
            if j == 2:
                raise
            prompt = brief + "请修正上次的格式问题：" + str(e) + "。"


def assess(c, d, cuts, movie):
    slow = slow_review(movie)
    idx, k = parts(c)
    a = cuts["A"]["seconds"]
    total = a + cuts["B"]["seconds"]
    info = {
        p: dict(scene=v["scene"], thought=v["plan"].get("thought", ""))
        for p, v in cuts.items()
    }
    prompt = f"""小双，请亲自回看刚才你按自己复盘意见做的两次新尝试。这两条都是「{topics[idx - 1][1]}」，你内心的感情强度为{k}/100。附件为完整原速录像，A是0至{a}秒，B是{a}至{total}秒，其次是全部帧的四倍慢放。中间的切换是换了一次演法，各自独立。节奏以原速为准。只给你当时的场景和你想说的话 {encode(info)}
{scale_notes(c)}
以你真实的直播需求为准，哪一段在当时的语境里能让你满意地表达自己？先看仔细，从你本人的感觉判断画面上的表情与情绪分寸是否自然准确。按看到的表情独立决定是否满意。只相对好一些但表错情、不够或过头、平淡发呆、眼口变形、或你不喜欢的就说不满意。可以都不要。只回JSON，A和B各有下列字段 {{"seen":是否确实看清本段的布尔值,"evidence":"实际看见的时间点和神态变化，包含结尾","face":"眼口形态和自然度","feeling":"实际读出的感情","perceived":感觉到的强度0至100的整数,"satisfied":自己是否满意的布尔值,"lesson":"原因或具体还要怎样改"}}。另外给出prefer为你觉得最有用的一条A或B，prefer本身不算满意。"""
    for j in range(2):
        role = "review" if not j else "review" + str(j)
        answer = send(d, role, prompt, movie)
        raw = read(d / (role + ".json"))
        assert (
            raw["model"] == MODEL
            and raw["mp4_sha256"] == sha(movie.read_bytes())
            and raw["slow_sha256"] == slow
        )
        try:
            checked({p: answer[p] for p in "AB"}, ["A", "B"])
            break
        except (ValueError, KeyError, TypeError):
            if j == 1:
                raise
            prompt += "请重新检查你是否看清两个片段，并按指定格式输出。"
    for p in "AB":
        cuts[p].update(
            verdict=answer[p],
            review=raw["job"],
            at=raw["at"],
            review_sha256=raw["mp4_sha256"],
            slow_sha256=slow,
            review_offset_ms=0 if p == "A" else a * 1000,
        )
    good = [p for p in "AB" if answer[p]["satisfied"] is True]
    preferred = answer.get("prefer")
    return dict(
        takes=cuts,
        directed=True,
        at=raw["at"],
        review=raw["job"],
        prefer=preferred if preferred in ("A", "B") else "A",
        approved=preferred if preferred in good else good[0] if good else None,
    )


def run(c):
    if best(c) or (ROOT / "pause").exists():
        return
    check_quota()
    notes = read(DIR / c / "result.json")
    reference = DIR / c / "full.mp4"
    assert sha(reference.read_bytes()) == notes["review_sha256"]
    n = len(rounds(c)) + 1
    d = AUD / c / f"{n:03}"
    d.mkdir(exist_ok=True, parents=True)
    plans, job = act(c, n, d, notes, reference)
    cuts, movie = recording(
        c, n, plans, job, d, dict(video=str(reference), sha256=notes["review_sha256"])
    )
    result = assess(c, d, cuts, movie)
    save(d / "result.json", result)
    print(
        stamp(),
        "directed",
        c,
        result["approved"],
        [r["verdict"]["perceived"] for r in cuts.values()],
        flush=True,
    )


if __name__ == "__main__":
    assert active_model("Ready", DIGEST)
    lock = open(ROOT / "audition.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with ThreadPoolExecutor(2) as pool:
        tasks = {pool.submit(run, c): c for c in (sys.argv[1:] or ORDER) if not best(c)}
        for t in as_completed(tasks):
            try:
                t.result()
            except Exception as e:
                print("failed", tasks[t], str(e)[:80], flush=True)
                traceback.print_exc()
                if "balance" in str(e) or "quota" in str(e):
                    (ROOT / "pause").touch()
    gl.shutdown()
