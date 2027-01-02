"""Typed host decisions, independent of OBS transport and operator paths."""

import json
from pathlib import Path

from her.live_program.audience import public

LAYOUTS = ("talk", "draw", "trip", "reverse", "portrait", "rest", "outro")
CATEGORIES = ("互动绘画", "虚拟聊天", "单机游戏")


def profile(path):
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if set(raw) != set(LAYOUTS):
        raise ValueError("expected seven OBS layouts")
    for row in raw.values():
        if (
            not isinstance(row, dict)
            or set(row) != {"scene", "source"}
            or not isinstance(row["scene"], str)
            or not row["scene"].strip()
            or row["scene"] == "Xiaoshuang"
            or row["source"] is not None
            and (not isinstance(row["source"], str) or not row["source"].strip())
        ):
            raise ValueError("invalid OBS layout")
    if len({row["scene"] for row in raw.values()}) != len(LAYOUTS):
        raise ValueError("layouts require distinct OBS scenes")
    return raw


class Director:
    def __init__(self, layouts=None):
        self.layouts = layouts or {}
        self.air = False
        self.override = None
        self.source = False
        self.category = "虚拟聊天"
        self.confirmed = None
        self.history = []

    def reset(self):
        self.override = None
        self.source = False

    def target(self, p):
        if p.pause or p.rest_until is not None or p.recovery:
            return "rest", False
        return self.override or p.scene, self.source

    def context(self, p):
        goal, visible = self.target(p)
        focused = getattr(p, "focused", False)
        layouts = {
            k: v
            for k, v in self.layouts.items()
            if not focused or k not in ("trip", "reverse")
        }
        return {
            "范围": "B站公开直播" if self.air else "本机录制",
            "标题": p.title,
            "分类": self.category,
            "当前OBS回执": self.confirmed,
            "目标布局": goal if self.layouts else None,
            "布局用途": "talk杂谈 draw画室 portrait锐评 rest休息 outro告别"
            if focused
            else "talk杂谈 draw画室 trip游戏 reverse猜画 portrait锐评 rest休息 outro告别",
            "可选布局": list(layouts),
            "可开关图层的布局": [k for k, v in layouts.items() if v["source"]],
            "目标图层显示": visible,
        }

    def check(self, p, obj):
        if not isinstance(obj, dict) or set(obj) - {
            "switch_scene",
            "set_source",
            "set_title",
        }:
            raise ValueError("unknown director command")
        target = self.override or p.scene
        if "switch_scene" in obj:
            target = obj["switch_scene"]
            if (
                not isinstance(target, str)
                or target not in self.layouts
                or (getattr(p, "focused", False) and target in ("trip", "reverse"))
            ):
                raise ValueError("scene unavailable")
        if "set_source" in obj and (
            type(obj["set_source"]) is not bool
            or not self.layouts.get(target, {}).get("source")
        ):
            raise ValueError("unavailable overlay")
        if "set_title" in obj:
            meta = obj["set_title"]
            if (
                not isinstance(meta, dict)
                or set(meta) != {"title", "category"}
                or not public(meta["title"], 20)
                or not meta["title"].isprintable()
                or meta["category"] not in CATEGORIES
            ):
                raise ValueError("invalid local metadata")

    def apply(self, p, obj):
        self.check(p, obj)
        if "switch_scene" in obj:
            if obj["switch_scene"] != (self.override or p.scene):
                self.source = False
            self.override = obj["switch_scene"]
        if "set_source" in obj:
            self.source = obj["set_source"]
        if "set_title" in obj:
            p.title = obj["set_title"]["title"]
            self.category = obj["set_title"]["category"]
            p.note("metadata_changed", category=self.category)
        if "switch_scene" in obj or "set_source" in obj:
            layout, source = self.target(p)
            p.note("host_layout", layout=layout, source=source)

    def acknowledge(self, code):
        if not 0 <= code < 2 * len(LAYOUTS):
            raise ValueError("invalid scene response")
        self.confirmed = {"layout": LAYOUTS[code // 2], "visible": bool(code % 2)}
        self.history.append(self.confirmed)
