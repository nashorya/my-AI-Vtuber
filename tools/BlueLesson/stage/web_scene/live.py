"""Live OBS source. Restrict the page to this session on the loopback interface."""

import base64
import io
import json
import math
import os
import secrets
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np
from motion import REST, render_pose
from obs_pipe import SoundClock
from program import ANSWERS, NAMES
from record import BLOCK, FPS
from showboard import curve
from tier_screen import thumbnail
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Response
from websockets.sync.server import serve

from .geometry import WebMesh

ROOT = Path(__file__).parent
PIXEL = ROOT / "pixel"
MIME = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".png": "image/png",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
}


def pixel_skin():
    """像素直播间为默认画面。XS_STAGE_SKIN=night 换回原来的夜航画面。"""
    return os.getenv("XS_STAGE_SKIN", "pixel") != "night"


def encoded(data):
    return base64.b64encode(data).decode("ascii")


def pack(obj):
    return json.dumps(
        obj, ensure_ascii=False, allow_nan=False, default=float, separators=(",", ":")
    )


def atlas():
    # 皮套贴图不进仓库，由安装包提供
    return (ROOT / "atlas.webp").read_bytes()


def pixel_page():
    def read(name):
        return (ROOT / name).read_text(encoding="utf-8")

    html = (PIXEL / "index.html").read_text(encoding="utf-8")
    for mark, name in (("<!-- webgl -->", "webgl.js"), ("<!-- live -->", "live.js")):
        if html.count(mark) != 1:
            raise ValueError("像素画面文件不完整")
        html = html.replace(mark, f"<script>{read(name)}</script>")
    return html.encode()


def pixel_assets():
    return {
        "app/" + path.relative_to(PIXEL).as_posix(): (
            MIME[path.suffix],
            path.read_bytes(),
        )
        for path in PIXEL.rglob("*")
        if path.suffix in MIME
    }


def page(air):
    def read(name):
        return (ROOT / name).read_text(encoding="utf-8")

    css = read("live.css")
    js = "\n".join(
        [
            read("webgl.js"),
            read("stage.js").split("async function startPreview")[0],
            read("night_view.js"),
            read("live.js"),
        ]
    )
    html = read("broadcast.html").replace(
        "</head>", f'<link rel="icon" href="data:,"><style>{css}</style></head>'
    )
    html = html.replace("</i>LIVE", "</i>AI · LIVE" if air else "</i>本地彩排")
    return html.replace("</body>", f"<script>{js}</script></body>").encode()


def panel(screen, t, targets, *, sheet=True):
    p = screen.p
    waiting = (
        "稍事休息"
        if p.pause or p.rest_until is not None
        else "稍等一下"
        if p.recovery
        else ""
    )
    data = {
        "program": p.scene,
        "scene": "talk",
        "chat": [],
        "gift": None,
        "caption": "",
        "progress": 0,
        "clock": time.strftime("%H:%M"),
        "notice": waiting,
        "poll": "",
    }
    if waiting:
        return data
    for _, row in screen.view.visible(screen.view.logs, t, 3):
        data["chat"].append([row["sender"], row["text"]])
    for when, row in screen.view.visible(screen.view.gifts, t, 1):
        if t - when < 7:
            data["gift"] = [row["sender"][:15], row["text"][:23]]
    if p.budget_ending:
        data["poll"] = "今天先到这里，下次见"
    elif p.scene in ("talk", "outro") and p.poll_visible():
        vote = p.poll
        if p.opening_tally or p.outro_tally:
            winner = vote.result()
            if winner:
                data["poll"] = ("接下来  " if p.scene == "talk" else "下期  ") + winner
            elif p.scene == "talk" and vote.ballots:
                data["poll"] = "平票，按原计划"
        else:
            counts = vote.counts()
            seconds = max(0, math.ceil(vote.deadline - p.now))
            options = [
                f"{i} {name}" + (f"  ·  {counts[name]}票" if counts[name] else "")
                for i, name in enumerate(vote.choices, 1)
            ]
            # Keep numerals and labels together, even as counts change.
            rows = (
                ["　　".join(options[i : i + 2]) for i in range(0, len(options), 2)]
                if len(options) > 3
                else ["　".join(options)]
            )
            data["poll"] = "\n".join([f"发数字点播　{seconds} 秒", *rows])
    if p.mode != "desktop":
        return data
    sec = max(0, math.ceil(p.until - p.now))
    data.update(
        scene="draw",
        title="你画我猜" if p.scene == "draw" else NAMES[p.scene],
        round="",
        timer=f"{sec // 60:02}:{sec % 60:02}",
        paths=[],
    )
    q = p.quiz
    if q and (q.ended is None or getattr(p, "focused", False)):
        if q.ended is None:
            screen.surface.update()
            progress = screen.surface.progress
            left = max(0, math.ceil(q.deadline - p.now))
            data.update(
                progress=progress,
                timer=f"{left // 60:02}:{left % 60:02}",
                round=f"第 {min(int(progress) + 1, q.board.limit)} / {q.board.limit} 笔",
            )
        else:
            progress = q.review.frozen
            data.update(
                progress=progress,
                timer=ANSWERS[q.subject][0],
                round=(q.winner[:9] + "猜中了！") if q.winner else "时间到",
            )
        for stroke in q.board.lines:
            pts, color = curve(stroke)
            data["paths"].append(
                [color, [[round(x * 1000 / 960, 2), round(y * 1.2, 2)] for x, y in pts]]
            )
        if data["paths"]:
            j = min(len(data["paths"]) - 1, int(progress))
            pts = data["paths"][j][1]
            x, y = pts[round(min(1, progress - j) * (len(pts) - 1))]
            targets["pen"] = (x / 1000, y / 600)
    elif p.scene == "portrait" and not sheet:
        # 像素画面自己排榜单和头像，不需要整张画板图
        targets["pen"] = (0.5, 0.48)
    else:
        # Use the program's existing moderated board and invalidate it on every
        # consent, withdrawal or scene edge, independent of the refresh rate.
        key = (
            p.index,
            p.epoch,
            p.approved,
            getattr(p.entries, "version", None),
            repr(getattr(p.reverse, "visible", None)),
            int(t * 5),
        )
        if key != getattr(screen, "board_key", None):
            board, focus, _ = screen.surface.paint(t)
            buf = io.BytesIO()
            board.convert("RGB").save(buf, "JPEG", quality=87)
            screen.board_key = key
            screen.board_jpg = encoded(buf.getvalue())
            screen.board_focus = (focus[0] / 1280, focus[1] / 810)
        data["sheet"] = screen.board_jpg
        targets["pen"] = screen.board_focus
    return data


class WebActor:
    harbor = True

    def __init__(self, ready, *, air=False, calibration=False, tiers=None):
        if air and calibration:
            raise ValueError("禁止在直播中校准")
        self.mesh = WebMesh(Path(ready))
        self.sound = None
        self.pcm2 = False
        self.ready = threading.Event()
        self.condition = threading.Condition()
        self.closing = False
        self.controls = deque()
        self.restarts = self.shown = 0
        self.serial = 0
        self.seen = time.monotonic()
        self.failure = None
        self.pixel = pixel_skin()
        self.tiers = tiers if self.pixel else None
        self.board = self.board_key = None
        self.calibration = calibration
        self.complete = threading.Event()
        self.prefix = "/" + secrets.token_hex(24) + "/"
        mesh = self.mesh
        init = {
            "meshes": mesh.topology,
            "uv": encoded(mesh.uv),
            "indices": encoded(mesh.indices),
            "calibration": calibration,
        }
        self.last = self.make(
            render_pose(REST.copy(), 9),
            0,
            {
                "program": "talk",
                "scene": "talk",
                "chat": [],
                "gift": None,
                "progress": 0,
                "clock": time.strftime("%H:%M"),
                "caption": "",
                "notice": "",
                "poll": "",
            },
        )
        self.assets = {
            "": ("text/html; charset=utf-8", pixel_page() if self.pixel else page(air)),
            "atlas.webp": ("image/webp", atlas()),
            "mesh": ("application/json", pack(init).encode()),
        }
        if self.pixel:
            self.assets.update(pixel_assets())
        else:
            self.assets["harbor-night.png"] = (
                "image/png",
                (ROOT / "harbor-night.png").read_bytes(),
            )
        self.server = serve(
            self.connected,
            "127.0.0.1",
            0,
            process_request=self.http,
            compression=None,
            max_size=64,
            close_timeout=1,
            open_timeout=5,
        )
        self.host = "127.0.0.1:" + str(self.server.socket.getsockname()[1])
        self.url = "http://" + self.host + self.prefix
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def http(self, ws, r):
        if r.headers.get("Host") == self.host and r.path.startswith(self.prefix):
            key = r.path[len(self.prefix) :]
            if key == "feed" and r.headers.get("Origin") == "http://" + self.host:
                return None
            if key in self.assets:
                mime, body = self.assets[key]
                return Response(
                    200,
                    "OK",
                    Headers(
                        {
                            "Content-Type": mime,
                            "Content-Length": str(len(body)),
                            "Cache-Control": "no-store",
                            "Referrer-Policy": "no-referrer",
                            "Connection": "close",
                            "X-Frame-Options": "DENY",
                        }
                    ),
                    body,
                )
        return ws.respond(404, "not found")

    def connected(self, ws):
        try:
            ws.send(self.last)
            msg = ws.recv(timeout=18)
            if msg != "ready":
                self.failure = "夜航初始化失败，请检查 OBS 浏览器源的硬件加速和声音。"
                return
            try:
                self.pcm2 = ws.recv(timeout=0.5) == "pcm2"
            except TimeoutError:
                self.pcm2 = False
            with self.condition:
                if self.sound:
                    self.sound.pcm_v2 = self.pcm2
                self.restarts += int(self.ready.is_set())
                self.seen = time.monotonic()
                self.ready.set()
            previous = -1
            shown_board = None
            pending = False
            while not self.closing:
                with self.condition:
                    if (
                        not self.controls
                        and self.board is shown_board
                        and (pending or self.serial == previous)
                    ):
                        self.condition.wait(0.008)
                    out = list(self.controls)
                    self.controls.clear()
                    # 撤回不等上一帧的回执，并且一定排在新画面之前
                    if self.board is not shown_board:
                        shown_board = self.board
                        out.append(shown_board)
                    if not pending and self.serial != previous:
                        previous = self.serial
                        out.append(self.last)
                        pending = True
                for event in out:
                    ws.send(event)
                if pending or self.calibration or self.pcm2:
                    try:
                        msg = ws.recv(timeout=0.003)
                    except TimeoutError:
                        continue
                    if (
                        self.sound
                        and isinstance(msg, str)
                        and msg.startswith("STUDIO_VOICE ")
                    ):
                        self.sound.receive(msg.encode())
                    if msg == "ack":
                        self.seen = time.monotonic()
                        pending = False
                        self.shown += 1
                    if msg == "done" and self.calibration:
                        self.complete.set()
        except (ConnectionClosed, TimeoutError):
            pass
        finally:
            with self.condition:
                self.controls.clear()
                if self.sound:
                    self.sound.pcm_v2 = False
                    self.sound.receipt = ("error", self.sound.receipt[1])

    def control(self, data):
        with self.condition:
            if len(self.controls) >= (
                384
                if self.pcm2 and isinstance(data, bytes) and data.startswith(b"XSP2")
                else 20
            ):
                raise RuntimeError("OBS 浏览器音频未恢复")
            self.controls.append(data)
            self.condition.notify_all()

    def publish(self, frame):
        with self.condition:
            self.last = frame
            self.serial += 1
            self.condition.notify_all()

    def show_board(self, p):
        """已获准的头像和榜单。只在变化时发，不随每帧重复图片。"""
        if self.tiers is None:
            return
        state = self.tiers.snapshot()
        entries = p.entries
        look = (
            state["visible"]
            and p.scene == "portrait"
            and p.approved
            and entries.image is not None
            and entries.current not in self.tiers.owners
        )
        key = (state["rev"], entries.version if look else None)
        if key == self.board_key:
            return
        board = {"tiers": state, "look": thumbnail(entries.image) if look else None}
        with self.condition:
            self.board_key = key
            self.board = pack({"board": board})
            self.condition.notify_all()

    def make(self, pose, t, ui):
        xy, extra, meta = self.mesh.packet(pose, t)
        return pack(dict(xy=encoded(xy), accents=encoded(extra), **meta, **ui))

    def frame(self, screen, level, caption, t):
        targets = {"chat": (0.55, 0.49), "gift": (0.5, 0.23)}
        ui = panel(screen, t, targets, sheet=self.tiers is None)
        self.show_board(screen.p)
        if not ui["notice"]:
            ui["caption"] = caption
        rig = screen.idle if screen.p.recovery else screen.rig
        pose, _ = rig.pose(t, level, targets)
        return self.make(pose, t, ui)

    def close(self):
        self.closing = True
        self.server.shutdown()
        self.thread.join(2)


class WebClock(SoundClock):
    """Use Web Audio sample progress for speech. Only keep the latest pose."""

    def __init__(self, obs):
        super().__init__(obs)
        self.actor = obs.harbor
        self.actor.sound = self
        self.pcm_v2 = getattr(self.actor, "pcm2", False)

    def stream_write(self, data):
        self.actor.control(b"XSP2" + data)

    def start(self):
        if not self.actor.ready.is_set() or not self.negotiated:
            raise RuntimeError("OBS 夜航源未确认")
        self.epoch = self.actor.seen = time.monotonic()

    def receive(self, line):
        if line == b"HARBOR_V1":
            self.negotiated = True
            return True
        if line.startswith(b"STUDIO_VOICE "):
            previous = self.receipt[1]
            received = super().receive(line)
            count = self.receipt[1]
            if not previous and count:
                self.utterances.append((self.next, count))
            elif count > previous and self.utterances:
                self.utterances[-1] = (self.utterances[-1][0], count)
            self.voice_ticks += max(
                0, math.ceil(count / BLOCK) - math.ceil(previous / BLOCK)
            )
            return received
        return super().receive(line)

    def position(self, screen):
        time.sleep(max(0, self.epoch + screen.n / FPS - time.monotonic()))
        if self.obs.cancelled and self.obs.cancelled():
            raise InterruptedError("本场已取消")
        now = time.monotonic()
        if self.obs.proc.poll() is not None or now - self.actor.seen > 35:
            raise RuntimeError("OBS 夜航画面未恢复")
        tick = max(screen.n, int((now - self.epoch) * FPS))
        self.skipped += tick - screen.n
        screen.n = self.obs.received = self.next = tick
        self.displayed = self.actor.shown
        self.replaced = max(0, tick - self.displayed - self.skipped)
        return tick

    def voice(self, tick, signal):
        if signal is None:
            self.actor.control(b"")
            return
        if len(signal) > 24000 * 120:
            raise ValueError("单条语音超长")
        pcm = (np.clip(signal, -0.997, 0.997) * 32767).astype("<i2")
        self.actor.control(pcm.tobytes())
        self.voice_ticks += math.ceil(len(pcm) / BLOCK)
        self.utterances.append((tick, len(pcm)))

    def _write(self, header, data=None):
        if header == b"\x07":
            self.actor.control("clear")
        else:
            super()._write(header, data)

    def picture(self, frame, screen, header):
        if header:
            self._write(bytes([header]))
        self.actor.publish(frame)
