"""Offline studio composition. All event sources in this demo are explicitly simulated."""

import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from motion import rect, smooth
from sketchpad import Canvas, star

INK = "#233958"
MINT = "#177d79"
CREAM = "#fffcf2"
CORAL = "#dc625b"
BLUE = "#327eb1"
HONEY = "#ffbd58"
PALETTE = [MINT, BLUE, "#ab5972", "#917044"]


@lru_cache(70)
def font(size, b=True):
    import os

    if os.name == "nt":
        return ImageFont.truetype("msyhbd.ttc" if b else "msyh.ttc", size)
    name = "Bold" if b else "Regular"
    return ImageFont.truetype(
        "/usr/share/fonts/opentype/noto/NotoSansCJK-" + name + ".ttc", size, index=2
    )


def txt(d, pos, s, size=26, ink=INK, align="mm", bold=True):
    d.text(pos, s, font=font(size, bold), fill=ink, anchor=align)


def box(d, p, r, fill, stroke=None, width=2):
    d.rounded_rectangle(p, r, fill, outline=stroke, width=width)


def chip(d, x, y, s, color=INK, fs=20):
    w = round(font(fs).getlength(s)) + 40
    box(d, (x, y, x + w, y + 42), 21, color)
    txt(d, (x + w // 2, y + 20), s, fs, "white")
    return w


@lru_cache(64)
def wrap(s, sz, w):
    rows = []
    st = ""
    for ch in s:
        if font(sz).getlength(st + ch) > w:
            rows.append(st)
            st = ""
        st += ch
    if st:
        rows.append(st)
    return tuple(rows)


def card(surface, x, y, w, h, title, alt, gift=False):
    d = ImageDraw.Draw(surface)
    box(d, (x + 3, y + 6, x + w + 3, y + h + 6), 26, "#c8a789")
    box(d, (x, y, x + w, y + h), 26, "#fffdf5", "#f9f3da")
    box(d, (x + 10, y + 10, x + w - 10, y + 75), 21, "#ffebd8" if gift else "#d7f4ef")
    shade = CORAL if gift else MINT
    if gift:
        d.polygon(star(x + 41, y + 42, 18), shade)
    else:
        box(d, (x + 26, y + 28, x + 56, y + 51), 7, shade)
        d.polygon([(x + 34, y + 48), (x + 34, y + 58), (x + 44, y + 48)], shade)
        d.line([(x + 32, y + 37), (x + 49, y + 37)], CREAM, 3)
    txt(d, (x + 68, y + 41), title, 26, shade, "lm")
    txt(d, (x + w - 26, y + 42), alt, 17, shade, "rm")


def gift_box(d, x, y, zoom):
    def pt(a, b):
        return round(x + zoom * a), round(y + zoom * b)

    def outline(a, b, c, e, fill):
        box(
            d,
            (*pt(a, b), *pt(c, e)),
            round(zoom * 7),
            fill,
            "#a04d45",
            max(1, round(zoom * 4)),
        )

    for s in (-1, 1):
        pts = []
        for j in range(49):
            t = j / 48
            pts.append(
                pt(
                    s * (29 - 29 * math.cos(t * math.tau)),
                    -22
                    - 17 * (1 - math.cos(t * math.tau))
                    + 14 * math.sin(t * math.tau),
                )
            )
        d.polygon(pts, "#ffcf6d")
        d.line(pts, "#a04d45", round(4 * zoom), joint="curve")
    outline(-55, -9, 55, 62, "#fa7d75")
    outline(-63, -23, 63, 1, "#ff9680")
    outline(-12, -23, 12, 62, "#ffce68")
    for p, q, r in [(-84, 17, 12), (87, -20, 15), (76, 56, 9), (-66, -55, 9)]:
        d.polygon(star(*pt(p, q), r * zoom), "#ffbf45")


def paper():
    a = Image.new("RGB", (1280, 810), "#fff4db")
    d = ImageDraw.Draw(a)
    for x in range(12, 1280, 28):
        for y in range(8, 810, 28):
            d.ellipse((x, y, x + 2, y + 2), "#eadcbb")
    box(d, (34, 34, 1257, 787), 34, "#dfbf90")
    box(d, (26, 26, 1250, 780), 34, "#fffef6", "#efdbb6", 3)
    for x in range(72, 1220, 47):
        d.ellipse((x, 41, x + 10, 51), "#cfbd9d")
        box(d, (x + 1, 20, x + 9, 46), 4, "#76839a")
    chip(d, 65, 77, "小双的画室", INK, 23)
    txt(d, (1207, 100), "你画我猜   /   01", 24, MINT, "rm")
    for j, color in enumerate(["#233958", "#fa7d75", "#ffc552", "#4fc5b9", "#ffe9d0"]):
        x = 80 + j * 54
        d.ellipse((x, 697, x + 38, 735), color, outline=INK, width=2)
    txt(d, (1200, 715), "模拟互动   ·   本地彩排", 23, "#757585", "rm")
    return a


class Panels:
    def __init__(self, mode, backdrop, replay=False, *, air=False):
        self.mode = mode
        self.base = backdrop.copy()
        self.replay = replay
        self.logs = []
        self.gifts = []
        self.focus_id = None
        self.board = None
        self.labels = {}
        self.bar = Image.new("RGB", (1600, 90), "#1e3855")
        if mode == "desktop":
            self.board = Canvas(paper())
            self.bar = Image.new("RGB", (3180, 90), "#1e3855")
            d = ImageDraw.Draw(self.bar)
            for j in range(2):
                x = 1590 * j + 24
                for msg in [
                    "你画我猜",
                    "猜到就发弹幕",
                    "小双的画室",
                    "想添什么也可以告诉我",
                    "AI 小双" if air else "本地彩排",
                ]:
                    d.polygon(star(x, 45, 14), HONEY)
                    txt(d, (x + 30, 44), msg, 30, CREAM, "lm")
                    x += int(font(30).getlength(msg)) + 86
        x, y, w, _h = rect(mode, "chat")
        card(self.base, x + 13, y + 22, w - 26, 550, "弹幕", "现场" if air else "模拟")
        ax, ay, aw, ah = rect("talk", "avatar")
        crop = ax, ay, ax + aw, ay + ah
        if mode == "talk":
            x, y, w, _h = rect(mode, "gift")
            card(
                self.base,
                x + 13,
                y + 22,
                w - 26,
                550,
                "礼物",
                "现场" if air else "模拟",
                True,
            )
            self.art = self.base.crop(crop)
        else:
            self.art = backdrop.crop(crop).resize(
                rect(mode, "avatar")[2:], Image.Resampling.LANCZOS
            )

    def message(self, t, event):
        # The desktop layout has a single feed. Don't point the actor at an
        # invisible gift panel there.
        q = self.gifts if event["type"] == "gift" and self.mode == "talk" else self.logs
        q.append((t, event))

    def visible(self, history, t, count):
        recent = [(when, e) for when, e in history if when <= t]
        rows = recent[-count:]
        if self.focus_id is not None and not any(
            e["id"] == self.focus_id for _, e in rows
        ):
            for when, e in reversed(recent[:-count]):
                if e["id"] == self.focus_id:
                    rows[0] = when, e
                    break
        return rows

    def present(self, t):
        surface = self.base.copy()
        d = ImageDraw.Draw(surface)
        targets = {}
        x, y, _w, _h = rect(self.mode, "chat")
        logs = self.visible(self.logs, t, 3)
        selected = any(e["id"] == self.focus_id for _, e in logs)
        if not logs:
            txt(d, (x + 160, y + 271), "·   ·   ·", 36, "#9abebc")
        for n, (at, e) in enumerate(logs):
            l = x + 33
            top = 120 + n * 151 + int(14 * (1 - smooth((t - at) / 0.28)))
            gift = e["type"] == "gift"
            color = CORAL if gift else PALETTE[e["id"] % 4]
            if e["id"] == self.focus_id:
                box(d, (l - 8, top - 6, l + 258, top + 133), 16, "#fff0d5")
            d.ellipse((l, top, l + 32, top + 32), color)
            txt(d, (l + 16, top + 15), e["sender"][0], 18, "white")
            txt(d, (l + 45, top + 14), e["sender"], 22, color, "lm")
            message = ("礼物 · " if gift else "") + e["text"]
            sz = 25 if len(message) <= 18 else 22
            lines = wrap(message, sz, 252)
            for i, line in enumerate(lines[:3]):
                txt(d, (l + 1, top + 59 + i * 30), line, sz, INK, "lm", False)
            if n + 1 < len(logs):
                d.line((l, top + 136, l + 247, top + 136), "#ebe5d6", 2)
            if selected and e["id"] != self.focus_id:
                continue
            targets["chat"] = (
                0.48 + math.sin((t - at) * 5.8) * 0.25,
                (top + 59 + min(max(0, len(lines) - 1), int((t - at) * 1.35)) * 30)
                / 600,
            )
        if self.mode == "talk":
            x, y, _, _ = rect("talk", "gift")
            gifts = self.visible(self.gifts, t, 1)
            if gifts:
                at, e = gifts[0]
                dt = t - at
                gift_box(
                    d,
                    x + 160,
                    246 + 4 * math.sin(dt * 3.14),
                    (0.86 + 0.14 * smooth(dt / 0.2))
                    + 0.15 * math.sin(dt * 9) * math.exp(-dt * 2.2),
                )
                txt(d, (x + 160, 365), e["sender"], 27, CORAL)
                txt(d, (x + 160, 417), e["text"], 26, INK)
                targets["gift"] = (0.5, 0.42 + smooth(dt - 0.5) * 0.24)
                for j in range(12):
                    q = dt - (j % 4) * 0.12
                    if 0 < q < 1.25:
                        f = q / 1.25
                        px = x + 160 + math.cos(j * 2.4) * (45 + 88 * f)
                        d.polygon(
                            star(
                                px,
                                229 - math.sin(f * 3.14) * 132 + f * 153,
                                9 * (1 - f),
                            ),
                            HONEY if j % 2 else CORAL,
                        )
            else:
                txt(d, (x + 160, 271), "·   ·   ·", 36, "#e7b59c")
        else:
            page, nib, _running = self.board.paint(t)
            surface.paste(page, (0, 0))
            targets["pen"] = (nib[0] / 1280, nib[1] / 810)
            k = int(t * 70) % 1590
            surface.paste(self.bar.crop((k, 0, k + 1280, 90)), (0, 810))
        return surface, targets

    def finish(self, img, art, subtitle):
        x, y, _w, _h = rect(self.mode, "avatar")
        img.paste(art, (x, y))
        d = ImageDraw.Draw(img)
        text = "模拟互动   /   动作回放" if self.replay else "模拟互动   /   本地彩排"
        if self.mode == "talk":
            chip(d, 32, 606, text, INK, 18)
        elif self.replay:
            chip(d, 743, 66, "动作回放   /   本地彩排", INK, 19)
        if subtitle:
            fs = 35 if self.mode == "talk" else 32
            bw = round(font(fs).getlength(subtitle)) + 62
            cx = 800 if self.mode == "talk" else 640
            cy = 828 if self.mode == "talk" else 749
            box(d, (cx - bw / 2, cy - 34, cx + bw / 2, cy + 34), 27, INK)
            txt(d, (cx, cy - 2), subtitle, fs, "#fffbec")
        return img
