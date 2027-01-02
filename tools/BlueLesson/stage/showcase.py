"""Offline integration fixture. No attribution of simulated moves to the model."""

from pathlib import Path

from her.live_program.games import CatTrip, GameWindow

from program import Slot
from record import read, speech

SLOTS = [
    Slot("talk", 18),
    Slot("draw", 17),
    Slot("trip", 10),
    Slot("reverse", 7, "umbrella"),
    Slot("portrait", 7),
    Slot("talk", 34),
    Slot("outro", 7),
]
CAT = [
    ["oval", "ink", 27, 24, 73, 87],
    ["path", "ink", 29, 43, 29, 9, 43, 26],
    ["path", "ink", 57, 26, 71, 9, 71, 43],
    ["oval", "gold", 36, 42, 42, 56],
    ["oval", "gold", 58, 42, 64, 56],
    ["path", "red", 47, 58, 50, 63, 53, 58],
    ["curve", "ink", 50, 63, 49, 71, 41, 70, 44, 65],
    ["curve", "ink", 50, 63, 51, 71, 59, 70, 56, 65],
    ["path", "ink", 37, 62, 17, 54, 37, 66, 18, 72],
    ["path", "ink", 63, 62, 83, 54, 63, 66, 82, 72],
]
UMBRELLA = [
    ["curve", "mint", 21, 48, 25, 4, 75, 4, 79, 48],
    ["path", "blue", 21, 48, 30, 41, 40, 48, 50, 41, 60, 48, 70, 41, 79, 48],
    ["line", "ink", 50, 10, 50, 79],
    ["curve", "ink", 50, 79, 50, 96, 38, 96, 38, 79],
    ["line", "blue", 26, 10, 22, 20],
    ["line", "blue", 78, 6, 74, 16],
    ["line", "blue", 12, 44, 8, 54],
]


class Script:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.rows = read(self.folder / "events.json")["events"]
        self.once = set()

    def step(self, p):
        age = p.now - p.start

        def due(t):
            key = (p.index, t)
            if key in self.once or age < t:
                return False
            self.once.add(key)
            return True

        def post(text, name="汽水", uid="1"):
            p.ingest(dict(source="simulation", sender=name, uid=uid, text=text))

        def replay(index, flow):
            raw = (self.folder / f"voice-{index + 1}.pcm").read_bytes()
            if raw and len(raw) % 2 == 0 and not any(raw):
                # Only the offline fixture uses silent timing placeholders.
                import numpy as np
                from record import BLOCK

                frames = (len(raw) // 2 + BLOCK - 1) // BLOCK
                data = (np.zeros(frames * BLOCK, np.float32), np.zeros(frames, np.float32))
            else:
                data = speech(raw)
            # Only the line and performance are archived. Directions are simulated.
            return (
                dict(self.rows[index]["decision"], flow=flow),
                data,
                {"outcome": "archived"},
            )

        if p.scene == "talk" and p.index == 0:
            if due(0.25):
                post(self.rows[0]["event"]["text"])
            if due(0.85):
                return replay(0, "next")
            if getattr(p, "focused", False):
                if due(2.9):
                    post("小双，今晚画什么呀？", "阿栗", "3")
                return
            if due(1.7):
                post("画室", "月牙", "4")
            if due(2.9):
                post("探险", "阿栗", "3")
            if due(4.2):
                post("２", "月牙", "4")
            if due(5.1):
                post("猜画", "阿橙", "6")
        elif p.scene == "talk":
            if due(0.25):
                p.ingest(
                    dict(
                        source="simulation",
                        sender="月牙",
                        uid="4",
                        kind="gift",
                        text=self.rows[1]["event"]["text"],
                    )
                )
            if due(1):
                return replay(1, "rest")
            if due(15):
                post(self.rows[2]["event"]["text"], "阿栗", "3")
            if due(16):
                return replay(2, "finish")
        elif p.scene == "draw":
            if due(0):
                p.apply({"strokes": CAT})
            if due(1):
                post("我猜是饭团", "小耳朵", "2")
            if due(3.1):
                post("我猜是狐狸", "阿栗", "3")
            if due(3.6):
                post("我猜是桃子", "月牙", "4")
            if due(5.65):
                post("我猜是黑猫！给它系个红蝴蝶结，再配个游戏手柄吧！")
            if getattr(p, "focused", False):
                if due(7.8):
                    post("原来画的是猫耳朵！", "月牙", "4")
                return
            if due(6.8):
                post("+1")
                post("A")
            if due(7.8):
                post("回放 8", "阿栗", "3")
                post("B", "小耳朵", "2")
            if due(8.7):
                post("Ｂ")
                post("回放 8")
            if due(10.6):
                post("-1", "月牙", "4")
                post("＋1", "阿栗", "3")
        elif p.scene == "trip":
            if due(0):
                p.trip = CatTrip(p.start, 2.8, "码头")
                p.window = GameWindow(p.trip)
                p.poll = p.trip.poll
            if due(0.5):
                post("3")
            if due(1.1):
                post("3", "小耳朵", "2")
            if due(3.6):
                p.apply({"choice": "灯塔"})
            if due(5.35):
                p.apply({"choice": "回头"})
            if due(6.45):
                p.apply({"choice": "码头"})
        elif p.scene == "reverse":
            if due(0.15):
                post("我来画")
            r = p.reverse
            if due(0.65):
                r.submit(r.ticket, p.now, UMBRELLA[:2], 0)
                p.control("approve 1")
            if due(2.2):
                p.apply({"guess": "帽子"})
            if due(3.4):
                r.submit(r.ticket, p.now, UMBRELLA[2:], 1)
                p.control("approve 2")
            if due(4.4):
                p.apply({"guess": "雨伞"})
        elif p.scene == "portrait":
            if due(0.15):
                post("评我 温柔")
            if due(1):
                p.control("approve")
            if due(2) and p.tiers is not None:
                p.apply({"tier": "顶级"})
            if due(5.35):
                post("撤回")
        elif p.scene == "outro":
            if due(0.1):
                post("探险")
            if due(1.2):
                post("画室", "小耳朵", "2")
            if due(2.5):
                post("探险", "阿栗", "3")
