"""Local Windows control panel. The only persistent user data is a DPAPI blob."""

import ctypes
import json
import os
import queue
import re
import secrets
import subprocess
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from tkinter import filedialog

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import launcher

DATA = Path(os.getenv("LOCALAPPDATA", Path.home())) / "Xiaoshuang" / "Harbor"
CONFIG = DATA / "console.dat"
HOME = Path.home() / "XS-Voice-Local"
# 和像素直播间同一套颜色
BG = "#0c2230"
DEEP = "#091a26"
LINE = "#fffdf2"
EDGE = "#2f5a70"
TEXT = "#fdf8e4"
GOLD = "#ffd98a"
CORAL = "#f08a7c"
FONT = "Microsoft YaHei UI"  # 只给日志和输入框用，其他字都是画好的
ART = BASE / "console"
# 改了界面文字后要重新运行 make_console.py，否则新字会显示成问号
SKINS = [
    ("pixel", "像素直播间", "默认的直播画面。建议用 OBS 31 或更新的版本。"),
    ("night", "黄昏电台", "上一版的直播画面。"),
    ("classic", "旧版画面", "OBS 的浏览器源用不了时，选这个。"),
]
STEPS = [
    ("check", "检查连接", "核对账号、房间、弹幕和主持服务，不会开播。"),
    ("stress", "本地彩排", "录 40 秒画面和声音，只存在这台电脑上，不会开播。"),
    ("live", "公开开播", "先自动核对，再由小双决定是否开播。点了还会再问你一次。"),
]


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def protect(data, unlock=False):
    # CRYPTPROTECT_UI_FORBIDDEN. Never set CRYPTPROTECT_LOCAL_MACHINE.
    buf = ctypes.create_string_buffer(data)
    src = Blob(len(data), ctypes.addressof(buf))
    out = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    function = crypt.CryptUnprotectData if unlock else crypt.CryptProtectData
    function.argtypes = [
        ctypes.POINTER(Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(Blob),
    ]
    function.restype = wintypes.BOOL
    if not function(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.data))


def save(values):
    DATA.mkdir(parents=True, exist_ok=True)
    payload = protect(json.dumps(values, ensure_ascii=False).encode())
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_bytes(payload)
    tmp.replace(CONFIG)


def load():
    if not CONFIG.exists():
        return {}
    return json.loads(protect(CONFIG.read_bytes(), True).decode())


def options(mode, fields):
    if mode not in ("check", "stress", "live"):
        raise ValueError("未知操作")
    if not fields["password"] or (mode != "stress" and not fields["token"].strip()):
        raise ValueError(
            "请在连接设置里填写 OBS 密码。连接直播间时还需要 OpenBlive Token。"
        )
    if fields["port"] and not (
        fields["port"].isascii()
        and fields["port"].isdigit()
        and 0 < int(fields["port"]) < 65536
    ):
        raise ValueError("OBS 端口应为 1 到 65535，留空则自动检测。")
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(
            ("HER_", "XS_", "BLUE_", "PYTHON", "BILIBILIVE_", "FISH_", "MOSS_")
        )
    }
    env.update(
        XS_DESK="1",
        XS_HARBOR="0" if fields.get("classic") else "1",
        XS_STAGE_SKIN="night" if fields.get("skin") == "night" else "pixel",
        XS_ONE_SHOW=secrets.token_hex(16),
        PYTHONUTF8="1",
        HER_OBS_PASSWORD=fields["password"],
        HER_OBS_PORT=fields["port"],
    )
    if mode != "stress":
        env["HER_OPENBLIVE_TOKEN"] = fields["token"].strip()
        if mode == "live" and fields.get("research") is True:
            env["BLUE_PUBLIC_RESEARCH"] = "1"
        if mode == "live" and os.getenv("BLUE_STAGE_COLAB") == "1":
            env["BLUE_STAGE_COLAB"] = "1"
            env["BLUE_COLAB_COMMAND"] = os.environ.get("BLUE_COLAB_COMMAND", "[]")
        elif fields.get("drama") is True:
            env["BLUE_STAGE_DRAMA"] = "1"
    if fields["core"]:
        env["BLUE_CUBISM_CORE"] = fields["core"]
    if os.getenv("XS_KIT_HOME"):
        env["XS_KIT_HOME"] = os.environ["XS_KIT_HOME"]
    flags = {"check": [], "stress": ["--stress"], "live": ["--live"]}[mode]
    return [
        str(Path(sys.executable).with_name("python.exe")),
        "-X",
        "utf8",
        "-u",
        str(BASE / "launcher.py"),
        *flags,
    ], env


class Ink:
    """像素字。每个字从图里剪下来放大两倍，不依赖电脑上装了什么字体。"""

    def __init__(self):
        data = json.loads((ART / "ink.json").read_text("utf8"))
        self.spots = {
            c: (i % 32 * 12, i // 32 * 16, w)
            for i, (c, w) in enumerate(zip(data["chars"], data["widths"]))
        }
        self.sheets = {}
        self.made = {}

    def layout(self, text, width=None):
        spots, x, y, right = [], 0, 0, 1
        for c in text:
            sx, sy, w = self.spots.get(c) or self.spots["?"]
            # 句末标点不单独换到下一行
            if c == "\n" or (width and x + w * 2 > width and c not in "，。、？！」"):
                x, y = 0, y + 32
                if c == "\n":
                    continue
            spots.append((sx, sy, w, x, y))
            x += w * 2
            right = max(right, x)
        return spots, right, y + 32

    def stamp(self, image, color, spots):
        if color not in self.sheets:
            self.sheets[color] = tk.PhotoImage(file=str(ART / f"ink-{color}.png"))
        for sx, sy, w, x, y in spots:
            image.tk.call(
                image, "copy", self.sheets[color],
                "-from", sx, sy, sx + w, sy + 16, "-to", x, y, "-zoom", 2,
            )

    def text(self, text, color="cream", width=None):
        key = text, color, width
        if key not in self.made:
            spots, w, h = self.layout(text, width)
            image = tk.PhotoImage(width=w, height=h)
            self.stamp(image, color, spots)
            # 只留固定文字。计时每秒都变，存下来会越积越多
            if re.search(r"\d\d:\d\d", text):
                return image
            self.made[key] = image
        return self.made[key]


class Item:
    """画在场景里的一个选项。style 是 menu、box、stop 或 pick。"""

    def __init__(self, desk, layer, x, y, text, fn, *, w=0, h=44, style="menu", about="", value=None):
        self.desk, self.layer, self.text, self.fn = desk, layer, text, fn
        self.style, self.about, self.value = style, about, value
        self.on, self.down, self.badge = True, False, ("", "muted")
        width = desk.ink.layout(text)[1]
        self.area = x, y, w or width + 52, h
        self.tag = f"item{id(self)}"
        desk.items.append(self)

    def hit(self, x, y):
        a, b, w, h = self.area
        return a <= x < a + w and b <= y < b + h

    def fire(self):
        if self.on and self.layer in self.desk.layers():
            self.fn()

    def enable(self, on):
        if self.on != on:
            self.on, self.down = on, False
            self.paint()

    def note(self, text, color):
        if self.badge != (text, color):
            self.badge = text, color
            self.paint()

    def paint(self):
        d, (x, y, w, h) = self.desk, self.area
        d.scene.delete(self.tag)
        tags = (self.tag, self.layer)
        chosen = self.on and d.chosen is self
        nudge = 2 if self.down else 0
        ink = "dim" if not self.on else "gold" if chosen else "cream"
        mid = y + h // 2 + 1
        if self.style in ("box", "stop"):
            fill, line = BG, LINE
            if self.style == "stop":
                fill, line, ink = "#9c2f36", CORAL if self.on else EDGE, "cream" if self.on else "dim"
            if not self.on:
                line = EDGE
            if chosen:
                fill, line, ink = ("#c8434a", LINE, "cream") if self.style == "stop" else (GOLD, LINE, "navy")
            d.box(x, y + nudge, w, h, tags, fill, line)
            image = d.ink.text(self.text, ink)
            d.scene.create_image(x + w // 2, mid - 2 + nudge, image=image, tags=tags)
        else:
            mark = "▶" if chosen else ""
            if self.style == "pick":
                mark = "■" if self.value() else "□"
            if chosen and self.style == "menu":
                d.scene.create_rectangle(x, y + 3, x + w, y + h - 3, fill="#1d4558", outline="", tags=tags)
            for text, at, anchor, color in (
                (mark, x + 8 + nudge, "w", "gold" if self.on else "dim"),
                (self.text, x + 38 + nudge, "w", ink),
                (self.badge[0], x + w - 10, "e", self.badge[1]),
            ):
                if text:
                    d.scene.create_image(
                        at, mid, anchor=anchor, image=d.ink.text(text, color), tags=tags
                    )
        if self.layer not in d.shown():
            d.scene.itemconfigure(self.tag, state="hidden")


def safe_line(line, fields):
    for k in ("password", "token"):
        if fields[k]:
            line = line.replace(fields[k], "•••")
    return re.sub(r"(?:rtmps?|https?|wss?)://\S+", "（地址已隐藏）", line)


def build_panel(self, root):
    self.ink = Ink()
    self.items = []
    self.chosen = None
    self.pressed = None
    self.modal = None
    self.typing = None
    self.logging = False
    self.words = ("", "", "gold")
    self.scene = s = tk.Canvas(
        root, bg=BG, width=960, height=540, highlightthickness=0, takefocus=1
    )
    s.pack()
    self.art = {k: tk.PhotoImage(file=str(ART / f"{k}.png")) for k in ("room", "veil")}
    s.create_image(0, 0, anchor="nw", image=self.art["room"])

    # 左边的菜单。开播后换成控制，急停离其他按钮远一些
    self.box(36, 126, 330, 206, "home")
    self.starts = {
        key: Item(self, "home", 46, 138 + i * 46, name, lambda m=key: self.run(m), w=310, about=about)
        for i, (key, name, about) in enumerate(STEPS)
    }
    self.setup = Item(
        self, "home", 46, 276, "连接设置", self.settings, w=310,
        about="填 OBS 密码和直播间 Token，也可以换直播画面。",
    )
    self.box(36, 126, 330, 238, "live")
    s.create_rectangle(52, 172, 350, 174, fill=EDGE, outline="", tags="live")
    self.controls = {
        key: Item(self, "live", 46, 176 + i * 44, name, lambda k=key: self.command(k), w=310, about=about)
        for i, (key, name, about) in enumerate(
            [
                ("pause", "暂停", "先停一下，画面会显示稍事休息。"),
                ("resume", "继续", "从暂停的地方接着播。"),
                ("skip", "跳过这段", "结束现在这个节目，直接到下一段。"),
                ("end", "正常收尾", "让小双说完再见，再下播。"),
            ]
        )
    }
    self.controls["stop"] = Item(
        self, "stop", 754, 84, "急停", lambda: self.command("stop"), w=176, h=76, style="stop",
        about="立刻结束直播。平时请用「正常收尾」。",
    )
    Item(self, "corner", 754, 24, "日志", self.toggle_log, w=80, style="box",
         about="看程序每一步做了什么。")
    Item(self, "corner", 846, 24, "录像", self.reports, w=84, style="box",
         about="打开存放彩排录像和本场记录的文件夹。")

    # 日志是独立控件，会盖住画布上的一切，所以必须避开急停
    self.box(380, 168, 550, 194, "log")
    self.log = tk.Text(
        root, wrap="char", bd=0, padx=12, pady=8, spacing3=4, bg=BG, fg=TEXT,
        font=(FONT, 10), state="disabled", highlightthickness=0, selectbackground="#3c6a80",
    )
    self.log.tag_configure("time", foreground="#6d92a3")
    self.log.tag_configure("alert", foreground=CORAL)
    s.create_window(388, 176, anchor="nw", width=534, height=178, window=self.log, tags="log")

    # 小双的对话框
    self.box(30, 388, 900, 140, "talk")
    self.box(52, 368, 84, 42, "talk", fill=GOLD)
    s.create_image(94, 387, image=self.ink.text("小双", "navy"), tags="talk")

    s.bind("<Motion>", self.motion)
    s.bind("<ButtonPress-1>", self.press)
    s.bind("<ButtonRelease-1>", self.release)
    s.bind("<Leave>", lambda _: self.choose(None))
    for key, step in (("Up", -1), ("Left", -1), ("Down", 1), ("Right", 1)):
        s.bind(f"<{key}>", lambda _, n=step: self.move(n))
    for key in ("Return", "space"):
        s.bind(f"<{key}>", lambda _: self.chosen and self.chosen.fire())
    root.bind("<Escape>", lambda _: self.back())
    s.focus_set()
    self.refresh()


class Desk:
    def __init__(self, root):
        self.root = root
        self.child = None
        self.mode = None
        self.events = queue.SimpleQueue()
        self.preview = None
        self.active = False
        self.results = {}
        self.since = self.ticked = None
        root.title("小双直播间")
        root.configure(bg=BG)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        broken = False
        try:
            initial = load()
        except (OSError, ValueError):
            initial, broken = {}, True
        self.fields = {
            k: tk.StringVar(value=initial.get(k, ""))
            for k in ("password", "port", "token", "core")
        }
        self.research = tk.BooleanVar(value=initial.get("research") is True)
        self.drama = tk.BooleanVar(value=initial.get("drama") is True)
        skin = initial.get("skin") or ("classic" if initial.get("classic") else "pixel")
        if skin not in [key for key, *_ in SKINS]:
            skin = "pixel"
        self.skin = tk.StringVar(value=skin)
        build_panel(self, root)
        if broken:
            self.status(
                "以前的设置打不开",
                "请换回保存时用的 Windows 账户，或者在「连接设置」里重新填写。",
                "coral",
            )
        elif initial:
            self.status("准备好啦", "开播前先彩排一次吧，看看画面和声音。")
        else:
            self.status("初次见面", "先打开「连接设置」，填好 OBS 密码就能彩排。")
        self.write("彩排只需要打开 OBS。检查连接和公开开播，还要打开已登录的 OpenBlive Studio。")
        self.chosen = self.starts["check"] if initial else self.setup
        self.buttons()
        root.after(100, self.poll)

    # ---- 场景

    def box(self, x, y, w, h, tags, fill=BG, line=LINE):
        """和直播间弹幕同款的像素边框，四角缺一块。"""
        for inset, color in ((0, DEEP), (3, line), (6, fill)):
            a, b, c, d = x + inset, y + inset, x + w - inset, y + h - inset
            for box in ((a + 3, b, c - 3, d), (a, b + 3, c, d - 3)):
                self.scene.create_rectangle(*box, fill=color, outline="", tags=tags)

    def layers(self):
        """现在能点的部分。直播时急停始终能点。"""
        stop = ["stop"] if self.mode == "live" else []
        if self.modal:
            return [self.modal, *stop]
        return ["live" if self.mode == "live" else "home", "corner", *stop]

    def shown(self):
        return [
            "live" if self.mode == "live" else "home", "corner", "talk",
            *(["stop"] if self.mode == "live" else []),
            *(["log"] if self.logging and not self.modal else []),
            *([self.modal, "veil"] if self.modal else []),
        ]

    def arrange(self):
        shown = self.shown()
        for layer in ("home", "live", "corner", "stop", "log", "talk", "veil", "set", "ask"):
            self.scene.itemconfigure(layer, state="normal" if layer in shown else "hidden")
        if self.modal:
            self.scene.tag_raise("veil")
            self.scene.tag_raise("talk" if self.modal == "ask" else self.modal)
            self.scene.tag_raise(self.modal)
        # 弹出层挡住别的东西时，急停仍然在最上面
        self.scene.tag_raise("stop")

    def choose(self, item):
        if item is not None and (not item.on or item.layer not in self.layers()):
            item = None
        if item is self.chosen:
            return
        before, self.chosen = self.chosen, item
        for i in (before, item):
            if i in self.items:
                i.paint()
        self.arrange()
        self.speak()

    def speak(self):
        """选中某一项时念它的说明。出错和运行中的状态不能被盖掉。"""
        title, hint, color = self.words
        item = self.chosen
        if self.modal == "set":
            self.explain(item.about if item else "")
        elif item and item.about and not self.modal and color != "coral" and (
            not self.mode or item.layer in ("live", "stop")
        ):
            title, hint = item.text, item.about
        self.say(title, hint, color)

    def say(self, title, hint, color):
        if self.typing and self.typing[0] == (title, hint, color):
            return
        if self.typing and self.typing[1]:
            self.root.after_cancel(self.typing[1])
        self.scene.delete("words")
        spots, w, h = self.ink.layout(hint, 850)
        image = tk.PhotoImage(width=w, height=h)
        self.scene.create_image(
            56, 412, anchor="nw", image=self.ink.text(title, color), tags=("words", "talk")
        )
        self.scene.create_image(56, 446, anchor="nw", image=image, tags=("words", "talk"))
        if self.modal == "set":
            self.scene.itemconfigure("words", state="hidden")
        self.arrange()
        self.typing = [(title, hint, color), None, image]

        def step(at=0):
            # 警告马上全部显示，其他的一个字一个字打出来
            count = len(spots) if color == "coral" else 2
            self.ink.stamp(image, "cream", spots[at : at + count])
            self.typing[1] = (
                self.root.after(30, step, at + count) if at + count < len(spots) else None
            )

        step()

    def motion(self, event):
        found = next(
            (i for i in reversed(self.items) if i.layer in self.layers() and i.hit(event.x, event.y)),
            None,
        )
        self.choose(found)
        self.scene.configure(cursor="hand2" if self.chosen else "")

    def press(self, event):
        self.scene.focus_set()
        self.motion(event)
        self.pressed = self.chosen
        if self.pressed:
            self.pressed.down = True
            self.pressed.paint()
            self.arrange()

    def release(self, event):
        item, self.pressed = self.pressed, None
        if not item:
            return
        item.down = False
        if item in self.items:
            item.paint()
            self.arrange()
            # 按下后移开再松手，不算点击
            if item.hit(event.x, event.y):
                item.fire()

    def move(self, step):
        # 键盘不会自动走到急停上，避免误按
        items = [i for i in self.items if i.on and i.layer in self.layers() and i.style != "stop"]
        if items:
            at = items.index(self.chosen) + step if self.chosen in items else 0
            self.choose(items[at % len(items)])

    def open(self, layer):
        self.modal = layer
        self.chosen = self.pressed = None
        if not self.scene.find_withtag("veil"):
            self.scene.create_image(0, 0, anchor="nw", image=self.art["veil"], tags="veil")

    def back(self):
        if self.modal:
            layer, self.modal, self.chosen, self.pressed = self.modal, None, None, None
            self.items = [i for i in self.items if i.layer != layer]
            self.scene.delete(layer)
            self.scene.focus_set()
            self.arrange()
            self.typing and self.typing.__setitem__(0, None)
            self.speak()
        elif self.logging:
            self.toggle_log()

    def ask(self, title, hint, no, yes, fn):
        """在场景里确认。默认停在「不做」上。"""
        self.back() if self.modal else None
        self.open("ask")
        self.box(310, 214, 340, 136, "ask")

        def accept():
            self.back()
            fn()

        first = Item(self, "ask", 322, 228, no, self.back, w=316, h=52)
        second = Item(self, "ask", 322, 284, yes, accept, w=316, h=52)
        second.paint()
        self.chosen = first
        first.paint()
        self.arrange()
        self.say(title, hint, "gold")

    def toggle_log(self):
        self.logging = not self.logging
        self.arrange()
        self.log.see("end")

    def status(self, title, hint="", color="gold"):
        self.words = title, hint, color
        if not self.modal:
            self.chosen and self.chosen.layer != "corner" and self.choose(None)
            self.speak()

    def refresh(self):
        name = {key: text for key, text, _ in SKINS}[self.skin.get()]
        room = f"房间 {launcher.ROOM}" if launcher.ROOM else "还没配置直播间"
        image = self.ink.text(f"{room} · {name}", "muted")
        self.scene.delete("info")
        self.box(916 - image.width() - 32, 368, image.width() + 32, 42, ("info", "talk"))
        self.scene.create_image(900, 387, anchor="e", image=image, tags=("info", "talk"))
        self.arrange()

    def fields_now(self):
        return dict(
            drama=self.drama.get(),
            research=self.research.get(),
            skin=self.skin.get(),
            classic=self.skin.get() == "classic",
            **{key: v.get() for key, v in self.fields.items()},
        )

    def explain(self, text, color="muted"):
        self.scene.delete("explain")
        if text:
            self.scene.create_image(
                60, 404, anchor="nw", image=self.ink.text(text, color, 840), tags=("explain", "set")
            )

    def settings(self, problem=""):
        self.open("set")
        s = self.scene
        self.box(30, 20, 900, 500, "set")
        s.create_image(60, 40, anchor="nw", image=self.ink.text("连接设置", "gold"), tags="set")
        s.create_image(
            900, 40, anchor="ne", tags="set",
            image=self.ink.text("加密保存，只有这个 Windows 账户能打开", "muted"),
        )
        local = {k: tk.StringVar(value=v.get()) for k, v in self.fields.items()}
        research = tk.BooleanVar(value=self.research.get())
        drama = tk.BooleanVar(value=self.drama.get())
        skin = tk.StringVar(value=self.skin.get())

        def browse():
            f = filedialog.askopenfilename(
                parent=self.root,
                title="选择 Live2DCubismCore.dll",
                filetypes=[("Cubism Core", "Live2DCubismCore.dll")],
            )
            if f:
                local["core"].set(f)

        entries = {}
        for i, (key, name, width, note) in enumerate(
            [
                ("password", "OBS 密码", 640, ""),
                ("token", "OpenBlive Token", 640, ""),
                ("port", "OBS 端口", 160, "留空会自动检测"),
                ("core", "Cubism Core", 480, ""),
            ]
        ):
            y = 84 + i * 50
            s.create_image(60, y + 20, anchor="w", image=self.ink.text(name), tags="set")
            s.create_rectangle(260, y, 260 + width, y + 40, fill=EDGE, outline="", tags="set")
            entries[key] = field = tk.Entry(
                s, textvariable=local[key], show="●" if i < 2 else "", relief="flat", bd=6,
                bg=DEEP, fg=TEXT, insertbackground=TEXT, highlightthickness=0, font=(FONT, 12),
            )
            s.create_window(
                263, y + 3, anchor="nw", width=width - 6, height=34, window=field, tags="set"
            )
            if note:
                s.create_image(
                    276 + width, y + 20, anchor="w", image=self.ink.text(note, "muted"), tags="set"
                )
        Item(self, "set", 754, 232, "选择文件", browse, w=146, style="box",
             about="一般不用填，会自动找到。")

        picks = []

        def pick(x, y, name, about, value, fn):
            def change():
                fn()
                for item in picks:
                    item.paint()
                self.arrange()

            picks.append(Item(self, "set", x, y, name, change, style="pick", about=about, value=value))

        s.create_image(60, 314, anchor="w", image=self.ink.text("直播画面"), tags="set")
        x = 252
        for key, name, note in SKINS:
            pick(x, 292, name, note, lambda k=key: skin.get() == k, lambda k=key: skin.set(k))
            x += picks[-1].area[2] + 24
        s.create_image(60, 364, anchor="w", image=self.ink.text("声音和内容"), tags="set")
        pick(252, 342, "情绪语音", "说话的语气跟着小双的表情走。",
             drama.get, lambda: drama.set(not drama.get()))
        pick(424, 342, "科普查证", "聊科普时上网查资料，按量计费，每次主持最多查两个预设问题。",
             research.get, lambda: research.set(not research.get()))

        def commit(clear=False):
            values = {key: ("" if clear else var.get()) for key, var in local.items()}
            values["skin"] = "pixel" if clear else skin.get()
            values["classic"] = values["skin"] == "classic"
            values["research"] = False if clear else research.get()
            values["drama"] = False if clear else drama.get()
            try:
                if clear:
                    CONFIG.unlink(missing_ok=True)
                else:
                    save(values)
            except OSError:
                self.explain("没有保存成功，写不进本机的设置文件。", "coral")
                return
            for key, v in self.fields.items():
                v.set(values[key])
            self.skin.set(values["skin"])
            self.drama.set(values["drama"])
            self.research.set(values["research"])
            self.back()
            self.refresh()
            self.status("设置清空了" if clear else "记住啦", "" if clear else "可以去彩排看看效果。")

        Item(self, "set", 56, 456, "清除设置", lambda: commit(True), w=150, style="box",
             about="删掉这台电脑上保存的密码、Token 和选项。")
        Item(self, "set", 650, 456, "返回", self.back, w=110, style="box", about="不保存，直接回去。")
        Item(self, "set", 776, 456, "保存", commit, w=124, style="box")
        for item in self.items:
            if item.layer == "set":
                item.paint()
        self.arrange()
        self.scene.itemconfigure("words", state="hidden")
        self.explain(problem, "coral")
        entries["token" if problem and local["password"].get() else "password"].focus_set()

    def reports(self):
        if HOME.exists():
            os.startfile(HOME)
        else:
            self.status("还没有录像", "彩排过一次之后，这里就能打开了。")

    def write(self, text, alert=False):
        self.log.configure(state="normal")
        self.log.insert("end", datetime.now().strftime("%H:%M:%S") + "   ", "time")
        self.log.insert("end", text + "\n", "alert" if alert else "")
        self.log.see("end")
        self.log.configure(state="disabled")

    def onair(self, text, color):
        self.scene.delete("onair")
        # 画布不会替我们留住图片，计时的图要自己拿着
        self.clock = self.ink.text(text, color)
        self.scene.create_image(56, 152, anchor="w", image=self.clock, tags=("onair", "live"))
        if self.mode != "live":
            self.scene.itemconfigure("onair", state="hidden")

    def buttons(self):
        for key, item in self.starts.items():
            item.note(*(("进行中", "gold") if key == self.mode else self.results.get(key, ("", "muted"))))
            item.enable(not self.mode)
        self.setup.enable(not self.mode)
        for key, item in self.controls.items():
            item.enable(self.mode == "live" and (key == "stop" or self.active))
        if self.chosen and (not self.chosen.on or self.chosen.layer not in self.layers()):
            self.chosen = None
        for item in self.items:
            item.paint()
        if not self.active:
            self.onair("○ 还没开播", "muted")
        self.arrange()

    def run(self, mode):
        if self.mode or self.modal:
            return
        fields = self.fields_now()
        if mode == "live" and (launcher.ROOM is None or launcher.OWNER is None):
            self.status(
                "还不知道去哪个直播间",
                "请先在本机设置 STAGE_BILI_ROOM_ID 和 STAGE_BILI_OWNER_UID。",
                "coral",
            )
            return
        try:
            cmd, env = options(mode, fields)
        except ValueError as e:
            self.settings(str(e))
            return
        if mode == "live":
            self.ask(
                f"要在房间 {launcher.ROOM} 公开开播吗？",
                "会先核对账号、弹幕和音画，通过后由小双决定是否开播。这场大约 5 分钟，观众看得到。",
                "先不开",
                "公开开播",
                lambda: self.start(mode, cmd, env, fields),
            )
        else:
            self.start(mode, cmd, env, fields)

    def start(self, mode, cmd, env, fields):
        if self.mode:
            return
        title, hint = {
            "live": ("正在准备开播", "先核对账号、弹幕和音画。请保持 OBS 和 OpenBlive 打开。"),
            "stress": ("彩排中", "大约一分钟。只在本机录制，不会开播。"),
            "check": ("正在检查连接", "核对房间、弹幕、OBS 和主持服务。"),
        }[mode]
        self.mode = mode
        self.since = None
        self.status(title, hint)
        self.write(title)
        self.buttons()
        try:
            self.child = subprocess.Popen(
                cmd,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
                cwd=Path.home(),
            )
        except OSError:
            self.mode = None
            self.results[mode] = ("未通过", "coral")
            self.status("启动失败", "请确认已安装 Windows 64 位 Python 3.12。", "coral")
            self.write("请确认已安装 Windows x64 Python 3.12。", True)
            self.buttons()
            return

        def worker(child):
            for line in child.stdout:
                text = line.decode("utf-8", "replace").strip()
                if text:
                    self.events.put(safe_line(text, fields))
            self.events.put(child.wait())

        threading.Thread(target=worker, args=(self.child,), daemon=True).start()

    def show_preview(self, folder, version):
        self.hide_preview()
        path = HOME / folder / "operator-preview.png"
        try:
            source = tk.PhotoImage(file=str(path))
            image = source.subsample(
                max(1, (source.width() + 639) // 640, (source.height() + 419) // 420)
            )
        except (tk.TclError, OSError):
            self.write("预览已过期或不能读取，未上屏。")
            return
        self.preview = w = tk.Toplevel(self.root)
        w.title("待审核 · 仅本机可见")
        w.configure(bg=BG)
        w.image = image
        tk.Label(w, image=image, bg=BG).pack(padx=10, pady=10)

        def approve():
            if w is self.preview and path.is_file():
                self.command("approve " + version)
            self.hide_preview()

        for text, fn, side, ink, bg in (
            ("本次允许上屏", approve, "right", "navy", GOLD),
            ("关闭预览", self.hide_preview, "left", "cream", DEEP),
        ):
            tk.Button(
                w, image=self.ink.text(text, ink), command=fn, bg=bg, activebackground=LINE,
                relief="flat", bd=0, padx=16, pady=6, cursor="hand2", highlightthickness=3,
                highlightbackground=LINE, highlightcolor=GOLD,
            ).pack(side=side, padx=10, pady=10)
        w.protocol("WM_DELETE_WINDOW", self.hide_preview)

    def hide_preview(self):
        if self.preview:
            self.preview.destroy()
            self.preview = None

    def poll(self):
        while not self.events.empty():
            msg = self.events.get()
            if type(msg) is int:
                if self.active:
                    self.status(
                        "请立即核对停播状态",
                        "没有收到停播确认。请马上到 OBS 和 B 站直播中心查看。",
                        "coral",
                    )
                    self.write("未收到停播确认。请检查 OBS 和 B 站直播中心。", True)
                    self.results[self.mode] = ("待核对", "coral")
                elif msg:
                    self.status("没有完成", "原因写在上面的日志里，处理好可以再试一次。", "coral")
                    self.results[self.mode] = ("未通过", "coral")
                    self.logging = True
                else:
                    title, hint = {
                        "check": ("连接没问题", "可以去彩排一次，或者直接开播。"),
                        "stress": ("彩排通过", "点右上角「录像」，看看画面和口型。"),
                        "live": ("本场已结束", "辛苦啦。点右上角「录像」能看这场的记录。"),
                    }[self.mode]
                    self.status(title, hint, "aqua")
                    self.results[self.mode] = (
                        "已结束" if self.mode == "live" else "已通过",
                        "aqua",
                    )
                self.hide_preview()
                self.mode = self.child = None
                self.active = False
                self.buttons()
            else:
                if msg == "XS_PREVIEW_CLEAR":
                    self.hide_preview()
                    continue
                match = re.fullmatch(
                    r"XS_PREVIEW (Live-[0-9]{8}-[0-9]{6}) ([0-9]+-[0-9]+(?:-[0-9]+)?)",
                    msg,
                )
                if match and self.mode == "live":
                    self.show_preview(*match.groups())
                    continue
                self.write(msg)
                if "正在请求公开开播" in msg:
                    self.status("正在请求开播")
                if "OBS 已启动推流" in msg:
                    self.active = True
                    self.since = time.monotonic()
                    self.status("正在直播", "OBS 正在推流。观众端能不能看到，请用手机确认。")
                if "房间已核实停播" in msg:
                    self.active = False
                    self.status("已确认停播", "房间已经停播，正在收尾。", "aqua")
                if "尚未确认下播" in msg:
                    self.active = True
                    self.status(
                        "请立即核对停播状态",
                        "还没有确认下播。请马上到 OBS 和 B 站直播中心查看。",
                        "coral",
                    )
                self.buttons()
        if self.active and self.since and self.words[0] == "正在直播":
            sec = int(time.monotonic() - self.since)
            if sec != self.ticked:
                self.ticked = sec
                self.onair(f"● 直播中 {sec // 60:02}:{sec % 60:02}", "coral")
        elif self.active:
            self.onair("● 请核对状态", "coral")
        self.root.after(100, self.poll)

    def command(self, control):
        if self.mode != "live" or not self.child:
            return
        try:
            self.child.stdin.write(("/" + control + "\n").encode())
            self.child.stdin.flush()
            self.write(
                "已发送"
                + (
                    "上屏确认"
                    if control.startswith("approve ")
                    else self.controls[control].text
                )
                + "，等待节目响应。"
            )
        except (OSError, ValueError):
            self.status("控制断开了", "请马上到 OBS 和 B 站直播中心查看。", "coral")
            self.write("控制通道已断开，请检查 OBS 和 B 站直播中心。", True)

    def close(self):
        if self.mode == "live":
            self.ask(
                "还在直播，要急停吗？",
                "窗口会留着，等确认下播后才能关。平时请用「正常收尾」。",
                "不急停",
                "急停",
                lambda: self.command("stop"),
            )
        elif self.mode:
            self.status("还没忙完", "等检查或彩排结束，就能关窗口了。")
        else:
            self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    Desk(root)
    root.mainloop()
