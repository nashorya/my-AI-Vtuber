"""Blue V3 show. Public mode requires a separately armed station and matching room."""

import argparse
import math
import os
import queue
import sys
import subprocess
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
from pathlib import Path

from PIL import Image, ImageDraw

import intermission
from after_show import diagnostics, follow_up
from interactive import FrameSink
from metering import Budget
from motion import Blue, Rig
from obs_check import verify as check_obs
from obs_pipe import ObsInput, ObsPacer
from directing import profile
from panels import CREAM, HONEY, INK, MINT, Panels, chip, txt
from participants import Drawer, avatar, check_events, relay
from presenter import Presenter, report
from stream_playout import StreamLine
from program import NAMES, Program, schedule
from record import BLOCK, FPS, encoder, load_room, mux, put, read, subtitle
from rundown import (
    configure_station,
    fits,
    plan,
    preflight,
    public_cards,
    recap,
    stage_lease,
    window_bounds,
)
from showboard import Surface, example_face, plot
from showcase import SLOTS, Script
from stage_link import StageLink, archive_show


class Screen:
    def __init__(self, p, actor, library, room, ready, rules, replay, monitor):
        self.p = p
        self.clock = None
        self.actor = actor
        self.monitor = monitor
        self.idle = Rig("talk", ready, library)
        self.wait_id = self.wait_start = None
        self.wait_note = None
        self.rigs = {k: Rig(k, ready, library) for k in ("desktop", "talk")}
        self.layers = {k: Panels(k, room, air=p.director.air) for k in self.rigs}
        self.rules = rules
        self.replay = replay
        self.slot = -1
        self.reviewed = None
        self.sounds = []
        self.guest = None
        self.guest_track = []
        self.last = 0
        self.active = None
        self.stream = None
        self.n = 0
        self.epoch = -1
        self.track = []

    def stop_wait(self):
        if self.wait_start is None:
            return
        at, sig = self.sounds[-1]
        length = self.n - at
        if self.wait_note and length < len(self.wait_note[1]):
            self.sounds[-1] = (at, sig[: max(0, length) * BLOCK])
            if self.monitor:
                self.actor.pg.mixer.stop()
            if getattr(self, "clock", None):
                self.clock.voice(self.n, None)
            self.p.note("transition_interrupted")
        else:
            self.p.note("transition_played")
        self.wait_start = None

    def stop_voice(self):
        if self.active:
            if getattr(self, "stream", None):
                self.stream.close()
                self.stream = None
                self.active.update(outcome="interrupted", end_frame=self.n)
                self.p.note("play_interrupted")
                self.active = None
                return
            if self.clock:
                self.clock.voice(self.n, None)
            self.active.update(outcome="interrupted", end_frame=self.n)
            self.p.note("play_interrupted")
            start, signal = self.sounds[-1]
            self.sounds[-1] = (start, signal[: max(0, self.n - start) * BLOCK])
            if self.monitor:
                self.actor.pg.mixer.stop()
            self.active = None

    def sync(self):
        p = self.p
        if self.slot != p.index:
            self.slot = p.index
            self.rig = self.rigs[p.mode]
            self.view = self.layers[p.mode]
            self.surface = Surface(p)
            if p.mode == "desktop":
                self.view.board = self.surface
            self.view.logs.clear()
            self.view.gifts.clear()
            self.view.focus_id = None
            self.rig.cue(
                self.n / FPS, 2, self.rules["sketch" if p.mode == "desktop" else "read"]
            )
        if p.current and getattr(self, "stream", None):
            result = self.stream.observe(self.active, p.now)
            if "first_sound" in self.active and self.active["outcome"] == "buffering":
                self.active["outcome"] = "started"
                p.note("play_start")
            if result == "played":
                self.stream.close(played=True)
                self.stream = None
                p.current = self.n
            elif result == "error":
                p.current = None
                p.cancel_direction()
                p.note("voice_incomplete")
                p.next_host = p.now + 1
        if not p.current:
            self.stop_voice()
        elif self.n >= p.current:
            self.active.update(outcome="played", end=p.now, end_frame=self.n)
            if p.scene not in ("portrait", "reverse"):
                self.active["public_line"] = self.spoken
            self.active = None
            p.current = None
            p.note("played")
            if p.scene not in ("portrait", "reverse"):
                p.history.append(self.spoken)
            p.next_host = p.now + (1 if p.quiz or p.trip else 8)
            if (
                p.scene == "portrait"
                and p.approved
                and self.reviewed == p.entries.version
            ):
                p.control("dismiss")
            if (
                p.scene == "outro"
                and (not p.poll or p.outro_tally)
                and not p.messages
                and not p.reply_until
            ):
                p.until = min(p.until, p.now + 1.5)
            p.finish_line()
            if self.slot != p.index:
                return self.sync()
        if self.epoch != p.epoch:
            self.epoch = p.epoch
            if not p.panel:
                self.view.logs.clear()
                self.view.gifts.clear()
        for num, name, text, kind in p.panel:
            if num <= self.last:
                continue
            self.last = num
            self.view.message(
                self.n / FPS, dict(id=num, sender=name, text=text, type=kind)
            )
            self.view.focus_id = num
            self.rig.glance(
                self.n / FPS,
                2.6,
                self.rules[
                    "sketch"
                    if p.mode == "desktop"
                    else "gift"
                    if kind == "gift"
                    else "read"
                ],
            )

    def frame(self, delivery):
        p = self.p
        t = self.n / FPS
        sig = None
        if delivery:
            obj, audio, self.active = delivery
            self.active["first_frame"] = self.n
            p.begin_line(obj.get("flow", "stay"))
            self.spoken = obj["text"]
            self.reviewed = p.entries.version if p.approved else None
            if isinstance(audio, StreamLine):
                self.stream = audio
                audio.bind(self.clock)
                p.current = (
                    10**9
                )  # Completion comes only from a matching player receipt.
                duration = max(1.0, len(self.spoken) / 5)
            else:
                sig, self.lips = audio
                self.sounds.append((self.n, sig))
                p.current = self.n + len(self.lips)
                duration = len(self.lips) / FPS
            self.rig.cue(t, duration, obj["keys"], obj["take"], obj["weight"])
            self.track.append(
                dict(
                    frame=self.n,
                    mode=p.mode,
                    take=obj["take"],
                    keys=obj["keys"],
                    weight=obj["weight"],
                )
            )
            if self.stream is None:
                if self.clock:
                    self.clock.voice(self.n, sig)
                p.note("play_start")
        caption = ""
        level = None
        if p.current and self.stream is not None:
            level, frac = self.stream.pose(self.spoken)
            caption = subtitle(self.spoken, frac) if frac is not None else ""
        elif p.current:
            offset = self.n - self.sounds[-1][0]
            level = self.lips[offset]
            caption = subtitle(self.spoken, (offset + 0.5) / len(self.lips))
        if self.wait_start is not None and (
            not p.recovery or self.n - self.wait_start >= len(self.wait_note[1])
        ):
            self.stop_wait()
        if p.recovery:
            if self.wait_id != p.recovery:
                self.wait_id = p.recovery
                if self.wait_note:
                    self.wait_start = self.n
                    sig = self.wait_note[0]
                    self.sounds.append((self.n, sig))
                    if self.clock:
                        self.clock.voice(self.n, sig)
                    p.note("transition_voice", frames=len(self.wait_note[1]))
            if self.wait_start is not None:
                level = self.wait_note[1][self.n - self.wait_start]
            if getattr(self.actor, "harbor", False):
                self.n += 1
                return self.actor.frame(self, level, "", t)
            idle, _ = self.idle.pose(t, level, {})
            art = self.actor.paint(self.layers["talk"].art, idle, t)
            if art is None:
                self.n += 1
                return None
            frame = intermission.slate(art, t, self.wait_start is not None, self.replay)
        elif getattr(self.actor, "harbor", False):
            self.n += 1
            return self.actor.frame(self, level, caption, t)
        elif p.pause or p.rest_until is not None:
            frame = Image.new("RGB", (1600, 900), INK)
            d = ImageDraw.Draw(frame)
            txt(d, (800, 387), "稍事休息", 68, CREAM)
            label = "AI 小双" if p.director.air else "AI 小双   /   本地彩排"
            if not p.pause:
                label += f"    ·    {max(1, math.ceil(p.rest_until - p.now))} 秒后回来"
            txt(d, (800, 502), label, 30, HONEY)
        else:
            screen, targets = self.view.present(t)
            pose, aim = self.rig.pose(t, level, targets)
            art = self.actor.paint(self.view.art, pose, t)
            if art is None:
                self.n += 1
                return None
            if not p.current and not p.mute and p.broken and p.now < p.retry_at:
                caption = "稍等一下，我这边卡了一下"
            frame = self.view.finish(screen, art, caption)
            d = ImageDraw.Draw(frame)
            if p.mode == "desktop":
                d.rectangle((0, 810, 1279, 899), INK)
                txt(d, (43, 854), "AI 小双   /   " + NAMES[p.scene], 28, CREAM, "lm")
                right = {
                    "trip": "投票找线索，小双自己选路",
                    "draw": "答对立即停笔"
                    if p.focused
                    else "答对立即停笔   ·   ＋1 / −1 调整下一题",
                    "reverse": "小双只能看画，不看答案",
                    "portrait": "本人发「评我」报名   ·   随时撤回",
                }[p.scene]
                txt(d, (1214, 854), right, 26, HONEY, "rm")
            else:
                chip(d, 32, 604, "AI 小双  /  " + NAMES[p.scene] + "    ", INK, 19)
            label = (
                "AI 直播"
                if p.director.air
                else "离线演示"
                if self.replay
                else "本地彩排"
            )
            if p.mode == "talk":
                chip(d, 1299, 610, label, INK, 18)
            elif self.replay:
                chip(d, 280, 78, label, INK, 17)
            if p.budget_ending:
                chip(d, 32, 666, "今天先到这里，下次见", MINT, 21)
            elif p.scene in ("talk", "outro") and p.poll and p.poll_visible():
                poll = p.poll
                opening = p.scene == "talk"
                tally = p.opening_tally if opening else p.outro_tally
                label = "接下来玩什么" if opening else "下期投票"
                if tally:
                    result = poll.result() or ("按原计划" if opening else "暂无胜出")
                    title = f"{label}    {result}"
                else:
                    title = f"{label}    {math.ceil(poll.deadline - p.now)} 秒"
                chip(d, 32, 666, title, MINT, 21)
                for i, name in enumerate(poll.choices):
                    color = MINT if tally and poll.result() == name else INK
                    chip(
                        d,
                        32,
                        720 + i * 48,
                        f"{i + 1}    {name}      {poll.counts()[name]} 票",
                        color,
                        20,
                    )
            if p.book.points:
                who, count = p.book.top()[0]
                if p.mode == "desktop":
                    chip(d, 64, 681, f"首位  {who[:6]}   {count} 分", MINT, 18)
                else:
                    chip(d, 1299, 668, f"首位  {who[:6]}   {count} 分", MINT, 18)
        if self.monitor:
            self.actor.show(frame, sig)
        self.n += 1
        return frame


def preview_prompt(path, version):
    if os.getenv("XS_DESK") == "1":
        print("XS_PREVIEW", path.parent.name, version, flush=True)
    else:
        print("私下检查", path, f"再输入 /approve {version} 或 /dismiss", flush=True)


def operator(inbox, controls, supervised=False, cancelled=None, started=None):
    for line in sys.stdin:
        line = line.strip()
        if line.startswith("/"):
            preparing = started is not None and not started.is_set()
            if cancelled is not None and (
                line == "/stop" or (line == "/owner-back" and preparing)
            ):
                cancelled.set()
            controls.put({"control": line[1:]})
        elif " " in line:
            name, text = line.split(" ", 1)
            inbox.put(dict(source="operator", sender=name, text=text))
    if supervised:
        if cancelled is not None:
            cancelled.set()
        controls.put({"control": "stop"})


def colab_enabled(args):
    return (
        os.getenv("BLUE_STAGE_COLAB") == "1"
        and not getattr(args, "fixture", False)
        and not args.demo
    )


def run(args):
    from on_air import AirSession, require_air

    air = require_air(args, os.environ)
    from pk_stage import configure, Desk, LocalTransport

    pk = configure(args, air, os.environ)
    desk = None
    budget = Budget.from_args(args)
    out = args.out
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    demo = bool(args.demo)
    window = window_bounds(getattr(args, "window", None))
    planning = []
    colab = None

    def admit():
        if fits(window, args.seconds, args.calls):
            return True
        put(
            out / "decision.json",
            dict(
                go=False,
                reason="outside_window",
                public_broadcast=False,
                calls=planning,
            ),
        )
        print("本机时段不足，跳过本次彩排。")
        return False

    stop = threading.Event()
    inputs = queue.Queue(8192)
    controls = queue.SimpleQueue()
    with ExitStack() as resources:
        if not demo:
            if not admit():
                return
            try:
                resources.enter_context(stage_lease(Path.cwd()))
            except RuntimeError:
                put(
                    out / "decision.json",
                    dict(go=False, reason="stage_busy", public_broadcast=False),
                )
                return
        tiers = None
        if getattr(args, "tier_screen", None) is not None:
            from tier_screen import TierServer

            tiers = resources.enter_context(
                TierServer(args.tier_screen, stage=True)
            ).board
        master = bool(air and pk is None and not args.monitor)
        if master and os.getenv("XS_HARBOR") == "1":
            from web_scene.live import WebActor, pixel_skin

            if tiers is None and pixel_skin():
                # 榜单画在同一个页面里，不另开端口
                from tier_screen import TierBoard

                tiers = TierBoard(stage=True)
            actor = WebActor(args.ready, air=True, tiers=tiers)
        elif master:
            from blue_worker import BlueWorker

            actor = BlueWorker(args.ready, air=True)
        else:
            actor = Blue(args.ready, monitor=args.monitor)
        resources.callback(actor.close)
        if not master:
            actor.pg.display.set_caption("小双 · 本地彩排")
        fetcher = resources.enter_context(ThreadPoolExecutor(max_workers=1))

        def fetch(uid, face):
            if uid.startswith("simulation/"):
                result = Future()
                result.set_result(example_face())
                return result
            return fetcher.submit(
                avatar,
                uid.split("/", 1)[1],
                face,
                os.environ.get("HER_OPENBLIVE_TOKEN", ""),
            )

        library = read(args.library)
        room = load_room(Path("room.png"))
        rules = read(args.attention)["decision"]
        preflight(args, library, rules)
        if getattr(args, "events", None):
            check_events(args.events)
            put(
                out / "events-check.json",
                dict(room_matched=True, monitoring=True, platform_action=False),
            )
        title = "小双的海边画室"
        supervised = getattr(args, "supervised", False)
        cancelled = threading.Event()
        started = threading.Event()
        if supervised or not demo:
            threading.Thread(
                target=operator,
                args=(inputs, controls, supervised, cancelled, started),
                daemon=True,
            ).start()

        def can_start():
            if colab is not None and not colab.available():
                put(
                    out / "decision.json",
                    dict(
                        go=False,
                        reason="colab_unavailable",
                        calls=planning,
                        public_broadcast=False,
                    ),
                )
                return False
            if cancelled.is_set():
                put(
                    out / "decision.json",
                    dict(
                        go=False,
                        reason="cancelled",
                        calls=planning,
                        public_broadcast=False,
                    ),
                )
                return False
            return demo or admit()

        layouts = {}
        delay = 0
        if args.obs and os.getenv("HER_STAGE_LAYOUTS"):
            layouts = profile(os.environ["HER_STAGE_LAYOUTS"])
        if args.obs:
            try:
                signal = check_obs(
                    args.obs,
                    out / "obs-check.json",
                    cancelled.is_set,
                    getattr(args, "tier_screen", None),
                )
                if layouts:
                    # OBS's record clock includes the command/encoder warm-up.
                    # Local calibration with the visible test source measured 7 frames.
                    trim = int(os.getenv("HER_LAYOUT_TRIM_FRAMES", "7"))
                    delay = max(0, min(48, signal["video_lead_frames"] - trim))
            except InterruptedError:
                if not cancelled.is_set():
                    raise
        if not can_start():
            return
        if demo:
            if getattr(args, "endurance", False):
                from endurance import Endurance, lineup

                script = Endurance(args.demo)
                p = Program(lineup(), fetch, tiers=tiers)
            else:
                script = Script(args.demo)
                p = Program(SLOTS, fetch, tiers=tiers)
        else:
            notes = follow_up(
                getattr(args, "follow_up", None), bool(getattr(args, "fixture", False))
            )
            visits = None
            if getattr(args, "visits", None):
                from her.live_program.public_visits import Visits

                visits = Visits(args.visits, os.environ["HER_ROOM"])
            link = StageLink()
            resources.callback(link.close)
            use_l4 = colab_enabled(args)
            note = (
                intermission.load(
                    args.transition_note, "drama-3" if use_l4 else link.info.get("voice")
                )
                if getattr(args, "transition_note", None)
                else None
            )
            cards = public_cards(args.cards)
            outline = None
            if not can_start():
                return
            if args.autoplan:
                try:
                    outline = plan(
                        link,
                        args.seconds,
                        cards,
                        args.calls,
                        settings=budget.settings(),
                        notes=notes,
                        record=planning,
                        focused=True,
                        air=air,
                    )
                except Exception as exc:
                    put(
                        out / "decision.json",
                        dict(
                            go=False,
                            reason=type(exc).__name__,
                            calls=planning,
                            quota=getattr(exc, "quota", []),
                            public_broadcast=False,
                        ),
                    )
                    raise
                if outline is None:
                    put(
                        out / "decision.json",
                        dict(
                            go=False,
                            reason="declined",
                            calls=planning,
                            public_broadcast=False,
                        ),
                    )
                    print("小双决定暂不彩排。")
                    return
                title, slots, metric = outline
                if not can_start():
                    return
            else:
                slots = schedule(args.seconds, focused=True)
            if isinstance(pk, LocalTransport):
                from program import Slot

                goodbye = min(30, args.seconds // 4)
                slots = [Slot("talk", args.seconds - goodbye), Slot("outro", goodbye)]
                title = "主播连线彩排"
            if use_l4:
                import json
                from colab_voice import ColabLink, ColabVoice

                # Start only after the show was accepted and before AirSession.
                # LIFO teardown closes the room and OBS before awaiting release.
                try:
                    command = json.loads(os.environ.get("BLUE_COLAB_COMMAND", "[]"))
                    colab = ColabVoice(
                        command, args.seconds, out / "colab.jsonl", cancelled.is_set
                    )
                    resources.callback(colab.close)
                    colab.start()
                except (ValueError, RuntimeError, OSError) as exc:
                    put(
                        out / "decision.json",
                        dict(
                            go=False,
                            reason="colab_unavailable",
                            public_broadcast=False,
                            calls=planning,
                            detail=type(exc).__name__,
                        ),
                    )
                    print("本场 L4 未就绪，推迟开播。请检查 colab.jsonl。", flush=True)
                    return
                if not can_start():
                    return
                link = ColabLink(link, colab)
            p = Program(
                slots,
                fetch,
                args.calls,
                lottery=getattr(args, "lottery", False),
                tiers=tiers,
                hosted=not isinstance(pk, LocalTransport),
                focused=True,
            )
            p.visits = visits
            p.follow_up = notes
            p.cards = cards
            p.title = title
            host = Presenter(p, library, link, budget)
            if isinstance(pk, LocalTransport):
                p.flexible = True
                host.menu += "\n这是双端本地连线测试，搭档使用循环录好的模拟音画，不会联系真人。准备好时可以自主找人或处理邀请，连上后请优先听对方说话并自然接话，是否开启比拼和挂断由你决定。连线结束后本次彩排进入告别，不再等待来电。每次说一句，不超过60字。"

            if outline:
                p.flexible = True
                p.director.category = metric["category"]
                p.calls = 1
                host.metrics.append(metric)
            host.voice_codec = getattr(args, "voice_transport", "pcm")
            host.hold_preview = args.preview
            resources.callback(host.close)
            drawer = Drawer()
            resources.callback(drawer.close)
            if args.events:
                if not os.environ.get("HER_OPENBLIVE_TOKEN") or not os.environ.get(
                    "HER_ROOM"
                ):
                    raise ValueError("OpenBLive settings")
                threading.Thread(
                    target=relay, args=(args.events, inputs, stop), daemon=True
                ).start()
            resources.callback(stop.set)
        p.director.layouts = layouts
        p.director.air = air
        screen = Screen(
            p,
            actor,
            library,
            room,
            args.ready,
            rules,
            demo or getattr(args, "fixture", False),
            args.monitor,
        )
        if not demo:
            screen.wait_note = note
        last_ticket = ""
        preview = None
        preview_path = out / "operator-preview.png"
        resources.callback(preview_path.unlink, missing_ok=True)
        with (
            nullcontext() if args.obs else encoder(out / "scene.mp4", True) as pipe,
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            sink = FrameSink(pipe, pool)
            if not can_start():
                return
            broadcast = None
            endpoint = None
            if air:
                broadcast = AirSession.local(cancelled.is_set)
                resources.callback(broadcast.close)
                endpoint = broadcast.begin(p)
            obs = (
                resources.enter_context(
                    ObsInput(
                        args.obs,
                        endpoint=endpoint,
                        audio_master=master,
                        harbor=actor if getattr(actor, "harbor", False) else None,
                        tier_port=getattr(args, "tier_screen", None),
                        cancelled=cancelled.is_set,
                        delay=delay,
                    )
                )
                if args.obs
                else None
            )
            del endpoint
            started.set()
            if cancelled.is_set():
                return
            if broadcast:
                broadcast.verify()
                p.note("platform_and_encoder_started")
            if pk is not None:
                desk = host.desk = Desk(pk)
                resources.callback(desk.close)
            pacer = ObsPacer()
            if master:
                screen.clock = obs.clock
                if not demo:
                    host.streaming = obs.clock.pcm_v2
            start = time.monotonic()
            paused = 0
            last_slot = p.index
            scene_started = start
            hard_end = 3600 if demo else args.seconds + 60
            while screen.n < hard_end * FPS:
                if colab and not colab.available():
                    p.note("colab_lost")
                    p.control("stop")
                    break
                if master:
                    if cancelled.is_set():
                        p.control("stop")
                        break
                    if obs.clock.position(screen) >= hard_end * FPS:
                        break
                p.output_frame = screen.n
                if not args.fast and not master:
                    time.sleep(max(0, start + screen.n / FPS - time.monotonic()))
                if window and time.time() >= window[1]:
                    p.note("window_closed")
                    p.control("stop")
                    break
                for event in () if master else actor.pg.event.get():
                    if event.type == actor.pg.QUIT or (
                        event.type == actor.pg.KEYDOWN
                        and event.key == actor.pg.K_ESCAPE
                    ):
                        p.control("stop")
                if p.pause:
                    paused += 1
                now = max(p.now, (screen.n - paused) / FPS)
                if p.stopped:
                    break
                if demo:
                    while not controls.empty() and not p.stopped:
                        control = controls.get()["control"]
                        if control in ("pause", "takeover", "resume", "stop"):
                            p.control(control)
                    p.advance(now)
                    if p.stopped:
                        break
                    screen.sync()
                    delivery = None if p.pause else script.step(p)
                    screen.sync()
                else:
                    with drawer.lock:
                        p.advance(now)
                        while not controls.empty() and not p.stopped:
                            try:
                                instruction = controls.get()["control"]
                                if instruction.startswith("approve"):
                                    if p.scene == "portrait" and p.entries.image:
                                        expected = (
                                            f"approve {p.index}-{p.entries.version}"
                                        )
                                        if (
                                            preview
                                            != ("portrait", p.index, p.entries.version)
                                            or instruction != expected
                                        ):
                                            raise ValueError("stale approval")
                                        instruction = "approve"
                                    elif p.reverse:
                                        expected = f"approve {p.index}-{p.draft_id}-{p.reverse.draft.rev}"
                                        if (
                                            preview
                                            != (
                                                "drawing",
                                                p.index,
                                                p.draft_id,
                                                p.reverse.draft.rev,
                                            )
                                            or instruction != expected
                                        ):
                                            raise ValueError("stale approval")
                                        instruction = f"approve {p.reverse.draft.rev}"
                                    else:
                                        raise ValueError("no preview")
                                p.control(instruction)
                            except (ValueError, IndexError):
                                print("操作无效或预览已过期", flush=True)
                        if p.stopped:
                            break
                        if last_slot != p.index:
                            last_slot = p.index
                            scene_started = time.monotonic()
                        for _ in range(512):
                            try:
                                row = inputs.get_nowait()
                            except queue.Empty:
                                break
                            if "disconnect" in row:
                                p.note("feed_lost")
                            elif row.get(
                                "received", scene_started
                            ) >= scene_started or row.get("text") in (
                                "忘记我",
                                "撤回",
                                "取消报名",
                                "取消画画",
                                "不评了",
                            ):
                                p.ingest(row)
                            else:
                                p.stats["stale"] += 1
                        drawer.now, drawer.current = now, p.reverse
                        if p.stopped:
                            break
                        if (
                            p.reverse
                            and p.reverse.ticket
                            and p.reverse.ticket != last_ticket
                        ):
                            last_ticket = p.reverse.ticket
                            print(
                                "仅交给本局画手",
                                drawer.origin + "/#" + last_ticket,
                                flush=True,
                            )
                        token = None
                        if p.reverse and p.reverse.status == "等待预览":
                            token = (
                                "drawing",
                                p.index,
                                p.draft_id,
                                p.reverse.draft.rev,
                            )
                            if token != preview:
                                plot(p.reverse.draft.lines, 40)[0].save(preview_path)
                                preview_prompt(
                                    preview_path, f"{p.index}-{p.draft_id}-{token[-1]}"
                                )
                        if p.entries.image and not p.approved:
                            token = ("portrait", p.index, p.entries.version)
                            if token != preview:
                                p.entries.image.save(preview_path)
                                preview_prompt(preview_path, f"{p.index}-{token[-1]}")
                        if preview and not token:
                            preview_path.unlink(missing_ok=True)
                            if os.getenv("XS_DESK") == "1":
                                print("XS_PREVIEW_CLEAR", flush=True)
                        preview = token
                        screen.sync()
                        if (
                            isinstance(pk, LocalTransport)
                            and desk.state
                            and desk.state.phase == "closed"
                            and p.scene == "talk"
                            and not p.current
                        ):
                            # A private trial has just one counterpart. No scripted responses.
                            p.control("end")
                            screen.sync()
                        if (
                            not p.budget_reason
                            and p.calls >= p.limit - 1
                            and not host.phase
                            and not p.current
                            and p.scene != "outro"
                        ):
                            p.note("budget_outro")
                            p.control("end")
                            screen.sync()
                        if last_slot != p.index:
                            last_slot = p.index
                            scene_started = time.monotonic()
                            drawer.current = p.reverse
                        host.reconnect(screen.n / FPS)
                        if desk:
                            if p.pause or p.hold or p.freeze or p.mute or p.recovery:
                                desk.hold.set()
                            else:
                                desk.hold.clear()
                            if (
                                p.scene == "outro"
                                or p.owner_back
                                or (
                                    p.scene != "talk"
                                    and desk.state
                                    and desk.state.phase
                                    in (
                                        "linked",
                                        "outgoing",
                                        "joining",
                                        "battle",
                                        "ending",
                                    )
                                )
                            ):
                                desk.stop.set()
                        delivery = host.check(screen.surface)
                        if p.budget_reason:
                            p.settle_budget()
                        if p.pause or p.budget_reason:
                            screen.sync()
                        if (
                            not p.budget_reason
                            and p.calls >= p.limit
                            and not host.phase
                            and not p.current
                            and delivery is None
                        ):
                            p.note("budget_stop")
                            if (
                                p.scene == "outro"
                                and host.metrics
                                and host.metrics[-1].get("outcome") == "played"
                            ):
                                p.switch()
                                break
                            p.budget_reason = "call_limit"
                            p.settle_budget()
                            screen.sync()
                if broadcast:
                    broadcast.tick(p)
                if master:
                    frame = obs.clock.render(screen, delivery)
                elif obs:
                    lag = obs.render_lag(start, screen.n)
                    frame = pacer.render(screen, delivery, lag)
                else:
                    frame = screen.frame(delivery)
                if desk and not desk.stop.is_set():
                    monitor = desk.draw(frame, screen.sounds, screen.n - 1)
                    screen.guest = None
                    if monitor:
                        image, screen.guest = monitor
                        if not obs:
                            screen.guest_track.append(
                                (screen.n - 1, screen.guest * 0.45)
                            )
                        if image:
                            frame = frame.copy()
                            frame.paste(image, (40, 126))
                else:
                    screen.guest = None
                if obs:
                    obs.send(frame, screen)
                else:
                    sink.write(frame.tobytes())
            if obs and p.stats["emergency_stop"]:
                obs.cut()
            screen.stop_voice()
            screen.stop_wait()
            sink.flush()
        if obs:
            resources.close()
        if not screen.n:
            raise RuntimeError("stopped before first frame")
        if not demo:
            host.cancel_pending()
        summary = report(p, [] if demo else host.metrics)
        if desk:
            desk.close()
            summary["pk"] = desk.report()
            if isinstance(pk, LocalTransport) and pk.return_clip:
                (out / "peer-received.mp4").write_bytes(pk.return_clip)
        # Room teardown and the playback clock must never wait on a memory write.
        if (
            not demo
            and getattr(link, "show_id", None)
            and (not air or p.stats["platform_and_encoder_started"])
        ):
            try:
                summary["stage_memory"] = archive_show(
                    link.show_id, host.metrics, air=air, timeline=p.log
                )
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                summary["stage_memory"] = {"saved": False, "error": "archive_failed"}
                print("本场记忆写入未确认。请保留本场报告。", flush=True)
        if colab:
            summary["voice_provider"] = "colab-l4"
        summary["public_broadcast"] = air
        if air:
            summary["mode"] = "bilibili"
            summary["audience_playback_verified"] = False
        summary["local_show"] = {
            "title": p.title or title,
            "category": p.director.category,
            "recorded_layouts": p.director.history,
            "public_live": air,
        }
        if not demo:
            summary["stage_connections"] = getattr(link, "connections", None)
        summary.update(
            fixture=demo or getattr(args, "fixture", False),
            frames=screen.n,
            elapsed_wall=round(time.monotonic() - start, 2),
            renderer=screen.rig.revision,
        )
        if obs:
            if master:
                summary["audio_clock"] = obs.clock.summary()
                summary["renderer_restarts"] = actor.restarts
            summary["obs_test_passed"] = True
            summary["obs_layout_delay_frames"] = delay
            summary["obs_mute_ack_ms"] = obs.mute_ack_ms
            summary["obs_file_bytes"] = obs.recording.stat().st_size
            summary["obs_repeated_frames"] = pacer.repeated
            summary["obs_max_consecutive_repeats"] = pacer.longest_run
            summary["obs_backlog"] = pacer.jams
            summary["obs_gap_frames"] = obs.gap_frames
            summary["obs_longest_gap"] = obs.peak_gap
            summary["obs_peak_write_ms"] = obs.peak_write_ms
            summary["obs_peak_render_ms"] = pacer.peak_render_ms
            summary["obs_peak_render_lag_ms"] = round(1000 * pacer.max_lag)
        if getattr(args, "endurance", False):
            from endurance import review

            summary["endurance"] = review(summary)
        summary["budget"] = budget.settings()
        summary["title"] = p.title or title
        summary["initial_title"] = title
        if planning and planning[0].get("category"):
            summary["proposed_category"] = planning[0]["category"]
        summary["prior_notes"] = len(p.follow_up)
        put(out / "diagnostics.json", diagnostics(summary))
        put(out / "report.json", summary)
        put(out / "recap.json", recap(p, summary))
        put(out / "performances.json", screen.track)
        if demo and obs and p.stats["finished"]:
            from obs_audit import audit

            content = audit(obs.recording, summary, args.demo)
            put(out / "obs-audit.json", content)
            if not content["passed"] or not summary.get("endurance", {}).get(
                "passed", True
            ):
                raise RuntimeError("OBS demo audit incomplete")
        if not args.obs:
            mux(out, screen.n, screen.sounds + screen.guest_track, [])
            print(out / "full.mp4", flush=True)
            if getattr(args, "review_clips", 0):
                from review_show import prepare

                prepare(
                    out, out / "full.mp4", library, out / "review", args.review_clips
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", type=Path)
    mode.add_argument("--model", action="store_true", help="Calls AGY and the configured voice backend")
    parser.add_argument("--events", type=Path, help="local C# Rehearsal executable")
    parser.add_argument(
        "--obs", type=Path, help="C# Rehearsal path for dedicated local OBS recording"
    )
    parser.add_argument(
        "--tier-screen",
        nargs="?",
        const=17653,
        type=int,
        metavar="PORT",
        help="serve an isolated browser source for avatar tiers on localhost",
    )
    parser.add_argument("--monitor", action="store_true")
    parser.add_argument("--fast", action="store_true")
    parser.add_argument(
        "--endurance", action="store_true", help="private 30-minute demo through OBS"
    )
    parser.add_argument(
        "--supervised", action="store_true", help="stop if the local supervisor exits"
    )
    parser.add_argument("--preview", action="store_true")
    parser.add_argument(
        "--review-clips",
        type=int,
        choices=range(1, 13),
        help="export private avatar-only clips locally after muxing",
    )
    parser.add_argument("--autoplan", action="store_true")
    parser.add_argument(
        "--pk-sim",
        type=Path,
        metavar="PEER.mp4",
        help="private two-end RTC call with a local fixture",
    )
    parser.add_argument(
        "--pk-incoming", action="store_true", help="simulate an incoming invitation"
    )
    parser.add_argument(
        "--pk-voice-only",
        action="store_true",
        help="test guest microphone with camera disabled",
    )
    parser.add_argument("--public-live", action="store_true")
    parser.add_argument(
        "--lottery", action="store_true", help="draw from waiting participants"
    )
    parser.add_argument(
        "--cards", type=Path, help="explicitly approved public material"
    )
    parser.add_argument(
        "--visits", type=Path, help="existing private, room-specific opt-in archive"
    )
    parser.add_argument(
        "--follow-up", type=Path, help="directory of previously approved review clips"
    )
    parser.add_argument(
        "--transition-note",
        type=Path,
        help="local, pre-approved Fish voice note for recovery",
    )
    parser.add_argument("--voice-transport", choices=("pcm", "opus"), default="pcm")
    parser.add_argument("--seconds", type=int, default=300)
    parser.add_argument("--calls", type=int, default=36)
    parser.add_argument(
        "--window",
        nargs=2,
        metavar=("START", "END"),
        help="local rehearsal window with ISO timezone",
    )
    parser.add_argument("--model-limit", nargs=2, metavar=("CURRENCY", "AMOUNT"))
    parser.add_argument("--voice-limit", type=int, help="synthesis characters")
    parser.add_argument("--weekly-reserve", type=float)
    parser.add_argument("--five-hour-reserve", type=float)
    parser.add_argument("--attention", type=Path, required=True)
    parser.add_argument("--ready", default="Ready")
    parser.add_argument("--library", default="params.json")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    configure_station(args, os.environ)
    if (
        args.fast
        and (args.monitor or args.obs or not args.demo)
        or (args.tier_screen is not None and not 1024 <= args.tier_screen <= 65535)
        or (args.endurance and (not args.demo or not args.obs))
        or ((args.events or args.cards or args.autoplan or args.lottery) and args.demo)
        or (args.demo and (args.window or Budget.from_args(args).settings()))
        or (args.review_clips and args.obs)
        or (args.visits and not args.events)
        or (args.follow_up and args.demo)
        or (args.demo and args.voice_transport != "pcm")
        or (args.transition_note and (args.demo or args.preview))
        or args.calls < 1 + int(args.autoplan)
    ):
        parser.error("invalid mode")
    run(args)
