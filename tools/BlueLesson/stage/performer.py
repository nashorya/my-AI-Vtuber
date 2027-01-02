"""Blue V3 event to performance protocol. No emotion-to-motion lookup."""

import json
import re
from pathlib import Path

from study import controls

LAYOUTS = json.loads(Path(__file__).with_name("layouts.json").read_text())
CHANNELS = [
    "EyeLOpen",
    "EyeROpen",
    "Cheek",
    "AngleZ",
    "BodyAngleZ",
    "BrowLY",
    "BrowRY",
    "MouthForm",
    "LipCurve",
    "LipTuck",
    "InnerL",
    "InnerR",
    "LidSlope",
    "Puff",
    "Shoulders",
    "Approach",
    "Nod",
    "EyeBallX",
    "EyeBallY",
    "AngleX",
    "AngleY",
    "BodyAngleX",
    "Turn",
]
AIMS = {"talk": ["chat", "gift", "rest"], "desktop": ["pen", "chat", "rest"]}


def checked_track(rows, mode):
    if not isinstance(rows, list) or not 2 <= len(rows) <= 12:
        raise ValueError("需要2至12帧")
    last = -1
    for row in rows:
        t = row.get("t")
        if (
            type(t) not in (float, int)
            or not last < t <= 100
            or t < 0
            or (last < 0 and t != 0)
        ):
            raise ValueError("t 应从0到100严格递增")
        last = t
        if row.get("look") not in AIMS[mode]:
            raise ValueError("该布局没有这个目标")
        for k, v in row.items():
            if k in ("look", "t"):
                continue
            if k not in CHANNELS + ["eyes", "head", "u", "v"]:
                raise ValueError(f"不能识别 {k}")
            lo, hi = (0, 1) if k in ("eyes", "head", "u", "v") else controls[k][:2]
            if type(v) not in (float, int) or not lo <= v <= hi:
                raise ValueError(f"{k}范围 {lo} 到 {hi}")


def unpack(answer):
    text = answer.strip()
    if text.startswith("```"):
        text = re.sub(r"^\x60{3}(?:json)?|\x60{3}$", "", text).strip()
    obj = json.loads(text)
    if not isinstance(obj, dict):
        raise TypeError("只返回一个对象")
    return obj


def contract():
    return (
        "\n你仍然是小双，你在独立的 Blue V3 皮套里做私下彩排。你自己决定往哪里看、什么时候看、情绪、强度、面部和身体参数。"
        "输入全部是模拟互动，无真实消费，不用宣布收到真实付费。说人话，有自己的观察，不要念参数。"
        "方向按你看到的屏幕，左负右正，上正下负。没有摄像头注视目标，rest 为自然放松。"
        "你可以给每个时间点选 look 目标，eyes=眼睛跟随强度，head=头跟随强度，均0到1，1为清楚可见的转动。"
        "可选u,v为区域内相对坐标0到1从左上起，默认看最新事件文字或跟着笔尖。"
        "t 为动作进度百分数0-100，首帧0。每个关键帧都写t、look，其他字段只写变化。"
        "可加下面这些直接控制，表情要能看懂，有准备和回弹，不要一味睁大眼或夸张黄豆笑脸。说话口型会叠加。\n"
        + "\n".join(
            f"{k} {controls[k][0]}..{controls[k][1]} 默认{controls[k][2]} {controls[k][3]}"
            for k in CHANNELS
        )
        + "\nAngleX、Turn、EyeBallX等是额外微调，头转动已有自动跟随。只用给出的键，返回紧凑JSON。"
    )


def request(link, mode, prompt, validate):
    correction = ""
    for i in range(3):
        reply = link.request(
            op="think", mode=mode, system=contract(), event=prompt + correction
        )
        try:
            obj = unpack(reply["text"])
            validate(obj)
            return dict(decision=obj, **{k: v for k, v in reply.items() if k != "text"})
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            if i == 2:
                raise
            correction = "\n上一次格式需修正：" + str(e)[:110]


def attention(link):
    prompt = """请你给接下来彩排时听消息、酝酿回应设计自己的下意识动作。不写口播。杂谈左为弹幕chat，右为礼物gift。画室左为画笔pen、右为弹幕chat。自然姿势rest。
拿到不同类型新消息时，你想怎么先看一眼、停下来读、想一想？画画时手仍在画。这三个小动作各有3秒，之后若还没开口，保持末帧叠加自然待机。让侧边视线和头部动作看得清，别一直正脸。你自己想出符合你个性的动作。返回三个数组，每个3到4个关键帧。
{"read":[{"t":0,"look":"...","eyes":0.9,"head":0.8},...],"gift":[...],"sketch":[...]}。read收到模拟弹幕，gift出现礼物卡，sketch作画时有人发言。"""

    def check(x):
        for k in ("read", "gift", "sketch"):
            checked_track(x[k], "desktop" if k == "sketch" else "talk")

    return request(link, "talk", prompt, check)


def respond(link, mode, event, history, library, state):
    menu = " ".join(
        k[:2] + v["emotion"] for k, v in library.items() if k.endswith("-50")
    )
    stage = (
        "杂谈布局。左边是弹幕 chat，右侧是礼物 gift，自己在正中。看到左、右事件可以分别转头看清内容。"
        if mode == "talk"
        else "画室。你的形象在右下，笔尖 pen 在左侧桌面上方，弹幕 chat 在右上方。你用逐笔画板画黑猫，记得边画边看视线目标。"
    )
    prompt = f"""你正和场控发来的模拟互动对话。{stage}刚才公开说过的话是{history[-4:]}。
现在画面状态：{state}。刚收到：{json.dumps(event, ensure_ascii=False)}。自由回应，别把先前没有的内容编成收到的消息。这个情景只用短短一句话，让听的人知道你看见的是什么。上次演过的表情，可在其上叠加你的新控制：{menu}。以上编号均可选 20、50、80、100 档（紧张20号无80档）。控制会随你的实际口播时长同步。选好一段自己的表演后，另外亲手写3至5个时间点的视线和脸部或身体参数变化，保持自然。大幅度看边角时 eyes 和 head 可以取0.9以上，别全程锁在一点。没有观众视角。画室工具支持 bow 蝴蝶结、game 游戏手柄、spark 小星星。只画出你在 draw 中选择的装饰。杂谈时draw为空列表。
返回一个JSON，格式 {{"text":"8至30字自然口播，不用标签","take":"编号两位-强度","weight":0.7,"keys":[{{"t":0,"look":"目标","eyes":0.9,"head":0.85,"AngleZ":2}},...],"draw":[]}}。weight 从0到1。"""

    def check(x):
        if x["take"] not in library:
            raise ValueError("错误编号")
        if type(x["weight"]) not in (float, int) or not 0 <= x["weight"] <= 1:
            raise ValueError("错误权重")
        if (
            not isinstance(x["text"], str)
            or not 2 <= len(x["text"]) <= 54
            or re.search(r"[\[\]@【】<>]|https?://|\d{6}|验证码|密码|私聊", x["text"])
        ):
            raise ValueError("口播格式不正确")
        if not isinstance(x["draw"], list) or set(x["draw"]) - (
            {"bow", "game", "spark"} if mode == "desktop" else set()
        ):
            raise ValueError("未知画笔")
        checked_track(x["keys"], mode)

    return request(link, mode, prompt, check)
