"""Desktop program surfaces. The model receives clean artwork without chat or answers."""

import math
from functools import lru_cache
from PIL import Image, ImageDraw, ImageOps
from panels import (
    font,
    box,
    txt,
    chip,
    paper,
    star,
    INK,
    CREAM,
    MINT,
    CORAL,
    BLUE,
    HONEY,
)
from sketchpad import path, oval
from her.live_program.audience import ANSWERS
from program import NAMES

PAINT = {
    "ink": INK,
    "mint": MINT,
    "gold": "#e99f36",
    "red": CORAL,
    "blue": BLUE,
    "violet": "#9258a8",
}


def curve(row):
    kind, color, *a = row
    pts = [(round(a[i] * 9.6), round(a[i + 1] * 5)) for i in range(0, len(a), 2)]
    if kind == "oval":
        (x, y), (l, b) = pts
        pts = oval((x + l) / 2, (y + b) / 2, (l - x) / 2, (b - y) / 2)
    elif kind == "curve":
        pts = path(pts[0], tuple(n for pt in pts[1:] for n in pt))
    return pts, PAINT[color]


def plot(lines, progress):
    img = Image.new("RGB", (962, 502), "#fffef6")
    d = ImageDraw.Draw(img)
    x, y = 480, 250
    for idx, row in enumerate(lines):
        if idx >= progress:
            break
        pts, color = curve(row)
        value = min(1, progress - idx) * (len(pts) - 1)
        last = int(value)
        x, y = pts[last]
        if last + 1 < len(pts):
            x += (pts[last + 1][0] - x) * (value - last)
            y += (pts[last + 1][1] - y) * (value - last)
        d.line([*pts[: last + 1], (x, y)], color, 9, joint="curve")
        d.ellipse((x - 4, y - 4, x + 4, y + 4), color)
    return img, (x + 160, y + 148)


def cat(d, x, y, r):
    def pt(a, b):
        return x + r * a, y + r * b

    d.polygon(
        [
            pt(-0.9, -0.15),
            pt(-0.84, -1.14),
            pt(0, -0.52),
            pt(0.84, -1.14),
            pt(0.9, -0.15),
        ],
        INK,
    )
    d.ellipse((*pt(-1, -0.75), *pt(1, 0.88)), INK)
    for z in (-0.44, 0.44):
        d.ellipse((*pt(z - 0.19, -0.18), *pt(z + 0.19, 0.27)), HONEY)
        d.ellipse((*pt(z - 0.063, -0.16), *pt(z + 0.063, 0.23)), INK)
    d.polygon([pt(-0.12, 0.33), pt(0.12, 0.33), pt(0, 0.45)], "#fa9d92")


def example_face():
    a = Image.new("RGB", (420, 420), "#a1ddd3")
    d = ImageDraw.Draw(a)
    d.ellipse((23, 23, 396, 396), "#fff0cc")
    cat(d, 210, 227, 131)
    d.polygon(star(303, 118, 51), HONEY)
    return a


def lane(d, x, i, name, chosen, active):
    y = 270
    box(
        d,
        (x - 182, y - 34, x + 182, y + 246),
        28,
        "#fff2da" if chosen else "#e4f4ef",
        CORAL if chosen else "#cce8df",
        4,
    )
    d.ellipse((x - 84, y - 3, x + 84, y + 161), "#acdeda")
    d.ellipse((x + 18, y + 15, x + 62, y + 59), HONEY)
    if i == 0:
        d.polygon(
            [(x - 25, y + 146), (x - 14, y + 48), (x + 14, y + 48), (x + 25, y + 146)],
            CREAM,
        )
        d.polygon([(x - 26, y + 44), (x, y + 18), (x + 26, y + 44)], CORAL)
        box(d, (x - 21, y + 45, x + 21, y + 65), 3, INK)
        d.rectangle((x - 10, y + 49, x + 10, y + 59), HONEY)
        d.polygon(
            [(x - 17, y + 81), (x + 17, y + 81), (x + 21, y + 105), (x - 21, y + 105)],
            CORAL,
        )
    elif i == 1:
        box(d, (x - 56, y + 55, x + 56, y + 139), 6, CREAM)
        d.polygon(
            [(x - 72, y + 58), (x - 45, y + 26), (x + 45, y + 26), (x + 72, y + 58)],
            CORAL,
        )
        box(d, (x - 33, y + 77, x + 33, y + 121), 3, "#fff0d0", INK, 4)
        d.line([(x - 31, y + 79), (x, y + 102), (x + 31, y + 79)], INK, 4)
    else:
        d.line((x, y + 18, x, y + 112), INK, 5)
        d.polygon([(x - 6, y + 25), (x - 6, y + 98), (x - 56, y + 98)], CREAM)
        d.polygon([(x + 6, y + 54), (x + 6, y + 98), (x + 47, y + 98)], CORAL)
        d.polygon(
            [
                (x - 65, y + 110),
                (x + 65, y + 110),
                (x + 39, y + 135),
                (x - 39, y + 135),
            ],
            INK,
        )
    d.arc((x - 84, y - 4, x + 84, y + 164), 35, 145, BLUE, 11)
    txt(d, (x, y + 202), f"{i + 1}   {name}", 31, CORAL if chosen else INK)
    if active:
        cat(d, x + 126, y + 9, 28)


@lru_cache(1)
def backdrop():
    a = paper()
    d = ImageDraw.Draw(a)
    d.rectangle((49, 68, 1220, 759), "#fffef6")
    return a


class Surface:
    def __init__(self, p):
        self.p = p
        self.progress = 0
        self.focus = (640, 405)

    def update(self):
        if self.p.quiz:
            self.progress = self.p.quiz.progress(self.p.now)

    def clean(self):
        p = self.p
        if p.quiz:
            self.update()
            return plot(p.quiz.board.lines, self.progress)[0]
        if p.reverse and p.reverse.visible:
            return plot(p.reverse.visible, len(p.reverse.visible))[0]
        if p.approved and p.entries.image:
            return p.entries.image
        if p.trip:
            return self.paint(p.now)[0].resize((768, 486))

    def review_panel(self, image, d, q):
        # The published picture and the clean image returned to the model stay frozen.
        r, now = q.review, self.p.now
        d.rectangle((99, 136, 1186, 700), "#fffef6")
        box(d, (79, 156, 794, 612), 28, "#fffef6", "#dfebdf", 3)
        replay = r.replay(now)
        n, progress = replay if replay else (0, r.frozen)
        art, cursor = plot(q.board.lines, progress)
        art = art.resize((672, 351), Image.Resampling.BILINEAR)
        image.paste(art, (100, 226))
        self.focus = (100 + (cursor[0] - 160) * 0.698, 226 + (cursor[1] - 148) * 0.699)
        if replay:
            name = "观众点播" if r.stroke.result() else "最后一笔"
            chip(d, 102, 174, f"{name}    第 {n} 笔慢放", CORAL, 21)
            if progress < min(n, r.frozen):
                x, y = self.focus
                d.ellipse((x - 10, y - 10, x + 10, y + 10), HONEY, INK, 2)
        elif r.frozen:
            chip(
                d,
                102,
                174,
                f"发「回放 1」到「回放 {math.ceil(r.frozen)}」选一笔",
                INK,
                20,
            )
        else:
            chip(d, 102, 174, "还没落笔就揭晓了", INK, 20)
        box(d, (815, 156, 1195, 612), 28, "#edf6ef")
        remaining = max(0, math.ceil(r.deadline - now))
        title = f"最佳误猜    {remaining} 秒" if remaining else "最佳误猜    已截止"
        txt(d, (1005, 197), title, 24, MINT)
        if not r.guesses:
            txt(d, (1005, 292), "这轮没有候选", 21)
        for i, (key, word) in enumerate(zip(r.miss.choices, r.guesses)):
            y = 254 + i * 54
            chosen = not remaining and r.miss.result() == key
            if chosen:
                box(d, (832, y - 23, 1178, y + 23), 16, "#ffe5b6")
            txt(d, (851, y), key, 21, CORAL, "lm")
            txt(d, (893, y), word, 21, INK, "lm")
            txt(d, (1159, y), f"{r.miss.counts()[key]} 票", 19, INK, "rm")
        d.line((841, 403, 1169, 403), "#b1d4c9", 2)
        txt(d, (1005, 438), "本场积分", 22, MINT)
        for i, (name, score) in enumerate(self.p.book.top()[:3]):
            y = 482 + i * 42
            while font(20).getlength(name) > 224:
                name = name[:-1]
            txt(d, (851, y), f"{i + 1}    {name}", 20, INK, "lm")
            txt(d, (1157, y), f"{score} 分", 20, INK, "rm")
        votes = q.ballot.counts()
        txt(
            d,
            (640, 669),
            f"下一题笔数      ＋1   {votes['+1']} 票         −1   {votes['-1']} 票",
            26,
            MINT,
        )

    def paint(self, t):
        p = self.p
        a = backdrop().copy()
        d = ImageDraw.Draw(a)
        chip(d, 68, 77, NAMES[p.scene], INK, 24)
        seconds = max(0, math.ceil(p.until - p.now))
        txt(
            d,
            (1201, 98),
            f"AI 小双    /    {seconds:02d} s"
            if p.director.air
            else f"AI 小双    /    本地彩排       {seconds:02d} s",
            22,
            MINT,
            "rm",
        )
        if p.quiz:
            q = p.quiz
            self.update()
            if q.ended is None:
                image, self.focus = plot(p.quiz.board.lines, self.progress)
                a.paste(image, (160, 148))
                x, y = self.focus
                d.line((x, y, x + 46, y - 64), INK, 15)
                d.line((x + 9, y - 12, x + 46, y - 64), HONEY, 10)
                txt(d, (640, 100), f"第 {int(self.progress)} / {q.board.limit} 笔", 25)
                txt(d, (640, 676), "猜到就发弹幕，答对立即停笔", 24, MINT)
            else:
                title = (
                    (q.winner + " 猜中了！" if q.winner else "时间到  ")
                    + "   "
                    + ANSWERS[q.subject][0]
                )
                txt(d, (640, 99), title, 29, CORAL)
                if getattr(p, "focused", False):
                    image, self.focus = plot(q.board.lines, q.review.frozen)
                    a.paste(image, (160, 148))
                else:
                    self.review_panel(a, d, q)
        elif p.trip:
            g = p.trip
            view = g.observe()
            txt(d, (640, 174), view["note"], 34)
            for i, name in enumerate(g.paths):
                lane(
                    d,
                    235 + i * 403,
                    i,
                    name,
                    name in g.route,
                    bool(
                        g.route and g.route[-1] == name and not (g.back and not g.done)
                    ),
                )
            if g.route:
                self.focus = (235 + 403 * g.paths.index(g.route[-1]), 370)
            if g.done:
                txt(
                    d,
                    (640, 578),
                    "挂件在 "
                    + view["answer"]
                    + "    /    路线  "
                    + " → ".join(g.route),
                    29,
                    CORAL,
                )
                txt(d, (640, 639), "  ·  ".join(view["missed"]), 23, MINT)
            elif g.hint:
                txt(d, (640, 590), "线索    " + g.hint, 31, MINT)
                txt(d, (640, 645), "小双选择    " + "   /   ".join(view["choices"]), 22)
            else:
                txt(
                    d,
                    (640, 577),
                    f"投票解锁线索    {max(0, math.ceil(g.poll.deadline - p.now))} 秒",
                    25,
                    MINT,
                )
                txt(
                    d,
                    (640, 641),
                    "       ".join(
                        f"{i + 1}  {n}    {g.poll.counts()[n]} 票"
                        for i, n in enumerate(g.poll.choices)
                    ),
                    27,
                )
        elif p.scene == "portrait":
            if p.approved and p.entries.image:
                name, style, *_ = p.entries.rows[p.entries.current]
                image = ImageOps.contain(p.entries.image, (428, 428))
                a.paste(image, (640 - image.width // 2, 390 - image.height // 2))
                txt(d, (640, 645), f"{name}    /    {style}", 29, MINT)
            else:
                cat(d, 640, 356, 104)
                txt(d, (640, 547), "发「评我」报名，发「撤回」取消", 32)
                txt(d, (640, 610), "温柔    /    吐槽    /    加辣", 25, MINT)
        elif p.scene == "reverse":
            r = p.reverse
            if r and r.visible:
                image, self.focus = plot(r.visible, len(r.visible))
                a.paste(image, (160, 148))
                txt(
                    d,
                    (640, 677),
                    r.status + "    " + "   ·   ".join(r.attempts[-2:]),
                    25,
                    MINT,
                )
            else:
                cat(d, 640, 355, 101)
                txt(d, (640, 548), r.status if r else "发「我来画」报名，小双来猜", 32)
                txt(d, (640, 610), "这一局小双看不到弹幕答案", 23, MINT)
        return a, self.focus, False
