"""生成控制台用的像素字和房间图。只在改了界面文字或换背景后运行。

python make_console.py <960x540 的房间图.png>
需要 Pillow。控制台自己运行时只用标准库，所以字先画成图，不依赖电脑上装了什么字体。
"""

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
OUT = HERE / "console"
FONT = (
    HERE.parent
    / "web_scene/pixel/stage/pixel/font/fusion-pixel-12px-proportional-zh_hans.otf.woff2"
)
INKS = dict(
    cream="#fdf8e4", gold="#ffd98a", aqua="#8fd6cf", coral="#ff9b8a",
    muted="#9dbac6", dim="#56788a", navy="#0c2230",
)
COLS, W, H = 32, 12, 16


def main(room):
    OUT.mkdir(exist_ok=True)
    font = ImageFont.truetype(str(FONT), 12)
    text = (HERE / "desk.py").read_text("utf8") + "".join(map(chr, range(32, 127)))
    chars = "".join(sorted({c for c in text if c.isprintable()}))
    widths = [round(font.getlength(c)) for c in chars]
    assert max(widths) <= W
    mask = Image.new("1", (COLS * W, (len(chars) + COLS - 1) // COLS * H))
    draw = ImageDraw.Draw(mask)
    draw.fontmode = "1"
    for i, c in enumerate(chars):
        draw.text((i % COLS * W, i // COLS * H), c, font=font, fill=1)
    for name, color in INKS.items():
        sheet = Image.new("RGBA", mask.size)
        sheet.paste(color, mask=mask)
        sheet.save(OUT / f"ink-{name}.png", optimize=True)
    (OUT / "ink.json").write_text(
        json.dumps(dict(chars=chars, widths=widths), ensure_ascii=False), "utf8"
    )

    scene = Image.open(room).convert("RGB")
    assert scene.size == (960, 540)
    title = Image.new("1", (64, 18))
    draw = ImageDraw.Draw(title)
    draw.fontmode = "1"
    draw.text((1, 0), "小双直播间", font=font, fill=1)
    title = title.crop(title.getbbox()).resize([n * 5 for n in title.crop(title.getbbox()).size], 0)
    x, y = 42, 30
    for dx in (-5, 0, 5):
        for dy in (-5, 0, 5, 10):
            scene.paste("#0c2230", (x + dx, y + dy), title)
    scene.paste("#d99a4e", (x, y + 5), title)
    scene.paste("#fff6dc", (x, y), title)
    scene.save(OUT / "room.png", optimize=True)
    Image.new("RGBA", scene.size, (6, 18, 27, 175)).save(OUT / "veil.png", optimize=True)


if __name__ == "__main__":
    main(sys.argv[1])
