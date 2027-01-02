"""Self-directed corrections: Blue V3, full video in both directions, never re-open a selection."""

from continue_v3 import (
    BOOK,
    DIGEST,
    FACE_NOTE,
    MODEL,
    ORDER,
    PENDING,
    Path,
    ROOT,
    RUNS,
    active_model,
    check_quota,
    compile_plan,
    controls,
    encode,
    fcntl,
    gl,
    os,
    parts,
    perform,
    read,
    records,
    run_many,
    send,
    sha,
    sys,
    topics,
)
from from_observation import later_practice
from idle_v3 import sample
from perform import timing
from face_motion import blue_motion


def current(c):
    rows = records(c)
    if rows:
        return rows[-1]
    prev = PENDING[c]
    return dict(
        **prev, seconds=prev["duration_ms"] // 1000, sha256=sha(Path(prev["video"]).read_bytes())
    )


def assignment(c, n, prev, start):
    idx, k = parts(c)
    group, name, scene, question = topics[idx - 1]
    old = Path(prev["video"])
    startprev = prev.get("offset_ms", 0) // 1000
    end = startprev + prev["seconds"]
    step = records(c)
    latest = prev["verdict"]
    learned = [
        str(r["verdict"]["perceived"])
        + " "
        + r["verdict"]["feeling"][:65]
        + " "
        + r["verdict"]["lesson"][:110]
        for r in step[-4:-1]
    ]
    example = BOOK["guide"]["groups"][str(1 + (idx - 1) // 6)]
    t = active_model("Ready", DIGEST)
    phases = [round(j / 10, 1) for j in range(100) if sample(t, start + j / 10)["EyeLOpen"] < 0.6]
    previous = (
        f"你上一条自己控制的完整录像。只看原片中第{startprev}到{end}秒这一档，其他段独立。"
        if not step
        else "上次的完整原速V3录像。"
    )
    prevscene = prev["scene"]
    guide = {
        22: "慌张要和普通惊讶、疑惑、犯困分开。脑中有突然发现、紧急寻找解决办法、强行稳住几个阶段。低强度只一闪而过，高强度尤其需要有对象的急切反应。上一版常常头动了但是五官平静，思考眼、眉、口下意识的一瞬和之后的紧张余韵。",
        14: "专注面对一个固定靠下的具体点，认真追着它移动。想一想什么时候会主动凑近，屏息靠口、眉和肩头怎样看出来。避免盯镜头、眯眼打盹和侧头卖萌。刘海挡眉时BrowNear能让眉毛露出来。",
        12: "憋笑是想笑又克制。让人看得出有笑意、又有努力忍回去的过程。你可以用含笑眼角、嘴角偏向一边、抿唇颤、鼓起肩头、呼气等，别演成纯笑开、纯半垂眼或困倦。",
        20: "思考紧张和惊讶、担心的区别。即将轮到自己，排练得再好也会强装镇定。想想屏息前后有哪一个身体细节会泄露出这种状态。",
        21: "担心的对象在对面，你想确认那个人的状态并靠近看清。视线有明确去处，别退成自己难过、闭眼或者站着等。",
        30: "生气要能看出触及底线。冷下脸、皱紧、下意识前倾、嘴唇收住到缓缓释放的态度可以很有力。不要以默认浅笑结束。",
        34: "把最开始的不服气和后来发现确实厉害的佩服分开表演。细想先后或同时成立的办法，留出具体的情感转折。",
    }.get(idx, question)
    motion = blue_motion(old.parent) if step else None
    return f"""小双，搭档把同一副Blue更新到了自然待机V3。保留你前面已经满意的选择，这次只专心完善一种。你现在内心是「{name}」，强度 {k}/100。上次情境为{prevscene}。常见的情境还有{scene}。请你先确切地想象自己在直播间这一刻遇到了什么，可以自己选一个更有感觉的具体场景。{guide}
附件是{previous}这是你自己回放后的判断：{encode(latest)}。之前还有这些经验：{encode(learned)}。
上次参数：{encode(prev["plan"])}。你要自己决定哪些保留、哪些换掉。前一段头部光流估计（每半秒位移以脸宽百分数计，歪头为度，数组依次为中位、90分位、最大）：{encode(motion)}。防止发呆和机械颤动，关注整段的节奏和注意力。
你在观摩课亲自记下的参考：{example["note"]}。{later_practice(idx)}
V3沿用你的模型。19条原版待机曲线会补上呼吸、头发、眼神、头身和快闭慢开的自然眨眼。这次前10秒大概在相对秒数{phases}有自然眨眼。眼睛保留1即可自然眨眼，0.351已是常规闭眼，0是漫画笑弧。额外的眨眼和闭眼都由你自己决定。不要漫长地过渡到半闭眼。不要仅靠待机表达。你主动的头、上身、视线、眉毛会叠加到待机，嘴部和脸红完全由你控制。默认闭嘴带一点笑，Press=1能抿平，配合LipCurve可以下撇。两眼睛和嘴巴保持Blue形状。{FACE_NOTE}
20是在这件事里有一丝、50日常清晰、80已经强烈、100感情最浓。强度是内在的，不能靠把五官拉变形。用能在直播画面里看清的一两个动作体现这份感受。直接写参数而非动作名。请自主选3至10整秒与构图，允许自己用足时间，但不要没动静地站太久。近景close能读清脸部，upper能读清肩和身姿。请看清量程，AngleX/Y单独几度脸转动不明显，FaceYaw和FacePitch可以补方向。PositionX为0.1约24像素，低头Bow、晃动AngleZ、耸肩Shoulders、靠近Approach能表达重心。没有手和声音。不要用特效代替表演。
可用控制按[下限,上限,默认,效果,方向]，FaceRed/Green/Blue是颜色乘数，默认1。{encode(controls)}
每帧只写需要改动的数值。没写就沿用，末帧无自动复原。两帧间会平滑插值，若要停顿请在停顿两端写相同值。3至16个关键帧，ms为0到时长乘1000的递增整数，间隔至少80毫秒。只回JSON {{"{k}":{{"scene":"这一刻发生了什么","intent":"想怎样表达和修正","seconds":整秒数,"framing":"close或upper","keys":[{{"ms":整数,"参数名":数值}}]}}}}。"""


def improve(c):
    idx, k = parts(c)
    history = records(c)
    if any(x["verdict"]["satisfied"] for x in history):
        return
    n = 1 + max([r["attempt"] for r in history] or [0])
    folder = RUNS / c / f"{n:03}"
    folder.mkdir(parents=True, exist_ok=True)
    check_quota()
    if (folder / "task.json").exists():
        return perform(c, n, read(folder / "task.json"))
    prev = current(c)
    video = Path(prev["video"])
    assert sha(video.read_bytes()) == prev["sha256"]
    start = [1.9, 9.5, 16.4, 26.6, 41.2, 59.1, 75.3, 82.9, 99.0, 110.2][(n - 1) % 10]
    text = assignment(c, n, prev, start)
    for j in range(4):
        role = "actor" + (str(j) if j else "")
        plans = send(folder, role, text, video)
        raw = read(folder / (role + ".json"))
        assert raw["model"] == MODEL and raw["mp4_sha256"] == prev["sha256"]
        try:
            seconds, framing = timing(plans, [k], "close")
            compile_plan(plans, [k], True, seconds)
            break
        except (ValueError, TypeError, KeyError) as err:
            if j == 3:
                raise
            text = (
                assignment(c, n, prev, start)
                + "上次输出有误，请修正后给出完整JSON。错误"
                + str(err)
                + "上次输出"
                + encode(plans)
            )
    plan = plans[str(k)]
    scene = plan.get("scene") or prev["scene"]
    info = dict(
        actor=raw["job"],
        plan=plan,
        hold=True,
        framing=framing,
        seconds=seconds,
        scene=scene,
        source=str(video),
        source_sha256=prev["sha256"],
        idle_start=start,
    )
    return perform(c, n, info)


if __name__ == "__main__":
    claims = open(ROOT / "writing.lock", "w")
    fcntl.flock(claims, fcntl.LOCK_EX | fcntl.LOCK_NB)
    run_many(improve, sys.argv[1:] or ORDER, int(os.getenv("WORKERS", "3")))
    gl.shutdown()
