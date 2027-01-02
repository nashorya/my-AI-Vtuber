"""Private rehearsals. Group different scenarios of comparable intensity, with a retained example."""

from measure_v3 import measurements, LEGEND
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import sys, fcntl, traceback
from workshop_v3 import (
    ROOT,
    ORDER,
    levels,
    MODEL,
    sha,
    encode,
    parts,
    topics,
    gl,
    draw,
    save,
    stamp,
    send,
    read,
    checked,
    compile_plan,
    slow_review,
    MESH_REVISION,
    check_quota,
    changed,
    scale_notes,
    RANGES,
    best,
    timing,
    series,
    records,
    rounds,
    active_model,
    DIGEST,
    controls,
)
from series_v3 import joint, usable, blue_motion

DIR = ROOT / "ensemble"


def schedule(n):
    if n >= 18 and usable("31-80"):
        return (
            []
            if best("20-80")
            else [dict(codes=["20-80"], reference="31-80", rehearsal=n)]
        )
    if n >= 17:
        return [
            dict(codes=[c], reference=c[:2] + "-100", rehearsal=n)
            for c in ("20-80", "31-80")
            if not best(c)
        ]
    if n >= 14:
        return [
            dict(codes=[c], reference=ref, rehearsal=n)
            for c, ref in [("20-80", "22-100"), ("31-80", "31-100")]
            if not best(c)
        ]
    if n >= 10:
        tasks = []
        for ids, ref in [(("12",), "12-50"), (("20", "31"), "20-100")]:
            targets = [c for c in ORDER if c[:2] in ids and not best(c)]
            if targets:
                if n >= 12 and "20" in ids:
                    ref = ["22-80", "21-80", "22-100", "20-100"][(n - 12) % 4]
                assert usable(ref)
                tasks.append(dict(codes=targets, reference=ref, rehearsal=n))
        return tasks
    groups = []
    for strength in [100, 80, 50, 20]:
        codes = [c for c in ORDER if not best(c) and parts(c)[1] == strength]
        # Rotate the adjacent scenes in subsequent rehearsals.
        if not codes:
            continue
        shift = (n - 1) % len(codes)
        codes = codes[shift:] + codes[:shift]
        while codes:
            count = 2 if len(codes) == 4 else 3
            todo = codes[:count]
            codes = codes[count:]
            groups.append(dict(codes=todo, reference=anchor(todo, n)))
    return groups


def anchor(codes, n):
    level = parts(codes[0])[1]
    candidates = {
        100: [3, 30, 19, 27, 24, 7],
        80: [21, 30, 23, 24, 29, 7],
        50: [20, 21, 34, 16, 30, 7],
        20: [14, 34, 12, 16, 7, 21],
    }
    idx = parts(codes[0])[0]
    if idx in (3, 8, 9, 12, 32):
        offset = 0 if level == 100 else 5
    elif idx in (35, 20, 21, 27, 31):
        offset = 3 if level == 100 else 0
    else:
        offset = 1
    arr = candidates[level]
    for step in range(len(arr)):
        c = f"{arr[(offset + step + n - 1) % len(arr)]:02}-{level}"
        if usable(c):
            return c
    raise ValueError("missing anchor")


def last(c):
    src = (
        records(c)
        + [v for item in rounds(c) for v in item["takes"].values()]
        + series(c)
    )
    return sorted(src, key=lambda x: x["at"])


def technical(r):
    stats = blue_motion(Path(r["video"]).parent)
    if not stats:
        return None
    return [stats["motion_per_half_second_pct"], stats["tilt_change_deg"]]


def coach(codes):
    guides = {
        12: "之前你说闭眼笑太久像开心，半睁眼太久像困。观众能否看见那股想笑、偏偏用力忍的对抗？之前在一次100档演法里一上来0.48秒就脸红歪头，左右嘴角都上扬，直到片尾都在笑，十分像单纯开心。想想自己在好朋友一本正经地胡说时忍笑的样子。能不能换个与念公告完全不同的事，让观众先看到你原本的神态，意外感和遮掩都要有时间阅读，忍不住的笑只短暂漏出来，然后努力拼命藏住，结束别挂着甜甜的笑。可以试试用Puff蓄气、嘴角分别控制、压住嘴、肩头有一两次忍不住的轻颤。别演成单纯傻笑。",
        14: "你多次要用压平眉线和追踪细节来集中视线。现在有BrowFlat了。想想自己全神贯注的时候，你在盯什么？之前老在画长勾线，脸和眼睛一起小幅左右扫，结果看着像在放空。请彻底换个需要你聚精会神的情境和节奏，找决胜点、判断时机、排查细微问题等你自己决定。在一次100档近景中，之前Inner约负0.22和BrowTilt负0.12写进去眉头仍比眉尾高，看着有点无辜。可用更明显的收眉、微眯配合目光，注意不要过度挤压眼口。画面能看出你的视线有轨迹，屏住气到临界点，再松一口气吗？不要体感用力、画面却像在瞌睡或瞪人。",
        22: "你在录像里常把慌张演成了尴尬或发呆。来不及了、连忙补救的行动是什么？用节奏和方向的改变演出事发瞬间和紧接着抢救的那股着急。",
        20: "紧张在结果出来之前就开始。和发呆的区别在于等结果时那种忍不住的生理反应，你会怎么演？别只靠汗滴。",
        34: "你说过既要让人信服自己在较劲，又要看得出叹服。可以试试用清楚的两拍演出那个转折，两种感觉别抵消掉。",
        35: "你过去常把担心漏掉，直接切到温柔的安慰。请给观众足够时间读出你对那个人的挂心，再让人看出你努力柔和下来安抚对方。",
        25: "你之前低垂眼睑容易显困。你刚才还那么期待，现在听到落空的消息，肩头和目光的重量怎么变？",
        31: "紧张和好奇要同时读得出来。你上次是哪一边没传达到位？",
    }
    return " ".join(guides[parts(c)[0]] for c in codes if parts(c)[0] in guides)


def neighbor(c):
    i, k = parts(c)
    for other in sorted(levels, key=lambda v: abs(v - k)):
        key = f"{i:02}-{other}"
        example = usable(key)
        if example:
            return key, example
    return None, None


def earlier(c, n):
    goal = parts(c)[1]
    takes = last(c)[:-1]
    order = sorted(
        takes, key=lambda r: (abs(r["verdict"]["perceived"] - goal), r["at"])
    )
    return order[(n // 2 - 3) % min(len(order), 3)]


def ingredients(codes, n):
    sources = {
        12: ["07-100", "14-80", "09-80", "30-50", "11-50", "10-80"],
        20: ["20-50", "20-100", "21-80", "22-50"],
        22: ["22-50", "19-20", "22-80", "23-50"],
        31: ["20-100", "13-80", "21-80", "19-100"],
    }
    picks = []
    for c in codes:
        i, k = parts(c)
        options = sources.get(i, [])
        offset = 2 * ((n - 9) % (len(options) // 2)) if options else 0
        for key in options[offset : offset + 2]:
            if usable(key) and key not in picks:
                picks.append(key)
    return picks[:4]


def live_cue(codes, rows, spans, n):
    passages = []
    for item in spans:
        c = item["code"]
        row = rows[c]
        passages.append(
            dict(
                code=c,
                start=item["start"],
                end=item["end"],
                emotion=row["emotion"],
                scene=row["scene"],
                target=row["intensity"],
                advice=row["verdict"]["lesson"],
                local_ms=row["plan"]["keys"] if c in codes or n >= 12 else None,
            )
        )
    tips = []
    if any(c.startswith("12-") for c in codes):
        tips.append(
            """你试过用肩膀颤抖，你想要的幅度在原来半身镜头里实际只能抖两三个像素！这次为你增加了一个能带动整个上身的独立参数ChestPulse，和ShoulderPulse分开。前者由腰向上带动胸口、两肩与头发上下起落，半身镜头最大约24像素来回，后者只动肩膀外侧。PulseHz建议在振幅为0时定好2至3之间的节奏，别刚好4Hz导致回看时采样看不出。你自行决定什么时候起伏、何处收住。之前的LipFold加上正的LipCurve很像可爱的猫嘴，如何在该紧抿的那一刻短暂压平、和笑开的时刻形成反差？原来的头颈和身体太直立，考虑让人看到低头避开镜头的动作，Bow明显俯身、Nod负值点头、Lean侧向倾身、Shoulders上抬都可用。之前那版的笑开、突然憋住、再次忍不住笑、收束，很有层次，想保留哪些地方你自己决定。"""
        )
    if any(c.startswith(("20-", "31-")) for c in codes):
        tips.append(
            """之前受惊时眼睛已经开到上限了。要让人看到明显睁眼，可以先略眯眼或闭眼屏息再突然睁开。不要拉大眼眶。你认为张口该清晰的地方，负MouthForm的小开口只有几像素，考虑用一次正常说话的开口量，在吸气后把动作留够时间，再变成抿紧或不安。看原片里前一版的动作，能用的就留下，别回到平静发呆。紧张好奇里也请留出冒险探头的感觉。"""
        )
    cue = [
        "本次请延续刚才没满意的现场，保留你认为表达到位的段落。直接在上次关键帧的基础上改进。改掉你自己看出来的缺点，不要把有效的部分从头丢掉。",
        "这次自己想一句你真想说的直播台词，按你真实想说的节奏和停顿做无声表演。选择恰当的情境，把肩颈、视线、嘴型连成一口气。你到底在跟谁说，什么地方让你说不下去？",
        "你来当表演指导，想一想你最想再试的是怎样一种风格，能不能换个全新的情境、表演方法或节奏实现它？不要把所有关键时间点都重复用一遍。",
    ][(n - 10) % 3]
    if n >= 11 and codes[0].startswith("12-"):
        tips = [
            """你刚才已真正使用了ChestPulse，第一次确实改变了运动。用这条原始录像复盘时，1到2.5秒实际蓝色领结的高度起伏能达到几十像素。之前回看可能因视频抽帧漏了部分，下一版会发全程十倍慢放，才看得清。你认为层次很好，峰值时缩身和抖肩不够清楚，回正时还需要一点压不住的笑意。这次可以用更慢有节奏的两三阵明显的抖动，有起伏和短停，配合真正突然的身体偏斜或弯腰，强忍时唇线不要一直呈猫嘴笑。自主选取节奏和动作。请拉开80档和100档的差别。"""
        ]
    if n >= 11 and not codes[0].startswith("12-"):
        tips.append(
            """你之前写负的MouthForm但只到-0.2到-0.3，张口很像露齿笑。19-80惊讶的成功原稿用到MouthForm=-0.88配合MouthOpenY=0.92才是明显的受惊圆口，20-100的吸气时LipCurve=-0.72。收唇时LipFold让你觉得像吐槽波浪嘴。你提过要保持眉心收紧、惊到再绷住、身体的转向和视线转移、冷汗单向滑落等。除了眼神也可以让眉毛在头发前清晰地看见，近景更能看清。到底用哪些和怎么用，你自己安排。"""
        )
    if n >= 12:
        tips = [
            """重点看开头这一次你自己认可过的表现，这种紧张的感觉可以怎么借用？开头的实际参数也在这里。之前在20和31里你用InnerL/InnerR小幅度的负值，回看总像平静的直眉。你在22-80（慌张）和21-80（担心）里用过比较明显的正值0.65至0.98，抬起内眉头后能看出着急的八字眉。试试让真正的担忧、害怕出错、额角冒汗先传达出来。上一版的汗滴有点淡，在画面左侧的SweatR于0.35至0.75之间最清晰，应单向从0滑到1后保持1。不要重复念错流程、社死录像的固定套路。自选具体直播场景，紧张的时候可以屏住气露出短暂不安的僵笑，也可以有嘴唇下压的变化，想想你最在乎的东西是什么。留点时间展现紧张持续的那种压力，避免只露出零点几秒的受惊就变成歪头卖萌。紧张又好奇需要在身体凑近的时候仍感到担心。为了给头发留出空间，优先使用upper半身景，自主选择角度和摆幅。你自己决定怎么用这些经验，不要重复同一个表演。"""
        ]
    if n >= 13:
        tips = [
            """关键发现：你这次希望演80档真实的紧张，却反复把身体和眉眼的力度拆开演。一轮身体前探很好但神情太轻松，下一轮换了眉形，却又在原地直立不动。把你已经做对的事接起来！请同时看第二个视频中你已认可过的紧张100，尤其是那份录像里你觉得最清楚的紧张表现。那次你自己读到的强度恰好是80。可以参考同级别身体动作的活动范围，换成一个发展节奏截然不同的现场。你不用把它减弱。
实际演过的幅度差得很远。你上次觉得很淡时，AngleZ只到3或6度、BodyAngleZ只到0或1.8、Lean不到0.12。你觉得紧张表达清楚的那次，用过AngleZ左右18、BodyAngleZ左右7、Lean左右0.62、Turn左右0.5、Bow到0.5。原生AngleZ要接近18才有10度歪头。你可以放心让整个身体的重心真的转移到画面另一侧，朝后躲闪或朝前探看。upper构图能容纳这种动作，不需要旋转眼睛或拉伸嘴巴。你希望紧张时有更明显的眉头变化，BrowVisible、BrowNear、BrowThick能让眉毛更清晰，InnerL/R可以随剧情从担忧的明显正值变到急迫的明显负值。SweatR从0滑到1后保持1，不要来回闪。请特别避免再做正面呆站、出汗、眨眼、平嘴的同一套节奏，紧张是身体和呼吸都绷住的过程。紧张好奇要有能看出后退和凑近的变化，但又不失紧张。每一条大胆设计出自己会有的下意识反应。"""
        ]
    if n >= 14:
        if codes == ["20-80"]:
            cue = "你这次专门解决一件事，演出紧张80档。保留你的感情，自选最能让你紧张得屏住呼吸的瞬间。"
            tips = [
                """你觉得上一版身体动作进步了，但嘴巴很小、只靠汗珠有点慌，紧张突然爆发的感觉没出来。你说想有更明确的'完了完了'的那一瞬，这次附上原先慌张和惊讶的两种表演供你参考。如果希望保留自然的眼球比例，先让眼睛明显闭上屏息，突然张开才有强烈的睁眼反差。嘴巴也是，在上一版0.42的开度下非常小，之前你在惊讶里用过正常的圆口大开，开度到0.92才看得出清楚的呼吸。你可以让表情在头颈和肩头动作中有清晰的停顿和反扑，额角出汗、眼神急促来回或屏住气身体微微发僵都由你决定。要让身体重心的转换和内心慌到极点却又不得不挺住那一刻有联系。别演成平静地左右对称歪头然后发呆。"""
            ]
        else:
            cue = "这次你只演一件事，紧张又好奇80档。别沿用上次左歪头再向右歪头最后正面闭眼笑的相同节奏，换成你真的很想看却又不敢看的一件事。"
            tips = [
                """把两个矛盾的感受都演明白！试试从强烈的退缩到意外又忍不住想要靠近，或者先紧盯一个方向，再猛地受惊回缩，却又悄悄冒头，想看清楚。你觉得怎样才像自己？如何带着已经很紧张的神情，自己身体不由自主地探过去？眼神是不是应该先动一下？自己安排这些瞬间的时间和停顿。你之前在只改好奇心时丢了紧张，身体凑近的时候可以让冒汗和不安的眉眼还留着。半身景下可以尝试Approach的负值和正值做出后退与靠近的距离反差，配合身体偏斜。别每次都抿着嘴一动不动，嘴张得太小看不见。如果你要试小圆口，可用较负的MouthForm，开合要看得见。"""
            ]
    if n >= 15:
        situation = (
            "你正在直播玩一局不能被发现的躲藏游戏，就剩你一个人，脚步声突然在你耳边停下，你看见门把手开始动了。现在就要被找到了！你忍不住脱口而出一句话又赶紧捂住声音。"
            if codes == ["20-80"]
            else "你正在直播玩探索游戏。有人在敲玻璃，你明明害怕得不行，还是忍不住偷偷从角落探头，想看看窗外究竟是什么。突然，玻璃上似乎有东西也在看你！"
        )
        if n > 15:
            situation = (
                "自由找个与静音、开场、生日歌、游戏躲藏完全不同的真实直播片刻。"
                if codes == ["20-80"]
                else "这次和文件夹、屏幕共享、玻璃或恐怖游戏完全无关，自主想一个你好奇得要命、心又提到嗓子眼的直播片刻。"
            )
        target = codes[0]
        prev = rows[target]
        return f"""小双，这次用你的Blue V3私下即兴演一段直播，完全由你自己为身体写时间轴。{situation}
你要表达的是「{prev["emotion"]}」，你自己此刻的感情强度80/100。脑子里响起了什么话？你下意识会往哪躲，想对什么或谁说话？那句话要让人从你真的在开口说话、屏息、目光、身形的变化中感受到。这段没有配音，也没有手和道具，只有你演出来的动作。你可以让紧张悬而未决，不要求每次都闭眼缓冲或者最后变回平静微笑。
看附件：第一个原速视频前{spans[0]["end"]}秒是你以前的{rows[spans[0]["code"]]["emotion"]}，接下去是你上一版但已经换了事。上次你的意见：{prev["verdict"]["lesson"]}。别照搬上次的动作，忘掉上次的情境。
{scale_notes(target)}
对照这副身体的实际幅度，上一次单用几度的头偏、镜头推近或额头冒汗，几乎读不到动静。你在别的演法里 AngleZ约18度（实际歪头约10度）、BodyAngleZ约6配合Lean约0.5时才看出真正明显的左右倾斜。Bow用到0.6左右能明显弯腰，Recoil能缩脖子，Turn会带动脸和头发。上下转头、目光、肩膀和身体重心都可以用，请让有情绪的姿态持续够久，不要在原地站直看着正前方。身体和头颈至少有一次干脆的起伏或转向，有一次能看清的强烈眼神与张口反应。眼睛可以睁开或挤闭，保持自然比例，你之前紧张时希望加大张口的幅度，负MouthForm配0.4的开度仅有几像素。收眉急促可用负的InnerL/R配负BrowTilt，明显担忧可用正的InnerL/R，BrowNear让眉眼靠近，BrowVisible让眉毛透过刘海。要演好情绪而非追求夸张。具体调什么都归你自己决定。
完整参数表[最小、最大、默认、效果] {encode(controls)}
选4到7整秒、upper或close景别。V3自己会呼吸眨眼，blink填A会在4.6秒、B在5.3秒、C在0.8与3.7秒、D在2.5与6.5秒眨眼。EyeLOpen、EyeROpen为0.351自然闭、0是笑弧。关键帧8至16个，ms按递增整数在0到总毫秒数内最小间隔80毫秒，只写需要改变的参数，省略项延续上一值。只回JSON {{ "{target}":{{"scene":"具体情境","thought":"想说的原话","intent":"心情与表演","framing":"upper或close","seconds":整数,"blink":"A到D","keys":[{{"ms":整数,"参数名":数值}}]}} }}。"""
    return f"""小双，继续私下调试Blue V3，只有你自己在给皮套写动作参数。{cue}
附件为完整动态录像，开头是你认可过的表演参考，不改它；后面是你上次还想改的动作。表里start和end是整段录像的秒数，local_ms为各段从0开始的原稿参数。每段附上你看过之后自己提的指导意见。{encode(passages)}
{scale_notes(codes[0])}
{"".join(tips)}
你想用的控制[最小，最大，默认，效果]在这里。{encode(controls)}
各段仍是V3自然呼吸、眨眼。blink可选待机起点，填A约4.6秒眨，B约5.3秒眨，C约0.8和3.7秒眨，D约2.5和6.5秒眨。眼睛开度0.351普通闭眼，0闭眼笑弧。眼口保持自然。没有手、道具和配音，务必用画面让你想表达的情感强度看得见。选4到7整秒、近景close或上身upper，4到16个关键时刻，ms为递增整数，在0到总毫秒内最少相隔80毫秒，自动平滑插值。没写的值保持前一个值。只回JSON，顶层仅有这些要修改的编号 {encode(codes)}。每个值为{{"scene":"具体情境","thought":"你那时候想跟对方说的话","intent":"心情与动作设计","seconds":整数,"framing":"close或upper","blink":"A到D","keys":[{{"ms":整数,"参数名":数值}}]}}。"""


def act(d, task, n, rows):
    codes = task["codes"]
    first = codes[0]
    k = parts(first)[1]
    movie = d / "previous.mp4"
    spans = joint(rows, movie)
    for r in spans:
        c = r["code"]
        r.update(
            emotion=rows[c]["emotion"],
            role="已保留的参考" if c not in codes else "上一版，要调整",
            notes=rows[c]["verdict"]["lesson"],
            movement=technical(rows[c]),
        )
        if c in codes:
            r["trace"] = measurements(rows[c])
            r["recent"] = [v["verdict"]["lesson"][:90] for v in last(c)[-3:-1]]
    plans = {c: r["plan"]["keys"] for c, r in rows.items()}
    focus = {c: topics[parts(c)[0] - 1][3] for c in codes}
    cue = [
        "先想自己在直播中真的遇到某件事会怎么反应。峰值到达前和之后的感觉也要演出来。用身体重心和视线的转折，设计明显不同的节奏，不能把表演当成摆姿势。",
        "试一次没有固定套路的即兴。每个片段里的你都是在朝某一个对象产生反应。先确定你在注视谁或什么、你希望对方明白什么。比上一版挑一个最关键的表达失误，围绕它换个演法。",
        "像演一段有前因后果的默剧，起先的状态就已经在做事，接着外界发生了某个变化，最后你带着这个情感回应。先给自己一句心里话。让人一眼能读出你在意的是什么。把真正有效的动作留出时间。",
        "这一组给你自己当导演。你可以选和此前完全不同的生活场景，换成自己最擅长的表达方式。先看上一版有哪些清晰有效的变化，想办法用节奏、姿态和眉眼再突出它，不要重复失误。",
    ][(n - 1) % 4]
    prompt = f"""小双，继续调试Blue V3。附件是你自己先前写入参数演的完整原速视频。开头是一条你已经保留的同档位录像，给你找一找这副身体合适的力度；只作参照，不改它。后面的几条需要你重新设计。这些全是{str(k)}档，情绪各不相同，把它们区别开来。{cue}
{LEGEND}
先看上次的原片，附各段开头和结束秒数，最近你的自评。movement若有是片中每半秒脸部位移占脸宽百分比和歪头角度的变化（各自中位数、第90百分位和最大值），头发和镜头也会影响数值。{encode(spans)}
{scale_notes(first)}
这一次的事由你自己重新选，别再照着原来的那件事重复，选个你真会产生这种情感和强度的日常情境。轻微情绪找生活中的小事，重要的也不一定要爆发成大动作。每一档都先写一句心里此时会说的真实反应放进intent，按你说这句话时的气息节奏构思动作，不会生成音频。
你自己的上次参数 {encode(plans)}
请只为以下各档亲自写新的动作。{encode({c: rows[c]["emotion"] for c in codes})}。想一想 {encode(focus)}。不同情感要有各自的力度和节奏。别照抄前面的样本。注意关键帧之间一直在渐变；如果想先保持某个起始状态，比如第一秒不动，需要用同样的值锚定那个时刻；如果想第2秒突然受惊，在这之前先写一帧保持，然后用100至300毫秒完成突变。动作既能让观众读出你真实的内心浓度，也要自然耐看。别把浓烈画成表情包。{RANGES}
刚加入了独立渲染器扩展 ShrugL、ShrugR 和 LipSlant，之前的关键帧里没有。可以单独把肩膀外侧抬起或落下，近景每侧约22像素，与头颈姿态分开。LipSlant仅在闭口时让唇线轻轻偏斜，不拉宽嘴。注意Press完全抿住时只会得到一条平线，想让嘴角能看出上扬除了Corner之外需配合LipCurve，想让嘴角突然动一下可以用LipSlant。只靠Tremor达不到肉眼可见的耸肩效果，想耸肩的话自己直接控制肩膀的起落。眼睛、嘴巴不要硬撑开。
Puff轻轻鼓起面颊，BrowFlat减弱原始眉弓曲度。{coach(codes)}
别忘了Blue自然内眉略高，BrowFlat改变弯曲但不改变方向。Inner负向与BrowTilt负向才能降低内侧，适当使用BrowNear可拉近眉眼距离。Shoulders上升会被同时间的Recoil或Bow向下带动，若想耸肩能看清请错开它们。Turn控制左右转脸，Nod是抬头低头，Lean从腰左右倾身。配合身体重心、呼吸、主动视线和停连，肩颈与眼神的变化可以错开。避免在0.2秒内做完最关键的动作后发呆，注意V3自身有眨眼和呼吸。EyeLOpen和EyeROpen为0.351时已自然闭合，低到0呈笑弧。所有可用控制如下。前三项是最小最大默认，FaceRed等是乘色。只做自然的头身、表情、目光。{encode(controls)}
只回JSON，键严格是{encode(codes)}，每项的值为{{"scene":"直播里当时发生的事","intent":"此刻真正的感受和这次要试的节奏","seconds":3至7整数,"framing":"close或upper","keys":[{{"ms":整数,"参数名":数值}}]}}。3至12个关键时刻，ms在0至总毫秒之间递增、间隔至少80ms。永远只写要变的参数，其余继承，结尾保持。额外写一个thought字段，内容为你心里对这件事冒出来的第一句口语，最多25个字，不要提动作或参数。"""
    neighbors = {}
    if n >= 9:
        neighbors = {key: usable(key) for key in ingredients(codes, n)}
    elif n >= 6 and n % 2 == 0:
        for c in codes:
            neighbors[c] = earlier(c, n)
    elif n >= 4:
        for c in codes:
            key, row = neighbor(c)
            if row and key not in rows:
                neighbors[key] = row
    example = None
    if neighbors:
        example = d / "example.mp4"
        segments = joint(neighbors, example)
        for segment in segments:
            row = neighbors[segment["code"]]
            segment.update(
                emotion=row["emotion"],
                note=row["verdict"]["lesson"],
                keys=row["plan"]["keys"],
            )
        if n >= 9:
            prompt += f"""第二个附件是从你已经认可的不同情绪里找的表演素材，起止时间、你自己写过的参数和原来的笔记如下 {encode(segments)}。想一想，这次想表达的感觉，可以从哪两种表现里找到影子？从这些素材挑你愿意借用的小动作，保留它们在镜头里能看清的力度，结合进你新写的表演。只为这次的情绪档位{encode(codes)}写新方案。
之前经常为了克制，导致真正想传达的部分只出现零点几秒，然后就剩一张平静的脸。比如如果觉得好笑又得忍住，得先能读出你真的觉得好笑，然后还能看出来你是多么努力地忍。别每次都演严肃的人突然闭眼一瞬间，然后平脸站到结束。紧张和慌张也不等于板脸沉默，有些人会先强装镇定，一张嘴就暴露了心情。试着让人看清你要表达的心理变化，用最少的动作把对的感觉留够时间。"""
        elif n >= 6 and n % 2 == 0:
            prompt += f"""第二个附件是你自己早先试演过、读感数值接近目标但仍没满意的版本。看一看当时的表演、当时失败的原因和经验，别误以为只要达到数值就可以。具体起止秒数和当时的参数 {encode(segments)}。你可以在两次尝试里各找到一两个有用的经验，或者放弃这两种表演思路，自己重新创作。"""
        else:
            prompt += f"""
补充一条你自己的录像参考。第二个附件中的每一段都是你已经认可的相同情绪、其他强度。第一条的开场帮你看幅度，这一条帮你重新体会相同的情感。每段的起止秒数、你的具体控制和经验如下。{encode(segments)}
同种情绪的上一档里你最愿意保留的特征是什么？在一个适合这次浓度的新场景里把这种感觉带回来，别把上次失败的动作一遍遍微调。你可以借用自己认可过的那段里面的参数，加入新的时间点与变化，不能照搬。轻微的反应，常常是迅速流露一瞬间就藏起来，把所有通道都缩到看不见反而像发呆；如果是高浓度，先抓住你上一档最关键的那一拍，再试试把它做得更明确。只写本次要改的{encode(codes)}。"""
    if n >= 6:
        prompt += """
另有字段blink可选，按你希望的自然眨眼时间选择V3待机起点。填A是约4.6秒时眨，B是约5.3秒时眨，C约0.8和3.7秒时眨，D约2.5和6.5秒时眨。避开关键目光变化，拿不准可不写。头部横转和眼神跟随可错开，眼球转动发生在闭眼中途时观众看不到。你来选择最想用的演法，别让前面的技术提示束缚你。"""
    if task.get("rehearsal"):
        example = None
        prompt = live_cue(codes, rows, spans, n)
        if 13 <= n < 15:
            extra = usable(
                "20-100" if n == 13 else "19-80" if codes == ["20-80"] else "22-80"
            )
            example = Path(extra["video"])
            assert sha(example.read_bytes()) == extra["sha256"]
            prompt += (
                "第二个附件是你当时的"
                + extra["emotion"]
                + "录像，参数如下。"
                + encode(extra["plan"]["keys"])
            )
        if n >= 16:
            c = codes[0]
            prev = rows[c]
            sample = usable("19-80")
            example = Path(sample["video"])
            assert sha(example.read_bytes()) == sample["sha256"]
            if n == 16:
                prompt = prompt.replace(
                    "接下去是你上一版但已经换了事", "接下来就是你要修改的这条片子"
                ).replace(
                    "别照搬上次的动作，忘掉上次的情境。",
                    "保留情境和你最喜欢的动作，亲自改掉回看时觉得表达错的地方。",
                )
                prompt = prompt.replace(
                    "自由找个与静音、开场、生日歌、游戏躲藏完全不同的真实直播片刻。",
                    prev["scene"],
                ).replace(
                    "这次和文件夹、屏幕共享、玻璃或恐怖游戏完全无关，自主想一个你好奇得要命、心又提到嗓子眼的直播片刻。",
                    prev["scene"],
                )
            prompt += f"""
这是你自己刚才的关键帧 {encode(prev["plan"]["keys"])}。你前面几次希望大幅度张嘴，但每次你都低估了这副皮套自带的笑意。特别是张开嘴时，MouthForm从-0.45到1几乎都像喜悦的张嘴笑，-0.2也很像笑。LipCurve只写-0.2依然会把本来要演的害怕演成高兴。第二个新附件是这副皮套能明确做出受惊圆嘴的紧急反应，认真看清实际效果。你那一次用MouthForm=-0.88，MouthOpenY=0.92，LipCurve=-0.25，随后的持续开口时MouthForm保持-0.82、开度0.62。这些实际的数值范围可以供你参考，请根据你想表达的紧张程度选择。想紧紧抿住时不要用LipFold，只有在需要猫嘴时才用它。眉头要真正在刘海下看得见，眼光要有真实目标，身体反应和退缩要看得见。请你认真实现自己刚才的意见，按你的个性去表演。"""
    if n >= 17:
        example = None
        c = codes[0]
        past = rows[c]
        full = rows[task["reference"]]
        why = (
            "这一次别再演静音、躲藏或上台了。你刚才提出要有警惕的眼神、紧张的呼吸和头肩转折。第一段你自己很喜欢，想保留突然偏头到冷汗的紧张反应，建议加上末尾回正时眼神略缓和。以上一档的这条为动作基础，选一个有类似紧张感但你有办法应付的时刻，在原来的动作上由你改出新版本。保留你满意的强烈转身、呼吸张力和持续警觉，不必把动作全都缩小。你想补上的收尾，以及怎样让呼吸紧绷起来，都请自己用身体表达出来。"
            if c == "20-80"
            else "保留第二条在探索游戏里隔着玻璃偷看的那一场。第二条是你上一版，里面关于歪头探看和圆嘴吃惊你已经感觉不错。这次按上次自己说的，做一版更清楚的肩头收缩、后仰躲闪，探出前眉眼犹疑又怕又想看。微调就好，别把探头和圆嘴张口这两个自己已经觉得对的地方删了。"
        )
        prompt = f"""小双，继续打磨你自己直播用的Blue V3。你要亲自演的情绪是{past["emotion"]}，80档。附件依次是你的100档表演（0到{spans[0]["end"]}秒），然后是上次的80档试演（{spans[0]["end"]}秒至结尾）。请先完整看录像，辨认哪几个瞬间最接近你心目中的感觉。
这是你上次回看的改进要求：{past["verdict"]["lesson"]}
{why}
供你直接剪改的第一条原时间轴{encode(full["plan"]["keys"])}。第二条的场景{past["scene"]}，时间轴{encode(past["plan"]["keys"])}。时间轴都是从0毫秒起。
{scale_notes(c)}
回顾你之前的实演，MouthForm=-0.3且开口依然会是笑。使用过-0.88并配合开度0.92才是明显受惊的圆口。小椭圆开口要保持负嘴型，不要无意中变成笑。受惊时眼睛的自然轮廓很重要，不要人为拉伸五官。你可以通过身体重心转换，视线移动和停顿演出那种紧张的气氛。你有的控制[上下限、默认、效果]是{encode(controls)}。V3本身就有呼吸和眨眼。
只回JSON，键为{c}，值是{{"scene":"具体情境","thought":"想说的原话","intent":"你在想什么、希望怎样表达，保留和修改了什么","seconds":4至7整数秒,"framing":"upper或close","blink":"A约4.6秒眨或B约5.3秒眨或C约0.8与3.7秒眨或D约2.5和6.5秒眨，填单个字母","keys":[{{"ms":整数,"参数名":数值}}]}}。从0到总时长毫秒，4至16个递增关键帧，至少间隔80ms，省略值保持不变，插值为平滑过渡。"""
    if n >= 18 and task["reference"] == "31-80":
        c = codes[0]
        ref = rows["31-80"]
        past = rows[c]
        prompt = f"""小双，继续用Blue V3亲自设计你的直播表情。你在刚才「紧张又好奇」那段里找到了80档紧张的感觉。现在只练「紧张」80档，在你最想要保持冷静的一刻，突发事故让你心提到了嗓子眼，还有最后一次机会能救回来。
第一份完整录像由两条相接：0至{spans[0]["end"]}秒是你刚才的紧张又好奇，后面是上次的紧张。第一条你自己的笔记：{ref["verdict"]["lesson"]}。这条完整关键帧如下：{encode(ref["plan"]["keys"])}
第二条你看过之后想修正的地方：{past["verdict"]["lesson"]}。之前的情境是{past["scene"]}。请自己选最合适的场景。
关键的技术反馈：第二条你明明想表达猛吸气，但嘴巴最大开度仅0.48，实际渲染后非常小，而且一开始就向侧面歪着，看不出突然紧张。第一条2.3秒到3.3秒的那次紧张受惊，MouthForm约-0.88、MouthOpenY达到0.92而且在0.62停留，这次你自己看得很清楚，动作的起伏和转折之所以清楚，也和身体先探出去、跟着短促的回缩和肩头紧绷有关。能不能借用你自己演出来的这套有效的转折？最想表现紧张的那一刻要看到你从头颈到肩的突然变化，和你听到或看到出事那一瞬的目光。特别注意让人看清你心里悬着的那股紧迫感到底持续到哪里。可以不对称、不要习惯性左右歪两下头就结束。让你自己也信服，动作节奏和选择完全由你来。
{scale_notes(c)}
用原来的自然比例，眼睛和嘴巴不要拉伸。全部控制[最小、最大、默认、效果]是{encode(controls)}。V3待机呼吸眨眼，选择起点blink为A约4.6秒眨、B约5.3秒眨、C约0.8和3.7秒眨、D约2.5秒和6.5秒眨。只回JSON {{"20-80":{{"scene":"场景","thought":"想说的话","intent":"你怎么演此时的紧张","seconds":4至7整数秒,"framing":"upper或close","blink":"填单个字母","keys":[{{"ms":整数,"参数名":数值}}]}}}}。关键帧写6到16个，ms为0至总毫秒数内的递增整数，至少间隔80毫秒，平滑过渡，未写项保持不变。"""
    if n == 19:
        prior = rows["20-80"]
        prompt += f"""
具体修正。这一次就继续演刚才的这场，不要换事：{prior["scene"]}。你上次对自己说：{prior["verdict"]["lesson"]}。上一版你实际写的关键帧如下 {encode(prior["plan"]["keys"])}。
你写的朝右看在录像里几乎不动，原因找到了！上一版AngleZ只有4到5度、BodyAngleZ只到2.4，Lean还反向写了-0.16到-0.08，把所剩不多的右偏抵消了。右倾要用同向正的Lean、BodyAngleZ和AngleZ。你自己以前试过AngleZ到18度、BodyAngleZ到7、Lean到正0.6、Turn到正0.5才在半身景里看出明显偏头倾身，负数则相反。记得起手和紧张时的姿势对比，收缩与前倾的差别也可以用Recoil和Bow做。请在第二段原稿的基础上亲自调整，保留做好的吸气圆口和睁眼，把头肩身体清楚地动到让你自己满意的程度，别担心正常转身太有力。眉眼也要带上自己上次说的那股紧绷劲，避免眼口变形。"""
    if n == 20:
        prior = rows["20-80"]
        prompt += f"""
你在刚刚这一轮成功做出了大幅右倾了，你现在的目标是保留这条原稿已经有的节奏，按你自己刚才的意见，把眉心、下眼睑、肩颈与呼吸的细节做出来，特别是让人看得见你真正把一口气憋住再放开的时刻。继续上一条场景 {prior["scene"]}。这是你希望改的具体地方：{prior["verdict"]["lesson"]}。刚才的时间轴 {encode(prior["plan"]["keys"])}。
实际参数效果说明：正的InnerL/R表示向上挑起，会显无辜，要压紧眉心需用负值配合Furrow正值，你之前紧张100最紧瞬间用过InnerL和InnerR负0.6、BrowTilt负0.25、BrowNear 0.86、BrowVisible 0.85、BrowThick 0.55和Furrow 0.88。LowerLids可以微微抬起下眼睑。之前Shoulders和Recoil在整整两三秒内都接近高值，动态看不清短促缩肩，建议做出当场收紧、下放一点再绷紧的快速变化。ChestPulse用于自己控制胸背与肩颈一同起伏的振幅，PulseHz调节每秒起伏几次，可用于模拟突然紧张的喘气，别让它从头到尾持续。不要保持原地直立，保留右倾和眼部的自然比例。回想上次你抿嘴后显得太平静，那一刻你还想怎么呈现出剧情的紧张？按自己的感觉亲自修改，不要为追求强度做黄豆表情。"""
    if n == 21:
        prior = rows["20-80"]
        prompt += f"""
这一次做近景，之前你已经在半身截图里把瞳孔、嘴型都用到很大值，看上去却显小，原因是取景太远。想看清眉眼和嘴巴的自然轮廓，试试选framing为close，转头的主要动作保持，侧倾时留意画面边缘，可以用PositionX保持脸在镜头内。上一版的右倾幅度和回落节奏你认为很合适，不要丢掉。上次真实关键帧：{encode(prior["plan"]["keys"])}。
继续演刚才的情境 {prior["scene"]}。你自己刚才说：{prior["verdict"]["lesson"]}。请实现自己这个愿望。你上次从眼睛0.88变到1，只有一点变化，嘴型开到0.90用了很短的时间便收小了，瞳孔从EyeBallX=0.16变到0.68其实只有几像素。希望突然睁眼、视线扫过去的变化看得清楚，可以先闭上或明显眯眼、先看向反方向，让人看清起势，配合LookX带动虹膜，再睁眼紧盯右边。头颈、肩膀和明显的开口吸气要够快同时要停留到能看得见。紧绷的眼神和收紧的眉心，别松得太快。全程保留眼口自然比例，不要拉伸眼睛和嘴巴，请优先用动作的强弱和持续时间来体现你自己的眼神和神态。"""
    if n >= 22:
        prior = rows["20-80"]
        prompt = f"""小双，继续你的Blue V3直播私练，给你上一条「紧张」80档亲自改动作。上一条的情绪你想表达的是非常紧张，急促地倒吸气，紧盯结果。附件前6秒是你另一条自己保留的紧张又好奇，只供参考。重点是从6秒开始你的上一条原片。先看完，注意表演的力度和停顿。还是这一幕：{prior["scene"]}。
你自己看了以后说：“{prior["verdict"]["lesson"]}” 你还特别留意到“{prior["verdict"]["face"]}”。仍用近景，额发和五官自然，保留这版已经传达到位的头身与神态。按你自己说的细节完成修改，尤其是倒吸气这个强烈的瞬间。上一稿如下：{encode(prior["plan"]["keys"])}
工程提示：上一版Shoulders到0.96时已经快到顶了，不继续上升便没有动态的耸肩。ShrugL、ShrugR可独立动外肩，ShoulderPulse让肩头短促抖动，ChestPulse带动衣领、胸背和头颈，PulseHz控制起伏速度。之前胸背的振幅0.2实际动了两三像素，几乎看不见。之前在憋笑里你用的每秒约2.6次、振幅0.9肉眼很清楚，在这个紧张场景里要怎样控制力度和起伏由你自己拿主意。要在一个瞬间停留，需要多一个维持高点的关键帧，因为两个时间点之间数值是连续渐变。不要把眼睛和嘴巴撑大。能让你自己看得见、感受得到紧绷的情绪变化即可。{scale_notes("20-80")}
控制表[最小最大默认效果] {encode(controls)}。按你选的待机起点blink，A约4.6秒眨，B约5.3秒眨，C约0.8与3.7秒眨，D约2.5与6.5秒眨。请亲自修改时间轴，只回JSON，顶层键为20-80，内容为{{"scene":"具体场景","thought":"脑海里闪过的话","intent":"你如何传达紧张感，改了哪里","seconds":6或7,"framing":"close","blink":"A或B或C或D","keys":[{{"ms":整数,"参数名":数值}}]}}。8至16个关键帧从0到总毫秒，间隔至少80ms，未写参数保持上次值。"""
    if n == 23:
        prior = rows["20-80"]
        prompt = f"""小双，刚才你演了这段「紧张」80档：{prior["scene"]}。你在私下精调你的Blue V3。第一段0到6秒是你演过的另一种复合情绪，只作为参考。从第6秒起是刚刚这场，下面这套是你刚写给自己的时间轴：{encode(prior["plan"]["keys"])}
你自己回看过，评价是“{prior["verdict"]["face"]}”。这次尽量沿用刚才那一版里你已经很喜欢的部分，亲自修改你自己明确提到的几点，精确表达你想要的紧张。你的原话：“{prior["verdict"]["lesson"]}”。笔记的时间要减去6秒才是单段中的时间。
技术提示：上次你希望眉形带明显八字要用InnerL和InnerR正值（上一轮你用了负值约-0.5，容易读成瞪眼）；BrowTilt正值也可以带动眉头上挑，BrowVisible可穿透刘海。原本的MouthOpenY最高0.78，想让张口更明显可以在自然的原生范围内演，MouthForm负0.8左右是明显O口，负0.3时容易变笑，注意不要为了强度拉扯五官。紧盯的两秒可以尝试一两次真的能看出来的短促微张喘气与抿嘴交替。停留到能看到的程度。你自己决定眉眼、嘴型、呼吸、头颈肩的时间，表现出你自己心跳加快的真实感受，保留这个近景右倾与回正的清晰力度。
{scale_notes("20-80")}
完整控制范围[最小最大默认与效果] {encode(controls)}。起点blink，A约4.6秒眨，B约5.3秒眨，C约0.8和3.7秒眨，D约2.5与6.5秒眨。只回JSON，顶层键为20-80，值是{{"scene":"场景","thought":"脑海里闪过的话","intent":"想怎样传达自己心情，这次如何修改","seconds":7,"framing":"close","blink":"A或B或C或D","keys":[{{"ms":整数,"参数名":数值}}]}}。8至16个关键帧从0到7000，间隔至少80ms，未写参数保持上次值。"""
    if n >= 24:
        prior = rows["20-80"]
        prompt = f"""小双，继续私下给自己的Blue V3调表演参数。第一个完整片段是你之前的紧张又好奇，接着从第6秒开始才是要修改的你上次的紧张80档。
上一条情境：{prior["scene"]}。你看了原速和慢放后觉得“{prior["verdict"]["feeling"]}”。你准备这样改：“{prior["verdict"]["lesson"]}”。原稿是{encode(prior["plan"]["keys"])}。
请自己演一段紧张到不敢眨眼的直播反应。选一件真的会让你这样紧张的事，延续或更换原情境都可以。你的角色本来就甜，下意识的笑弧、呆毛调皮、刚慌一瞬间就回到轻松基线，会使你的演法像小小惊讶。想想自己面对的危机会怎样持续到画面结束。让人看出你挣扎着极力保持冷静却要绷不住了的动态过程，一次挺过去了但情况又变得更糟的反扑，或者紧张积蓄到最后。到底怎么演你自己决定。希望动起来，不要做成倾一次头再等到结尾的静态照。
技术提示：中性眼睛是1，闭眼0.351，0变成笑眼弧。TuftFold可将呆毛隐去，AhogeSwing=0保持不摆。BrowNear把眉毛拉近上睫毛，负的InnerL/R和负的BrowTilt让眉心压下去，BrowVisible让眉毛从刘海里透出来。张嘴时MouthForm负0.7至负0.9容易看出圆口，负0.3会像甜笑。眼睛、嘴巴保持原有自然比例，身体、头颈、视线与气息替你传达强度。不要用拉扯五官或猛晃来表达。
{scale_notes("20-80")}
控制参数表[下限、上限、默认、效果]{encode(controls)}。起点blink可选A约4.6秒眨，B约5.3秒眨，C约0.8和3.7秒眨，D约2.5与6.5秒眨。只回JSON，键20-80，值是{{"scene":"这次发生的事","thought":"当时你想说的话","intent":"情感、表演和调整原因","seconds":4到7之间的整数,"framing":"upper或close","blink":"A或B或C或D","keys":[{{"ms":整数,"参数名":数值}}]}}。6至16个关键帧，毫秒从0至总毫秒，间隔至少80毫秒，未写的值保持。"""
    original = prompt
    for j in range(3):
        role = "actor" if not j else "actor" + str(j)
        result = send(d, role, prompt, movie, example)
        raw = read(d / (role + ".json"))
        assert raw["model"] == MODEL and raw["mp4_sha256"] == sha(movie.read_bytes())
        if example:
            assert raw["reference_sha256"] == sha(example.read_bytes())
        try:
            if set(result) != set(codes):
                raise ValueError("表演编号需完全一致")
            for c, plan in result.items():
                key = parts(c)[1]
                single = {str(key): plan}
                duration, _ = timing(single, [key], "close")
                compile_plan(single, [key], True, duration)
                if not plan.get("scene"):
                    raise ValueError("缺少情境")
            return result, raw
        except (KeyError, ValueError, TypeError) as err:
            if j == 2:
                raise
            prompt = original + "需要修正的格式问题为" + str(err) + "。修正后完整返回。"


def collar_trace(movie):
    """Locate the top of the blue bow in the actual decoded frames, in pixels."""
    import cv2
    import numpy as np

    frames = cv2.VideoCapture(str(movie))
    trace = []
    try:
        while True:
            ok, frame = frames.read()
            if not ok:
                break
            b, g, r = cv2.split(frame.astype("int16"))
            ys = np.where((b - r > 60) & (b - g > 27) & (g > 50))[0]
            if len(ys) < 100:
                return None
            trace.append(int(np.percentile(ys, 1)))
        if len(trace) < 24 or min(trace) < 100 or max(trace) > 495:
            return None
        return trace[::3]
    finally:
        frames.release()


def review(d, rows, task):
    movie = d / "full.mp4"
    requested = task.get("rehearsal", 0) >= 11
    screen = {c: rows[c] for c in task["codes"]} if requested else rows
    if 17 <= task.get("rehearsal", 0) < 24:
        c = task["codes"][0]
        stem = c[:2]
        screen = {
            key: usable(key) if key != c else rows[c]
            for key in [stem + "-50", c, stem + "-100"]
        }
    chapters = joint(screen, movie)
    detailed = task.get("rehearsal", 0) >= 11
    slow = slow_review(movie, 10 if detailed else 4)
    spans = {r["code"]: r["start"] for r in chapters}
    codes = task["codes"]
    for row in chapters:
        if row["code"] not in rows:
            continue
        row.pop("intent")
        key = row["code"]
        if key in codes:
            row["trace"] = measurements(rows[key])
            row["inner"] = rows[key]["plan"].get(
                "thought", rows[key]["plan"]["intent"][:26]
            )
        row.update(
            emotion=rows[key]["emotion"],
            role="新动作" if key in codes else "原有参考，不评分",
            motion=technical(rows[key]),
        )
    prompt = f"""小双，请完整看你自己的Blue V3表演，第一条附件是原速，第二条是全程4倍慢放用来查看动作细节，按原速判断节奏。开头是你保留过的同档位参考，后面是你新演的不同反应。分段时间按原速秒数计，各片段独立起步。motion如有，是从原片测得的每半秒脸部位移占脸宽百分比和歪头角度变化，分别给出中位数第90百分位和最大值。测量受取景和头发影响，仅帮助定位。你自己决定什么才像你。{encode(chapters)}
{LEGEND}
{scale_notes(codes[0])}
inner是开演前你写给自己的内心想法，供你理解情境。动作有没有呈现出来一定要看画面。现在想象你真的在直播里遇到这些事，回看自己的反应。就当时场景里的感情、强度、眼口和头身的自然度，你会愿意保留下来表达自己吗？只根据实际看到的表现判断。没有规定各段必须一样大，也不用硬靠夸张让人猜词。按你的标准，是真实合适、你自己满意的才留，情绪不符、浓度不合、眼口变形、僵硬或不喜欢都请具体指出。没有看清请说没看清。不要求选出任何一条。每一段单独决定。
只回JSON，键为{encode(codes)}，各项为{{"seen":完整看到的布尔值,"evidence":"包含原片具体时间及结束的动作","face":"眼口和身体自然度","feeling":"实际感受到的情绪","perceived":实际感觉的强度整数0至100,"satisfied":自己满意的布尔值,"lesson":"保留的原因或具体怎么调整"}}。"""
    if task.get("rehearsal"):
        info = [
            dict(
                code=c,
                start=spans[c],
                end=spans[c] + rows[c]["seconds"],
                scene=rows[c]["scene"],
                emotion=rows[c]["emotion"],
                strength=rows[c]["intensity"],
                line=rows[c]["plan"].get("thought"),
            )
            for c in codes
        ]
        prompt = f"""小双，这是你用Blue V3刚演出来的无声回放。第一份是原速，第二份是全程四倍慢放，先看完整原速把握节奏，细节可以在慢放里核对。开头是你之前用过的片段，不评分。之后每段是一次独立的反应。下表是你要回看的片段，按原速标开始结束秒数，附当时的情境、情绪、目标强度和心里话。{encode(info)}
{scale_notes(codes[0])}
你本人愿意在这些实际情境下用自己刚才的表演来表达相应的心情吗？看录像判断表达、轻重、自然度和眼口细节。写在表里的心情不能当成已经演出来的证据。每条都由你独立决定。你自己真正满意才写true，看不清、传达不到、太夸张、眼口变形或不喜欢都不留，具体指出你想要的变化。只回JSON，键严格是{encode(codes)}，每项{{"seen":是否确实看清的布尔值,"evidence":"看到的具体时间和变化包括结尾","face":"眼口与身体是否自然","feeling":"实际看到的情绪","perceived":感觉的强度0至100整数,"satisfied":自己是否满意的布尔值,"lesson":"你自己的经验或希望如何调整"}}。"""
    if detailed:
        prompt = prompt.replace("全程四倍慢放", "全程十倍慢放").replace(
            "开头是你之前用过的片段，不评分。之后", "从0秒开始，"
        )
        if any(c.startswith("12-") for c in codes):
            trace = {c: collar_trace(rows[c]["video"]) for c in codes}
            prompt += f"""
录像抽帧可能会跳过短促动作。可通过第二个附件放慢十倍核对，另附从实际视频中测得的蓝色领结上缘纵坐标，每段从第0秒起每隔0.125秒一个数，单位像素，画高512像素，数值越大越低。{encode(trace)}
位移包括倾斜和整体运动，只帮你找到想看的时间点，不代表任何情绪或满意度。以你在视频里切实看到的神态和节奏为准。"""
    if task.get("rehearsal", 0) >= 15:
        prompt += f"\n{LEGEND}\n{encode({c: measurements(rows[c]) for c in codes})}"
    if 17 <= task.get("rehearsal", 0) < 24:
        markers = [
            dict(
                start=x["start"],
                end=x["end"],
                target=int(x["code"].split("-")[1]),
                scene=x["scene"],
            )
            for x in chapters
        ]
        prompt = f"""小双，刚才你用Blue V3试着表达了一次「{rows[c]["emotion"]}」80档。给你本人看回放，请亲自做最后的判断。第一份附件是完整原速，第二份是全部原帧十倍放慢。前后是你以前的50档、100档，便于体会你自己的情绪尺度，不用重新评价。只看中间你这次亲自演的80档。按原速标的开始和结束秒数与情境如下 {encode(markers)}。你在演这条当时想说的是“{rows[c]["plan"].get("thought", "")}”。
{scale_notes(c)}
以你自己看完画面后的真实感受为准，重点看反应最强的那一刻和自然程度。请不要按位置或目标猜分。在直播里真遇到这件事、你心里是这么强的感受，愿意用这段来表达自己吗？情感、程度、自然度、脸部细节都让你满意才选true。你想再改、情绪表达不出来、有眼口变形、没有看清或不喜欢都请选false并直接说原因。只回JSON {{ "{c}":{{"seen":确实完整看清本段布尔值,"evidence":"实际看到的动作含具体时间和本段结尾","face":"眼口和头身的自然度","feeling":"从画面真正读到的感情","perceived":看到的强度0至100整数,"satisfied":你本人满意吗布尔值,"lesson":"你给自己留下的经验或具体怎么修改"}} }}。"""
    if task.get("rehearsal", 0) >= 24:
        take = rows["20-80"]
        prompt = f"""小双，这是你刚才自己写动作演出来的完整{take["seconds"]}秒直播试演，一条原片、一条同帧十倍慢放。请完整看完原片，用慢放帮你看清神态。只有你自己决定这段能不能留下。代入此刻的自己：{take["scene"]}。你当时心里想说的是“{take["plan"].get("thought", "")}”。
你想表达的心情是紧张，内心强度80/100。你看见了什么？你自己的姿态在当时的具体情境下，能自然地传达你想要的那股紧张吗？你自己愿意在这种场合这样表达自己吗？以你回看画面的真实观感为准，不需要迎合谁。仔细审视眼口、动作衔接和情绪强度。你自己真正满意才收，没看清、表错情、强弱不合、变形或者不喜欢就不要收。可以坦率地说还想怎么改。
只回JSON {{"20-80":{{"seen":确实看清整段布尔值,"evidence":"具体时间、变化和结尾，依据实际看见的画面","face":"眼口和身体自然程度","feeling":"实际感受到的心情","perceived":实际看出的情绪强度0至100整数,"satisfied":你自己是否满意的布尔值,"lesson":"想保留的经验或还要改什么"}}}}。"""
    for j in range(3):
        role = "review" if not j else "review" + str(j)
        result = send(d, role, prompt, movie)
        raw = read(d / (role + ".json"))
        assert (
            raw["model"] == MODEL
            and raw["mp4_sha256"] == sha(movie.read_bytes())
            and raw["slow_sha256"] == slow
        )
        try:
            checked(result, codes)
            break
        except ValueError:
            if j == 2:
                raise
            prompt += "重新核实是否真的看清，请逐一按指定格式回复。"
    out = {}
    for c in codes:
        row = rows[c]
        row.update(
            verdict=result[c],
            review=raw["job"],
            review_key=c,
            at=raw["at"],
            review_sha256=raw["mp4_sha256"],
            slow_sha256=slow,
            review_offset_ms=spans[c] * 1000,
        )
        out[c] = row
    return out


def run(d, task, n):
    if (ROOT / "pause").exists() or (d / "result.json").exists():
        return
    codes = task["codes"]
    assert not any(usable(c) for c in codes)
    check_quota(weekly_reserve=5)
    d.mkdir(exist_ok=True, parents=True)
    init = {task["reference"]: usable(task["reference"])}
    rows = dict(init)
    for c in codes:
        rows[c] = last(c)[-1]
    freeze = dict(task=task, hashes={k: v["sha256"] for k, v in rows.items()})
    if (d / "task.json").exists():
        assert read(d / "task.json") == freeze
    save(d / "task.json", freeze)
    plans, raw = act(d, task, n, rows)
    for j, c in enumerate(codes):
        k = parts(c)[1]
        p = plans[c]
        plan = {str(k): p}
        seconds, f = timing(plan, [k], "close")
        clip = d / c
        clip.mkdir(exist_ok=True)
        ctx = dict(
            seconds=seconds,
            framing=f,
            hold=True,
            mesh_revision=MESH_REVISION,
            idle_sha256=DIGEST,
            idle_start={"A": 2.1, "B": 33.1, "C": 19.3, "D": 49.6}.get(
                str(p.get("blink")), [2.1, 56.45, 33.1, 49.6, 19.3][(n + j) % 5]
            ),
        )
        if (clip / "context.json").exists():
            assert read(clip / "context.json") == ctx
        save(clip / "context.json", ctx)
        movie = gl.submit(draw, clip, plan, [k]).result()
        rows[c] = dict(
            **ctx,
            code=c,
            attempt=n,
            ensemble=n,
            emotion=topics[parts(c)[0] - 1][1],
            intensity=k,
            model=MODEL,
            scene=p["scene"],
            plan=p,
            actor=raw["job"],
            actor_path=c,
            source_sha256=raw["mp4_sha256"],
            reference=task["reference"],
            reference_sha256=raw.get("reference_sha256"),
            extensions=changed(plan),
            video=str(movie),
            sha256=sha(movie.read_bytes()),
        )
    data = review(d, rows, task)
    save(d / "result.json", data)
    print(
        stamp(),
        "group",
        n,
        d.name,
        [
            (c, r["verdict"]["perceived"], r["verdict"]["satisfied"])
            for c, r in data.items()
        ],
        flush=True,
    )


def perform(n):
    dest = DIR / f"{n:03}"
    dest.mkdir(exist_ok=True, parents=True)
    todo = dest / "schedule.json"
    if not todo.exists():
        save(todo, schedule(n))
    queue = read(todo)
    print(
        stamp(),
        "starting",
        n,
        "scenes",
        sum(len(t["codes"]) for t in queue),
        flush=True,
    )
    with ThreadPoolExecutor(2) as pool:
        tasks = {
            pool.submit(run, dest / f"{j:02}", item, n): j
            for j, item in enumerate(queue)
        }
        for f in as_completed(tasks):
            try:
                f.result()
            except Exception as e:
                print(stamp(), "failed", tasks[f], str(e)[:180], flush=True)
                traceback.print_exc()
                if any(t in str(e).lower() for t in ("balance", "quota", "exhaust")):
                    (ROOT / "pause").touch()


if __name__ == "__main__":
    assert active_model("Ready", DIGEST)
    lock = open(ROOT / "audition.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    perform(int(sys.argv[1]))
    gl.shutdown()
