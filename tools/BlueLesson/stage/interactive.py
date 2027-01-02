"""Local rehearsal with live console input or a private, offline timing fixture."""

import argparse
import queue
import sys
import threading
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from motion import Blue
from performer import attention
from record import (
    FPS,
    Recording,
    ask,
    encoder,
    finish_blink,
    load_room,
    put,
    read,
    speech,
)
from stage_link import StageLink


def message(line, number):
    """Operator input only. No connection to a real room or payment system."""
    gift = line.startswith("/gift ")
    parts = (line[6:] if gift else line).strip().split(maxsplit=1)
    if len(parts) != 2 or line.startswith("/") and not gift:
        raise ValueError("格式为 昵称 内容 或 /gift 昵称 礼物名")
    sender, text = parts
    if len(sender) > 8 or len(text) > (9 if gift else 30) or not line.isprintable():
        raise ValueError("昵称最多 8 字，弹幕最多 30 字，模拟礼物最多 9 字")
    return {
        "id": number,
        "sender": sender,
        "text": text,
        "type": "gift" if gift else "comment",
    }


def keyboard(inbox):
    try:
        number = 0
        for raw in sys.stdin:
            line = raw.strip()
            if line == "/end":
                break
            if not line:
                continue
            try:
                event = message(line, number + 1)
            except ValueError as error:
                print(error, flush=True)
                continue
            number += 1
            inbox.put(event)
    finally:
        inbox.put(None)


class Conversation:
    """One backend request or prepared reply, one speaking slot, in arrival order."""

    def __init__(self, take, prepare):
        self.take = take
        self.prepare = prepare
        self.waiting = deque()
        self.pending = None
        self.history = []
        self.failed = []
        self.seen = set()
        self.winner = None
        self.cancelled = []

    def receive(self, event):
        key = event["id"]
        if type(key) is not int or key < 1:
            raise ValueError("invalid event id")
        if key in self.seen:
            return
        self.seen.add(key)
        if (
            self.take.mode == "desktop"
            and not self.take.panels.replay
            and event["type"] == "comment"
            and not self.winner
        ):
            from her.live_program.audience import guesses

            if guesses(event["text"], "cat"):
                self.winner = key
                self.take.apply({"kind": "won", "value": {"id": key}})
                self.cancelled.extend(e["id"] for e, _ in self.waiting)
                self.waiting.clear()
                if self.pending:
                    self.cancelled.append(self.pending[0]["id"])
                    self.pending[-1].cancel()
                    self.pending = None
        self.take.receive(event)
        self.waiting.append((event, self.take.frame))

    def advance(self):
        take = self.take
        if not self.pending and self.waiting:
            event, at = self.waiting.popleft()
            self.pending = event, at, self.prepare(event, list(self.history))
        if not self.pending:
            return
        event, at, job = self.pending
        if not job.done() or not take.can_speak():
            return
        self.pending = None
        try:
            result, pcm = job.result()
            if self.take.mode == "desktop" and not self.take.panels.replay:
                from her.live_program.audience import leaks

                if not self.winner and leaks(result["decision"]["text"], "cat"):
                    raise ValueError("spoiler")
                if self.winner:
                    result["decision"]["draw"] = []
            speech(pcm)  # Reject corrupt or silent audio before counting a reply.
        except (
            OSError,
            ValueError,
            RuntimeError,
            TypeError,
            KeyError,
            AttributeError,
        ) as exc:
            self.failed.append(
                {"id": event["id"], "frame": take.frame, "error": type(exc).__name__}
            )
            print("未播出", self.failed[-1], flush=True)
            return
        path = take.root / f"voice-{event['id']}.pcm"
        path.write_bytes(pcm)
        take.apply(
            {
                "kind": "respond",
                "reply_to": event["id"],
                "value": result,
                "pcm": path.name,
                "arrival": at,
            }
        )
        self.history.append([event["text"], result["decision"]["text"]])
        print(
            "回应", event["id"], "帧", take.frame, "至", take.voice_end - 1, flush=True
        )

    def drained(self):
        return (
            not self.waiting
            and not self.pending
            and self.take.frame >= self.take.voice_end
        )


class FrameSink:
    """Overlap FFmpeg pipe writes with rendering. Never queue a backlog of frames."""

    def __init__(self, encoder_pipe, pool):
        self.encoder_pipe = encoder_pipe
        self.pool = pool
        self.pending = None

    def flush(self):
        if self.pending is not None:
            self.pending.result()
            self.pending = None

    def write(self, data):
        self.flush()
        self.pending = self.pool.submit(self.encoder_pipe.write, data)


def perform(take, conversation, inbox, writer, monitor=None):
    """Render while the operator types and the worker waits for the next decision."""
    take.apply({"kind": "enter", "value": {"length": 24.0}})
    end = None
    closed = False
    start = time.monotonic()
    playback = []
    skipped_preview = 0
    while True:
        time.sleep(max(0, start + take.frame / FPS - time.monotonic()))
        if monitor and monitor.pg.event.get(monitor.pg.QUIT):
            closed = True
        if not closed and take.frame >= 180 * FPS and not take.panels.replay:
            print("已到三分钟，停止接收新输入，等待已接收的回复。", flush=True)
            closed = True
        # The offline input also completes delayed replies. Keep pumping
        # those after a window-close request while refusing new arrivals.
        if not closed or take.panels.replay:
            closed = inbox(conversation, closed)
        conversation.advance()
        if closed and end is None and conversation.drained():
            tail = take.frame + round(FPS * 1.4)
            if take.panels.board:
                tail = max(tail, round((take.panels.board.at + 1.3) * FPS))
            end = finish_blink(take.rig, tail)
        frame = take.tick(writer)
        latest = take.sounds[-1] if take.sounds else None
        signal = latest[1] if latest and latest[0] == take.frame - 1 else None
        if monitor:
            # Software GL can stall a local flip. Sacrifice a preview refresh,
            # never a frame in the recording or the start of an utterance.
            lag = time.monotonic() - start - take.frame / FPS
            if lag > 1 / FPS and take.frame % 2 and signal is None:
                skipped_preview += 1
            else:
                monitor.show(frame, signal)
        if signal is not None:
            playback.append(
                {
                    "id": take.speaking_to,
                    "frame": take.frame - 1,
                    "wall_s": round(time.monotonic() - start, 3),
                }
            )
        if end is not None and take.frame >= end:
            break
    put(
        take.root / "delivery.json",
        {
            "elapsed_s": round(time.monotonic() - start, 3),
            "frames": take.frame,
            "received": len(conversation.seen),
            "spoken": len(conversation.history),
            "failed": conversation.failed,
            "winner": conversation.winner,
            "cancelled": conversation.cancelled,
            "playback": playback,
            "skipped_preview": skipped_preview,
        },
    )


def console(take, worker, link):
    inbox = queue.Queue(maxsize=12)
    print("输入 昵称 消息 或 /gift 昵称 礼物名，输入 /end 等待说完并保存。", flush=True)
    threading.Thread(target=keyboard, args=(inbox,), daemon=True).start()

    def poll(chat, closed=False):
        # Backpressure on the local operator instead of silently discarding events.
        if len(chat.waiting) >= 8:
            return False
        try:
            event = inbox.get_nowait()
        except queue.Empty:
            return False
        if event is None:
            return True
        from her.live_program.audience import public

        if not public(event["text"]) or not public(event["sender"]):
            return False
        chat.receive(event)
        print("已接收", event["id"], "帧", take.frame, flush=True)
        return False

    def prepare(event, history):
        state = "海边小屋杂谈。"
        if take.mode == "desktop":
            state = (
                "黑猫正在画板上逐笔绘制。" if take.frame < 24 * FPS else "黑猫已画完。"
            )
            if getattr(take, "winner", None):
                state = (
                    "已经有人猜中黑猫，画笔停下，揭晓答案。draw必须为空，别承诺继续画。"
                )
            else:
                state += "画完也不揭题，口播不能说猫。"
            state += f"已安排装饰 {take.added}。画室的模拟礼物也显示在右上弹幕区。"
        return worker.submit(
            ask, link, take.mode, event, history, take.rig.library, state
        )

    return Conversation(take, prepare), poll


def demo(take, directory, rows):
    """Reuse authored keys and PCM. Only the arrival times are staged."""

    take.panels.replay = True
    arrivals = deque(rows)
    lookup = {row["event"]["id"]: row for row in rows}
    if len(lookup) != len(rows):
        raise ValueError("duplicate event id")
    last = 0
    for row in rows:
        if not last <= row["frame"] <= row["ready"] < 180 * FPS:
            raise ValueError("invalid replay times")
        last = row["frame"]
    ready = {}

    def prepare(event, history):
        reply = Future()
        ready[event["id"]] = reply
        return reply

    def poll(chat, closed=False):
        if closed:
            arrivals.clear()
        while arrivals and arrivals[0]["frame"] <= take.frame:
            chat.receive(arrivals.popleft()["event"])
        for number, future in list(ready.items()):
            row = lookup[number]
            if row["ready"] <= take.frame:
                data = (directory / f"voice-{number}.pcm").read_bytes()
                future.set_result(({"decision": row["decision"], "replay": True}, data))
                del ready[number]
        return not arrivals

    return Conversation(take, prepare), poll


def launch(args):
    root = args.out
    root.mkdir(parents=True, exist_ok=False)
    library = read(args.library)
    room = load_room(Path("room.png"))
    actor = Blue(args.ready, monitor=args.monitor)
    link = None
    try:
        if args.demo:
            fixture = read(args.demo / "events.json")
            mode = fixture["mode"]
            rules = fixture["attention"]
        else:
            mode = args.manual
            link = StageLink()
            rules = attention(link)["decision"]
        put(root / "attention.json", {"decision": rules})
        take = Recording(root, actor, mode, library, args.ready, room, rules)
        with ThreadPoolExecutor(max_workers=1) as worker:
            if args.demo:
                chat, poll = demo(take, args.demo, fixture["events"])
            else:
                chat, poll = console(take, worker, link)
            with (
                encoder(root / "scene.mp4", True) as pipe,
                ThreadPoolExecutor(max_workers=1) as pool,
            ):
                writer = FrameSink(pipe, pool)
                perform(take, chat, poll, writer, actor if args.monitor else None)
                writer.flush()
        take.finish()
        print(root / "full.mp4", flush=True)
        if chat.failed:
            raise RuntimeError("有回复未播出，详见 delivery.json")
    finally:
        actor.close()
        if link:
            link.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--manual", choices=("talk", "desktop"), help="real AGY and Fish calls"
    )
    source.add_argument(
        "--demo", type=Path, help="offline replay directory, no model calls"
    )
    parser.add_argument(
        "--monitor", action="store_true", help="preview picture and voice locally"
    )
    parser.add_argument("--ready", default="Ready")
    parser.add_argument("--library", default="params.json")
    parser.add_argument("--out", type=Path, required=True)
    launch(parser.parse_args())
