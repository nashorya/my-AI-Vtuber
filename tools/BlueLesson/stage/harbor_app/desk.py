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
import tkinter as tk
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import launcher

DATA = Path(os.getenv("LOCALAPPDATA", Path.home())) / "Xiaoshuang" / "Harbor"
CONFIG = DATA / "console.dat"
HOME = Path.home() / "XS-Voice-Local"
BG = "#0d1830"
CARD = "#162748"
TEXT = "#f7f5ee"
AQUA = "#a4dfdf"
MUTED = "#b3c4de"
GOLD = "#ffdc9c"
FONT = "Microsoft YaHei UI"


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
    flags = {"check": [], "stress": ["--stress"], "live": ["--live"]}[mode]
    return [
        str(Path(sys.executable).with_name("python.exe")),
        "-X",
        "utf8",
        "-u",
        str(BASE / "launcher.py"),
        *flags,
    ], env


def button(parent, title, fn, bg=CARD, fg=TEXT, **opts):
    return tk.Button(
        parent,
        text=title,
        command=fn,
        font=(FONT, 10, "bold"),
        relief="flat",
        bd=0,
        bg=bg,
        fg=fg,
        activebackground=AQUA,
        activeforeground=BG,
        disabledforeground="#8397b5",
        cursor="hand2",
        highlightthickness=0,
        padx=opts.pop("padx", 14),
        pady=opts.pop("pady", 8),
        **opts,
    )


def safe_line(line, fields):
    for k in ("password", "token"):
        if fields[k]:
            line = line.replace(fields[k], "•••")
    return re.sub(r"(?:rtmps?|https?|wss?)://\S+", "（地址已隐藏）", line)


def build_panel(self, root):
    root.configure(bg=BG)
    banner = tk.Canvas(root, bg=BG, height=136, highlightthickness=0)
    banner.pack(fill="x")
    self.art = tk.PhotoImage(file=str(BASE / "web_scene" / "harbor-night.png"))
    self.art = self.art.subsample(max(1, self.art.width() // 820))
    banner.create_image(0, -82, anchor="nw", image=self.art)
    banner.create_rectangle(0, 0, 284, 136, fill=BG, outline="")
    banner.create_rectangle(282, 0, 285, 136, fill=GOLD, outline="")
    banner.create_line(30, 102, 239, 102, fill="#375278")
    banner.create_text(
        28, 44, text="小双的夜航", anchor="w", font=(FONT, 23, "bold"), fill=TEXT
    )
    banner.create_text(
        30,
        79,
        text=f"哔哩哔哩   /   {launcher.ROOM or '未配置'}",
        anchor="w",
        font=(FONT, 10),
        fill=AQUA,
    )
    banner.create_text(
        30,
        116,
        text="海边邮局     ·     黄昏电台",
        anchor="w",
        font=(FONT, 9),
        fill=MUTED,
    )
    self.setup = button(banner, "连接设置", self.settings, bg="#1d325c", fg=TEXT)
    self.setup.place(relx=1, x=-26, y=24, anchor="ne")

    body = tk.Frame(root, bg=BG)
    body.pack(fill="both", expand=True, padx=24, pady=(12, 14))

    self.row = row = tk.Frame(body, bg=BG)
    row.pack(fill="x")
    self.state = tk.StringVar(value="待机")
    tk.Label(
        row, textvariable=self.state, bg=BG, fg=AQUA, font=(FONT, 14, "bold")
    ).pack(side="left")
    self.info = tk.StringVar()
    tk.Label(row, textvariable=self.info, bg=BG, fg=MUTED, font=(FONT, 10)).pack(
        side="right"
    )
    self.refresh()

    self.actions = actions = tk.Frame(body, bg=BG)
    actions.pack(fill="x", pady=(12, 8))
    self.starts = []
    specs = [
        ("连接检查", "check", CARD, TEXT),
        ("本地彩排  ·  40 秒", "stress", AQUA, BG),
        ("公开开播", "live", GOLD, BG),
    ]
    for i, (name, key, btn_bg, btn_fg) in enumerate(specs):
        actions.columnconfigure(i, weight=2 if i == 1 else 1, uniform="action")
        b = button(
            actions,
            name,
            lambda m=key: self.run(m),
            bg=btn_bg,
            fg=btn_fg,
            pady=10,
        )
        b.grid(row=0, column=i, padx=(0 if i == 0 else 10, 0), sticky="ew")
        self.starts.append(b)

    ctl = tk.Frame(body, bg=BG)
    self.ctl = ctl
    self.controls = {}
    for label, key in [
        ("暂停", "pause"),
        ("继续", "resume"),
        ("跳过", "skip"),
        ("正常收尾", "end"),
        ("急停", "stop"),
    ]:
        is_stop = key == "stop"
        b = button(
            ctl,
            label,
            lambda k=key: self.command(k),
            bg="#4a202c" if is_stop else CARD,
            fg="#ffd1d0" if is_stop else TEXT,
            padx=18 if is_stop else 14,
            pady=10,
        )
        b.pack(
            side="right" if is_stop else "left",
            padx=(0, 0 if is_stop else 8),
        )
        self.controls[key] = b

    self.tail = tk.Frame(body, bg=BG)
    self.tail.pack(fill="x", side="bottom", pady=(6, 2))
    self.detail = button(
        self.tail, "运行日志", self.toggle_log, BG, MUTED, padx=10, pady=4
    )
    self.detail.pack(side="right")
    button(self.tail, "本场记录", self.reports, BG, MUTED, padx=10, pady=4).pack(
        side="right"
    )
    self.summary = tk.StringVar(value="本地彩排只需要 OBS，画面不会公开")
    tk.Label(
        self.tail,
        textvariable=self.summary,
        font=(FONT, 9),
        bg=BG,
        fg=MUTED,
        anchor="w",
    ).pack(side="left", fill="x", expand=True)

    self.detailed = False
    self.log = tk.Text(
        body,
        wrap="word",
        height=7,
        bd=0,
        padx=14,
        pady=10,
        spacing3=4,
        bg="#091329",
        fg="#d4e1f2",
        font=(FONT, 9),
        state="disabled",
        selectbackground="#46597e",
    )


class Desk:
    def __init__(self, root):
        self.root = root
        self.child = None
        self.mode = None
        self.events = queue.SimpleQueue()
        self.preview = None
        self.active = False
        root.title("小双的夜航   ·   直播控制台")
        root.configure(bg=BG)
        root.geometry("820x340")
        root.minsize(744, 340)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        try:
            initial = load()
        except (OSError, ValueError):
            initial = {}
            messagebox.showwarning(
                "本机设置",
                "无法解密已有设置。请使用保存设置的 Windows 账户，或重新填写。",
            )
        self.fields = {
            k: tk.StringVar(value=initial.get(k, ""))
            for k in ("password", "port", "token", "core")
        }
        self.research = tk.BooleanVar(value=initial.get("research") is True)
        self.drama = tk.BooleanVar(value=initial.get("drama") is True)
        self.classic = tk.BooleanVar(value=initial.get("classic", False))
        build_panel(self, root)
        self.write(
            "请先打开 OBS。连接检查和公开开播还需要启动已登录的 OpenBlive Studio。"
        )
        self.write("本地彩排使用随包语音和模拟弹幕，不连接直播间。")
        if not initial:
            self.write("首次使用请打开右上角「连接设置」，填写后即可保存。")
        self.buttons()
        root.after(100, self.poll)

    def refresh(self):
        self.info.set(
            ("经典画面" if self.classic.get() else "黄昏电台")
            + ("    /    Drama 3 情绪语音" if self.drama.get() else "")
            + "    /    "
            + ("本机已保存设置" if CONFIG.exists() else "首次使用请设置连接")
        )

    def fields_now(self):
        return dict(
            drama=self.drama.get(),
            research=self.research.get(),
            classic=self.classic.get(),
            **{key: v.get() for key, v in self.fields.items()},
        )

    def settings(self):
        w = tk.Toplevel(self.root)
        w.title("连接设置")
        w.configure(bg=BG)
        w.transient(self.root)
        w.grab_set()
        w.columnconfigure(1, weight=1)
        local = {k: tk.StringVar(value=v.get()) for k, v in self.fields.items()}
        research = tk.BooleanVar(value=self.research.get())
        drama = tk.BooleanVar(value=self.drama.get())
        classic = tk.BooleanVar(value=self.classic.get())

        def browse():
            f = filedialog.askopenfilename(
                parent=w,
                title="选择 Live2DCubismCore.dll",
                filetypes=[("Cubism Core", "Live2DCubismCore.dll")],
            )
            if f:
                local["core"].set(f)

        for i, (key, text) in enumerate(
            [
                ("password", "OBS WebSocket 密码"),
                ("token", "OpenBlive 鉴权 Token"),
                ("port", "OBS 端口（自动）"),
                ("core", "Cubism Core（自动）"),
            ]
        ):
            tk.Label(w, text=text, bg=BG, fg=TEXT, font=(FONT, 10)).grid(
                row=i, column=0, padx=18, pady=12, sticky="w"
            )
            tk.Entry(
                w,
                textvariable=local[key],
                show="●" if i < 2 else "",
                width=35,
                relief="flat",
                bg=CARD,
                fg=TEXT,
                insertbackground=TEXT,
                font=(FONT, 11),
            ).grid(row=i, column=1, ipady=6, sticky="ew", padx=(0, 15))
        button(w, "选择", browse).grid(row=3, column=2, padx=(0, 12))
        tk.Checkbutton(
            w,
            text="使用旧版画面（OBS 浏览器源不兼容时）",
            variable=classic,
            bg=BG,
            selectcolor=BG,
            fg=TEXT,
            activebackground=BG,
            activeforeground=TEXT,
            font=(FONT, 10),
        ).grid(row=4, columnspan=3, sticky="w", padx=15, pady=10)
        tk.Checkbutton(
            w,
            text="Drama 3 情绪语音（跟随小双的表情和强度）",
            variable=drama,
            bg=BG,
            selectcolor=BG,
            fg=TEXT,
            activebackground=BG,
            activeforeground=TEXT,
            font=(FONT, 10),
        ).grid(row=5, columnspan=3, sticky="w", padx=15, pady=(0, 10))
        tk.Checkbutton(
            w,
            text="杂谈科普查证（按量计费，每个主持进程最多查两个预设问题）",
            variable=research,
            bg=BG,
            selectcolor=BG,
            fg=TEXT,
            activebackground=BG,
            activeforeground=TEXT,
            font=(FONT, 10),
        ).grid(row=6, columnspan=3, sticky="w", padx=15, pady=(0, 10))
        tk.Label(
            w,
            text="密码和 Token 使用当前 Windows 账户加密保存。端口和 DLL 路径可以留空。",
            bg=BG,
            fg=MUTED,
            font=(FONT, 9),
        ).grid(row=7, columnspan=3, sticky="w", padx=18, pady=8)

        def commit(clear=False):
            values = {key: ("" if clear else var.get()) for key, var in local.items()}
            values["classic"] = False if clear else classic.get()
            values["research"] = False if clear else research.get()
            values["drama"] = False if clear else drama.get()
            try:
                if clear:
                    CONFIG.unlink(missing_ok=True)
                else:
                    save(values)
            except OSError:
                messagebox.showerror(
                    "保存失败", "无法写入本机加密设置，未保存。", parent=w
                )
                return
            for key, v in self.fields.items():
                v.set(values[key])
            self.classic.set(values["classic"])
            self.drama.set(values["drama"])
            self.research.set(values["research"])
            self.refresh()
            w.destroy()

        button(w, "清除本机设置", lambda: commit(True)).grid(
            row=8, column=0, padx=16, pady=16
        )
        button(w, "保存设置", commit, GOLD, BG).grid(
            row=8, column=1, columnspan=2, sticky="e", padx=16, pady=16
        )
        w.protocol("WM_DELETE_WINDOW", w.destroy)

    def toggle_log(self):
        self.detailed = not self.detailed
        if self.detailed:
            self.log.pack(
                fill="both",
                expand=True,
                after=self.ctl if self.mode == "live" else self.starts[0].master,
            )
            self.log.see("end")
        else:
            self.log.pack_forget()
        self.detail.configure(text="收起日志" if self.detailed else "运行日志")
        self.fit()

    def fit(self):
        h = 340 + (208 if self.detailed else 0)
        self.root.geometry(f"{max(self.root.winfo_width(), 820)}x{h}")

    def reports(self):
        if HOME.exists():
            os.startfile(HOME)
        else:
            messagebox.showinfo("本场记录", "首次运行后将创建本机记录目录。")

    def write(self, text):
        self.log.configure(state="normal")
        self.log.insert(
            "end", datetime.now().strftime("%H:%M:%S") + "    " + text + "\n"
        )
        self.log.see("end")
        self.log.configure(state="disabled")

    def buttons(self):
        if self.mode == "live" and not self.ctl.winfo_manager():
            self.actions.pack_forget()
            self.ctl.pack(fill="x", after=self.row, pady=(12, 8))
            self.fit()
        elif self.mode != "live" and self.ctl.winfo_manager():
            self.ctl.pack_forget()
            self.actions.pack(fill="x", after=self.row, pady=(12, 8))
            self.fit()
        for b in self.starts + [self.setup]:
            b.configure(state="disabled" if self.mode else "normal")
        for key, b in self.controls.items():
            b.configure(
                state="normal"
                if self.mode == "live" and (key == "stop" or self.active)
                else "disabled"
            )

    def run(self, mode):
        if self.mode:
            return
        fields = self.fields_now()
        try:
            if mode == "live" and (launcher.ROOM is None or launcher.OWNER is None):
                raise ValueError("请先在本机设置 STAGE_BILI_ROOM_ID 和 STAGE_BILI_OWNER_UID。")
            cmd, env = options(mode, fields)
        except ValueError as e:
            messagebox.showinfo("请先设置", str(e))
            self.settings()
            return
        if mode == "live" and not messagebox.askyesno(
            "确认公开开播",
            f"在 B 站房间 {launcher.ROOM} 公开直播一场？\n\n将先核对账号、弹幕和音画。通过后由小双决定是否开播。本次沿用 5 分钟节目预算。",
            default="no",
        ):
            return
        self.state.set(
            {
                "live": "正在准备公开直播",
                "stress": "本地彩排中",
                "check": "正在检查连接",
            }[mode]
        )
        self.summary.set(
            {
                "stress": "仅本地录制，不会开播",
                "check": "检查房间、弹幕、OBS 和主持服务",
                "live": "保持 OBS 和 OpenBlive 运行",
            }[mode]
        )
        self.write(self.state.get())
        self.mode = mode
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
            self.state.set("启动失败")
            self.write("请确认已安装 Windows x64 Python 3.12。")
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

        button(w, "本次允许上屏", approve, GOLD, BG).pack(
            side="right", padx=10, pady=10
        )
        button(w, "关闭预览", self.hide_preview).pack(side="left", padx=10, pady=10)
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
                    self.state.set("请立即核对停播状态")
                    self.write("未收到停播确认。请检查 OBS 和 B 站直播中心。")
                elif msg:
                    self.state.set("未完成，请查看日志")
                    if not self.detailed:
                        self.toggle_log()
                else:
                    self.state.set(
                        {
                            "check": "连接检查通过",
                            "stress": "本地彩排通过",
                            "live": "本场已结束",
                        }[self.mode]
                    )
                self.hide_preview()
                self.summary.set(
                    "本地彩排只需要 OBS，画面不会公开" if not msg else "请查看下方日志"
                )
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
                    self.state.set("正在请求开播")
                if "OBS 已启动推流" in msg:
                    self.active = True
                    self.state.set("OBS 正在推流")
                if "房间已核实停播" in msg:
                    self.active = False
                    self.state.set("已确认停播")
                if "尚未确认下播" in msg:
                    self.active = True
                    self.state.set("请立即核对停播状态")
                self.buttons()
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
                    else self.controls[control].cget("text")
                )
                + "，等待节目响应。"
            )
        except (OSError, ValueError):
            self.write("控制通道已断开，请检查 OBS 和 B 站直播中心。")

    def close(self):
        if self.mode:
            if self.mode == "live" and messagebox.askyesno(
                "本场仍在运行", "要急停本场吗？将保留窗口直到流程结束。", default="no"
            ):
                self.command("stop")
            elif self.mode != "live":
                messagebox.showinfo("正在运行", "请等待本地检查或彩排结束再关闭窗口。")
            return
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    Desk(root)
    root.mainloop()
