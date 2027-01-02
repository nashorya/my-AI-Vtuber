"""Private show planning, attribution and read-only launch/stop evidence."""

import json
import math
import os
import shutil
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from her.live_program.audience import public
from her.live_program.games import TOPICS

from performer import unpack
from program import DURATIONS, Slot, eligible, schedule


def window_bounds(values):
    if values is None:
        return None
    start, end = (datetime.fromisoformat(x) for x in values)
    if start.utcoffset() is None or end.utcoffset() is None or start >= end:
        raise ValueError("use increasing ISO timestamps with a timezone")
    return start.timestamp(), end.timestamp()


def fits(window, seconds, calls):
    if not 60 <= seconds <= 3600 or calls < 1:
        raise ValueError("invalid show length or call count")
    return window is None or eligible(time.time(), window, seconds / 60, True, calls)


@contextmanager
def stage_lease(directory):
    """One concurrent live host per workspace, including on Windows. No stale PID files."""
    with (Path(directory) / ".studio.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("local stage busy") from exc
        else:
            import fcntl

            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("local stage busy") from exc
        yield


def preflight(args, library, rules):
    from performer import checked_track

    issues = []
    if not shutil.which("ffmpeg"):
        issues.append("ffmpeg")
    if not Path(args.ready, "Blue-R15-HD.moc3").is_file():
        issues.append("Blue V3 Ready")
    if len(library) != 143:
        issues.append("143 takes")
    for name, mode in (("read", "talk"), ("gift", "talk"), ("sketch", "desktop")):
        checked_track(rules[name], mode)
    for child in (args.obs, args.events):
        if child and not (child.is_file() and os.access(child, os.X_OK)):
            issues.append("Rehearsal")
    if args.events and not all(
        os.environ.get(v) for v in ("HER_OPENBLIVE_TOKEN", "HER_ROOM")
    ):
        issues.append("OpenBLive session")
    if args.obs and not os.environ.get("HER_OBS_PASSWORD"):
        issues.append("OBS authentication")
    if not args.demo and not os.environ.get("BLUE_SSH"):
        issues.append("stage transport")
    if shutil.disk_usage(args.out).free < max(
        256_000_000,
        2_700_000_000
        if getattr(args, "endurance", False)
        else args.seconds * 1_500_000
        if not args.demo
        else 0,
    ):
        issues.append("recording space")
    if issues:
        raise ValueError("missing " + " / ".join(issues))


def plan(
    link,
    seconds,
    allowed,
    limit,
    *,
    settings=None,
    record=None,
    notes=None,
    air=False,
    focused=False,
):
    # Titles and chosen topics only, no dialogue or pre-rendered performance.
    prompt = """你是小双，自己决定今天是否想主持一场本地彩排。没有实际开播权限。自由决定主题、时长和节目，只定提纲和顺序，不生成台词。
返回 JSON，格式 {"go":true,"title":"20字以内","category":"互动绘画","order":["draw","trip","reverse","portrait"],"topics":["cat","rabbit"]}。
可以只杂谈，也能任选 talk 杂谈、draw 你画我猜、trip 游戏、reverse 猜画、portrait 头像锐评，order 按意愿填写1至8段，可以重复。自动补上开场、告别。可另给 seconds 整数选总时长，至少60，不超过可用秒数。题库只选提供的英文名，画画或猜画至少一个题。category 只选互动绘画、虚拟聊天、单机游戏之一，作为本地节目分类建议，不提交平台。"""
    if focused:
        prompt = (
            prompt.replace(
                '"draw","trip","reverse","portrait"', '"draw","talk","portrait"'
            )
            .replace("trip 游戏、reverse 猜画、", "")
            .replace("画画或猜画", "画画")
            .replace("、单机游戏", "")
        )
        prompt += "连线只在杂谈且现场明确允许时考虑。不要安排任何投票。"
    if air:
        prompt = prompt.replace(
            "本地彩排。没有实际开播权限。",
            "已获授权的B站公开直播。只有你决定现在愿意才返回go=true。",
        ).replace("作为本地节目分类建议，不提交平台", "标题和分类将提交平台")
    result = link.request(
        op="think",
        mode="talk",
        system=prompt,
        air=air,
        event=json.dumps(
            {
                "可用秒数": seconds,
                "调用上限": limit,
                "本场预算": settings or {},
                "表演复盘建议": notes or [],
                "演出范围": "B站公开直播" if air else "本机彩排",
                "题库": list(TOPICS),
                "公开素材": allowed,
            },
            ensure_ascii=False,
        ),
    )
    metrics = {
        "scene": "plan",
        "outcome": "invalid_outline",
        "turn_id": result.get("turn"),
        "usage": result.get("usage", {}),
        "quota": result.get("quota", []),
        "cost": result.get("cost"),
        "model_s": result.get("dt"),
    }
    if record is not None:
        record.append(metrics)
    choice = unpack(result["text"])
    if not isinstance(choice, dict) or type(choice.get("go")) is not bool:
        raise ValueError("invalid decision")
    if not choice["go"]:
        metrics["outcome"] = "declined"
        return None
    duration = choice.get("seconds", seconds)
    order = choice.get("order")
    topics = choice.get("topics", [])
    if (
        type(duration) is not int
        or not 60 <= duration <= seconds
        or not public(choice.get("title"), 20)
        or not choice["title"].isprintable()
        or choice.get("category", "互动绘画")
        not in ("互动绘画", "虚拟聊天", "单机游戏")
        or not isinstance(order, list)
        or not 1 <= len(order) <= min(8, duration // 12)
        or not all(
            isinstance(name, str)
            and name in DURATIONS
            and name != "outro"
            and (not focused or name in ("talk", "draw", "portrait"))
            for name in order
        )
        or not isinstance(topics, list)
        or len(topics) > 7
        or not all(isinstance(name, str) and name in TOPICS for name in topics)
        or not topics
        and any(k in ("draw", "reverse") for k in order)
    ):
        raise ValueError("invalid outline")
    topics = topics or list(TOPICS)
    base = schedule(duration, topics)
    if order == ["talk"]:
        slots = [Slot("talk", duration - base[-1].duration), base[-1]]
    else:
        slots = [base[0]]
        available = duration - base[0].duration - base[-1].duration
        total = sum(DURATIONS[k] for k in order)
        topic = 0
        for name in order:
            slots.append(
                Slot(
                    name,
                    available * DURATIONS[name] / total,
                    topics[topic % len(topics)],
                )
            )
            topic += int(name in ("draw", "reverse"))
        slots.append(base[-1])
    metrics["duration"] = duration
    metrics["programs"] = order
    metrics["outcome"] = "outline"
    metrics["category"] = choice.get("category", "互动绘画")
    return choice["title"], slots, metrics


def public_cards(path):
    if path is None:
        return []
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or len(rows) > 12:
        raise ValueError("invalid cards")
    return [
        r["text"]
        for r in rows
        if isinstance(r, dict)
        and r.get("scope") == "public"
        and r.get("approved") is True
        and r.get("source") in ("host", "published")
        and public(r.get("text"))
    ]


def recap(p, report):
    """No audience identifiers, tickets, avatars, message text or inferred delivery."""
    return dict(
        scope="bilibili" if report.get("public_broadcast") else "private_rehearsal",
        write_public_memory=bool(report.get("stage_memory", {}).get("public")),
        public_live=bool(report.get("public_broadcast")),
        subjects=[r["answer"] for r in p.log if r["event"] in ("won", "time_up")],
        routes=[r["action"] for r in p.log if r["event"] == "move"],
        opening=[
            dict(result=r["result"], first=r["first"], votes=r["votes"])
            for r in p.log
            if r["event"] == "opening_result"
        ],
        host_actions=[r["action"] for r in p.log if r["event"] == "host_action"],
        reviews=[
            dict(best=r["best"], stroke=r["stroke"], at=r["at"])
            for r in p.log
            if r["event"] == "review_result"
        ],
        next_vote=[
            r["result"]
            for r in p.log
            if r["scene"] == "outro" and r["event"] == "poll_closed"
        ],
        completed=p.stats["finished"] == 1,
        played=p.stats["played"],
        errors=p.stats["host_failure"],
        timing=report["selection_to_audio_s"],
        calls=p.calls,
    )


@dataclass(frozen=True)
class Status:
    """Input from a future room/OBS adapter. Suppress actions on ambiguous evidence."""

    room: str
    attempt: str
    stamp: float
    platform: int
    obs: bool
    frames: int
    sent: int
    video: bool = False
    audio: bool = False
    taken_over: bool = False


class AirCheck:
    def __init__(self, room, attempt, authorized=False):
        self.room = room
        self.attempt = attempt
        self.authorized = authorized
        self.last = None
        self.phase = "local"
        self.watermark = -math.inf

    def observe(self, s, now):
        old = self.last
        if not self.authorized:
            return "local"
        if s.taken_over or s.room != self.room or s.attempt != self.attempt:
            self.authorized = False
            self.phase = "handoff"
            return self.phase
        if (
            not all(
                type(t) in (float, int) and math.isfinite(t) for t in (s.stamp, now)
            )
            or type(s.platform) is not int
            or s.platform not in (0, 1, 2)
            or any(
                type(flag) is not bool
                for flag in (s.obs, s.video, s.audio, s.taken_over)
            )
            or any(type(x) is not int or x < 0 for x in (s.frames, s.sent))
            or not 0 <= now - s.stamp <= 5
            or self.watermark >= s.stamp
        ):
            self.last = None
            self.phase = "unknown"
            return self.phase
        self.watermark = s.stamp
        self.last = s
        if not s.obs and s.platform == 0:
            self.phase = "offline"
        elif s.platform == 2:
            self.phase = "replay"
        elif (
            s.platform == 1
            and s.obs
            and s.video
            and s.audio
            and old
            and now - old.stamp <= 5
            and old.platform == 1
            and old.video
            and old.audio
            and old.obs
            and s.frames > old.frames
            and s.sent > old.sent
        ):
            self.phase = "verified"
        else:
            self.phase = "unconfirmed"
        return self.phase


def configure_station(args, environment):
    """Optional workstation-only overrides. Ignore all these settings on an offline demo."""
    if not args.supervised or not args.model:
        return
    for name, flag in (
        ("HER_STAGE_VISITS", "visits"),
        ("HER_STAGE_REVIEWS", "follow_up"),
        ("HER_STAGE_NOTE", "transition_note"),
    ):
        if value := environment.get(name):
            folder = Path(value)
            if not folder.is_absolute() or not folder.is_dir():
                raise ValueError(
                    "workstation directories must be absolute and accessible"
                )
            setattr(args, flag, folder)
    for key, option, lower, upper in (
        ("HER_STAGE_MAX_SECONDS", "seconds", 60, 3600),
        ("HER_STAGE_MAX_CALLS", "calls", 2, 10000),
    ):
        if raw := environment.get(key):
            value = int(raw)
            if not lower <= value <= upper:
                raise ValueError("invalid local show budget")
            setattr(args, option, value)
    if port := environment.get("HER_STAGE_TIER_PORT"):
        args.tier_screen = int(port)
    if codec := environment.get("HER_STAGE_VOICE_TRANSPORT"):
        if codec not in ("pcm", "opus"):
            raise ValueError("unsupported stage audio transport")
        args.voice_transport = codec
    if chars := environment.get("HER_STAGE_VOICE_CHARS"):
        args.voice_limit = int(chars)
    if limit := environment.get("HER_STAGE_MODEL_LIMIT"):
        args.model_limit = limit.split()
        if len(args.model_limit) != 2:
            raise ValueError("expected a currency and amount")
    if weekly := environment.get("HER_STAGE_WEEKLY_RESERVE"):
        args.weekly_reserve = float(weekly)
    if short := environment.get("HER_STAGE_FIVE_HOUR_RESERVE"):
        args.five_hour_reserve = float(short)
