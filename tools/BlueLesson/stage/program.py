"""Single-writer show clock. Model, speech and avatar work never own the clock."""

import math
import re
import secrets
import sqlite3
from collections import Counter, deque
from dataclasses import dataclass

from her.live_program.audience import ANSWERS, Ledger, Poll, compact, leaks, public
from her.live_program.games import TOPICS, CatTrip, GameWindow, Quiz, Reverse

from directing import Director
from participants import Signups

NAMES = {
    "talk": "海边杂谈",
    "draw": "十笔画室",
    "trip": "黑猫找挂件",
    "reverse": "画手接力",
    "portrait": "头像锐评",
    "outro": "下次见",
}
DURATIONS = {
    "talk": 30,
    "draw": 69,
    "trip": 54,
    "reverse": 65,
    "portrait": 60,
    "outro": 20,
}
SCHEDULE = tuple(NAMES)
OPENING = {"画室": "draw", "探险": "trip", "猜画": "reverse"}
ON_REQUEST = {**OPENING, "锐评": "portrait"}
VOTE_SECONDS = 20
RESULT_SECONDS = 4


@dataclass(frozen=True)
class Slot:
    scene: str
    duration: float
    topic: str = "cat"


def schedule(
    seconds,
    topics=("cat", "rabbit", "whale", "umbrella", "moon", "fish", "apple"),
    *,
    focused=False,
):
    if not 60 <= seconds <= 3600 or not topics or any(t not in TOPICS for t in topics):
        raise ValueError("invalid rundown")
    left = seconds
    opening = min(30, seconds * 0.1)
    end = min(20, seconds * 0.1)
    result = [Slot("talk", opening)]
    left -= opening + end
    # Distribute the remainder over full segments so the last game has time to finish.
    middle = ("draw", "talk", "portrait") if focused else SCHEDULE[1:-1]
    block = sum(DURATIONS[k] for k in middle)
    cycles = max(1, round(left / block))
    scale = left / (cycles * block)
    for n in range(cycles):
        for name in middle:
            span = DURATIONS[name]
            result.append(
                Slot(
                    name,
                    span * scale,
                    topics[(n + int(name == "reverse")) % len(topics)],
                )
            )

    result.append(Slot("outro", end))
    return result


def eligible(now, window, minutes, available, limit):
    start, end = window
    return (
        start <= now
        and now + minutes * 60 <= end
        and 1 <= minutes <= 60
        and available
        and limit > 0
    )


class Program:
    def __init__(
        self,
        slots,
        fetch,
        limit=50,
        grace=2,
        *,
        lottery=False,
        tiers=None,
        hosted=False,
        focused=False,
    ):
        self.director = Director()
        self.flexible = False
        # Only scripted fixtures retain the old timed opening and closing polls.
        self.focused = focused
        self.hosted = hosted or focused
        self.outro_tally = False
        self.tiers = tiers
        self.lottery = lottery
        self.retry_at = 0
        self.recovery = None
        self.recoveries = 0
        self.output_frame = None
        self.slots = list(slots)
        self.opening_tally = False
        self.visits = None
        self.greeted = set()
        self.no_recall = set()
        self.follow_up = []
        self.cards = []
        self.title = ""
        self.fetch = fetch
        self.limit = limit
        self.budget_reason = None
        self.budget_ending = False
        self.grace = grace
        self.index = -1
        self.epoch = 0
        self.reply_until = 0.0
        self.now = 0
        self.book = Ledger()
        self.entries = Signups()
        self.painters = {}
        self.draft_id = 0
        self.panel = deque(maxlen=3)
        self.used = set()
        self.stats = Counter()
        self.log = []
        self.history = []
        self.messages = deque(maxlen=24)
        self.selected_events = []
        self.last = {}
        self.modifier = 0
        self.current = None
        self.owner_back = False
        self.direction = None
        self.rest_until = None
        self.rested = False
        self.stopped = False
        self.hold = False
        self.awaiting_play = False
        self.mute = False
        self.pause = False
        self.freeze = False
        self.broken = 0
        self.calls = 0
        self.approved = False
        self.subtitle = ""
        self.next_host = 0
        self.scene = ""
        self.quiz = self.trip = self.window = self.reverse = None
        self.poll = None
        self.switch()

    def note(self, kind, **public_data):
        if self.output_frame is not None:
            public_data["frame"] = self.output_frame
        self.log.append(
            dict(at=round(self.now, 3), scene=self.scene, event=kind, **public_data)
        )
        self.stats[kind] += 1

    def cancel_direction(self):
        if self.direction:
            self.note("host_action_cancelled", action=self.direction)
            self.direction = None

    def poll_visible(self):
        return bool(
            self.poll
            and (not self.hosted or self.now < self.poll.deadline + RESULT_SECONDS)
        )

    def vote_options(self):
        """Only offer real, remaining programs, in scheduled order."""
        if self.focused or self.scene != "talk" or self.poll or not self.hosted:
            return ()
        names = {v: k for k, v in ON_REQUEST.items()}
        return tuple(
            dict.fromkeys(
                names[s.scene] for s in self.slots[self.index + 1 :] if s.scene in names
            )
        )

    def reserve_for_poll(self, *, commit=False):
        # Keep the farewell, total runtime and a playable length for every game.
        need = max(0, self.now + VOTE_SECONDS + RESULT_SECONDS - self.until)
        spare = sum(
            max(0, slot.duration - 20) for slot in self.slots[self.index + 1 : -1]
        )
        if need > spare:
            return False
        if commit and need:
            for j in range(len(self.slots) - 2, self.index, -1):
                slot = self.slots[j]
                take = min(max(0, slot.duration - 20), need)
                if take:
                    self.slots[j] = Slot(slot.scene, slot.duration - take, slot.topic)
                    self.until += take
                    need -= take
                if need <= 0:
                    break
        return True

    def available_actions(self):
        """Only a spoken, still relevant host request may change the rundown."""
        actions = ["stay"]
        if (
            self.scene == "outro"
            or self.stopped
            or self.pause
            or self.mute
            or self.freeze
            or self.hold
            or self.rest_until is not None
            or self.now >= self.until
        ):
            return actions
        if self.owner_back:
            return ["stay", "finish"]
        if self.hosted and self.scene == "talk" and self.poll:
            if not self.opening_tally or self.now < self.poll.deadline + RESULT_SECONDS:
                return actions
            # The winner is a commitment. The moderator can still override.
            return ["stay", "next"]
        if len(self.vote_options()) >= 2 and self.reserve_for_poll():
            actions.append("vote")
        if (
            (
                self.quiz
                and (
                    self.quiz.ended is None
                    or (not self.focused and self.now < self.quiz.ballot.deadline)
                )
            )
            or (self.trip and not self.trip.done)
            or self.reverse
            or self.entries.current
            or (self.scene == "portrait" and self.entries.rows)
            or (self.scene == "reverse" and self.painters)
        ):
            return actions
        actions.append("next")
        if self.index > 0 or self.flexible:
            actions.append("finish")
        if self.flexible and not (
            self.scene == "talk" and self.poll and not self.opening_tally
        ):
            remaining = (
                sum(slot.duration for slot in self.slots[self.index + 1 : -1])
                + self.until
                - self.now
            )
            if remaining >= 12:
                actions.extend(
                    "go:" + k
                    for k in SCHEDULE[:-1]
                    if k != self.scene
                    and not (self.focused and k in ("trip", "reverse"))
                )
        if not self.rested and self.until - self.now >= 7:
            actions.append("rest")
        return actions

    def begin_line(self, action):
        if action != "stay" and action in self.available_actions():
            self.direction = action
            self.note("host_action_pending", action=action)

    def finish_line(self):
        action = self.direction
        if not action:
            return
        if action == "vote":
            # The invitation has actually finished playing. Cancelling a
            # prepared line, a failed TTS call or an interruption never votes.
            self.direction = None
            choices = self.vote_options()
            if (
                len(choices) < 2
                or self.owner_back
                or self.budget_reason
                or not self.reserve_for_poll(commit=True)
            ):
                self.note("host_action_cancelled", action=action)
                return
            self.poll = Poll(choices, self.now + VOTE_SECONDS)
            self.note("host_action", action=action)
            self.note("vote_started", choices=choices, deadline=self.poll.deadline)
            return
        if action not in self.available_actions():
            self.cancel_direction()
            return
        self.direction = None
        self.note("host_action", action=action)
        if action.startswith("go:"):
            # Replan only the unused time. Keep the original farewell and total budget.
            name = action[3:]
            pending = self.slots[self.index + 1 : -1]
            available = sum(slot.duration for slot in pending) + self.until - self.now
            match = next((slot for slot in pending if slot.scene == name), None)
            if match:
                pending.remove(match)
            duration = min(available, DURATIONS[name])
            first = Slot(
                name, duration, match.topic if match else self.slots[self.index].topic
            )
            replacement = [first]
            available -= duration
            for slot in pending:
                if available < 12:
                    break
                span = min(slot.duration, available)
                replacement.append(Slot(slot.scene, span, slot.topic))
                available -= span
            self.slots[self.index + 1 : -1] = replacement
            self.switch()
        elif action == "rest":
            self.rest_until = self.now + 5
            self.rested = True
            self.reset(True)
            if self.window:
                self.window.focus(False)
        else:
            self.switch(len(self.slots) - 1 if action == "finish" else None)

    def waiting_for_reply(self):
        # Only a selected chat reply can defer a scheduled scene boundary.
        # Calls to reset/switch and moderator controls always take precedence.
        return (
            self.scene in ("talk", "outro")
            and self.until <= self.now < self.reply_until
            and not (
                self.stopped
                or self.owner_back
                or self.pause
                or self.hold
                or self.direction
                or self.budget_reason
                or self.awaiting_play
                or self.freeze
                or self.mute
                or self.recovery
            )
        )

    def expire_chat(self, lifetime):
        while self.messages and self.now - self.messages[0][0] > lifetime:
            old = self.messages.popleft()
            self.note("chat_expired", seq=old[2])

    def reset(self, immediate=False, *, keep_chat=False):
        self.cancel_direction()
        self.awaiting_play = False
        self.epoch += 1
        self.reply_until = 0.0
        self.selected_events = []
        if not keep_chat and self.messages:
            self.note("chat_cleared", seqs=[row[2] for row in self.messages])
            self.messages.clear()
        self.next_host = self.now
        if immediate:
            self.current = None
            self.subtitle = ""
            self.panel.clear()
            if self.window and (self.pause or self.stopped):
                self.window.focus(False)

    def settle_opening(self):
        if self.scene != "talk" or self.poll is None or self.opening_tally:
            return
        self.opening_tally = True
        winner = self.poll.result()
        if winner:
            index = next(
                i
                for i in range(self.index + 1, len(self.slots))
                if self.slots[i].scene == ON_REQUEST[winner]
            )
            self.slots.insert(self.index + 1, self.slots.pop(index))
        self.note(
            "opening_result",
            result=winner,
            first=self.slots[self.index + 1].scene,
            votes=len(self.poll.ballots),
        )

    def switch(self, target=None, *, natural=False):
        if (
            self.hosted
            and self.scene == "talk"
            and self.poll
            and not self.opening_tally
            and (self.now < self.poll.deadline or target is not None)
        ):
            self.note("vote_cancelled", votes=len(self.poll.ballots))
            self.poll = None
        if target is None:
            self.settle_opening()
        if self.poll:
            self.note(
                "poll_closed", result=self.poll.result(), votes=len(self.poll.ballots)
            )
        self.rest_until = None
        self.rested = False
        if self.scene:
            self.note("leave")
        if self.scene == "portrait":
            if self.tiers is not None:
                self.tiers.enter(False)
            self.entries = Signups()
        if self.window:
            self.window.focus(False)
        if self.quiz:
            self.modifier = {"+1": 1, "-1": -1}.get(self.quiz.ballot.result(), 0)
        if self.reverse:
            self.reverse.withdraw()
        # Only fresh, already screened messages may follow a scheduled
        # transition into conversation. Never carry commands or game answers.
        next_index = self.index + 1 if target is None else target
        keep = (
            natural
            and next_index < len(self.slots)
            and not self.owner_back
            and not (
                self.pause
                or self.hold
                or self.mute
                or self.freeze
                or self.budget_reason
            )
            and self.scene != "portrait"
            and self.reverse is None
            and self.slots[next_index].scene in ("talk", "outro", "reverse")
        )
        if keep:
            self.expire_chat(30)
        self.reset(True, keep_chat=keep)
        self.approved = False
        self.quiz = self.trip = self.reverse = self.window = None
        self.poll = None
        self.opening_tally = False
        self.index = self.index + 1 if target is None else target
        if self.index >= len(self.slots):
            self.stopped = True
            self.note("finished")
            return
        slot = self.slots[self.index]
        self.scene = slot.scene
        self.director.reset()
        if self.tiers is not None and self.scene == "portrait":
            self.tiers.enter(True)
            self.tiers.suspend(self.pause)
        self.start = self.now
        self.until = self.start + slot.duration
        self.mode = "talk" if self.scene in ("talk", "outro") else "desktop"
        self.note("enter", slot=self.index)
        if self.scene == "draw":
            grace = min(self.grace, slot.duration * 0.1)
            self.quiz = Quiz(
                slot.topic,
                self.start,
                slot.duration * 0.80 - grace,
                grace,
                self.modifier,
            )
        elif self.scene == "trip":
            self.trip = CatTrip(self.start, min(10, slot.duration * 0.28))
            self.window = GameWindow(self.trip)
            self.poll = self.trip.poll
        elif self.scene == "reverse":
            self.begin_drawing(slot.topic)
        elif (
            self.scene == "talk"
            and not self.hosted
            and self.index == 0
            and slot.duration >= 6
            and {s.scene for s in self.slots[1:5]} == set(SCHEDULE[1:-1])
        ):
            self.poll = Poll(tuple(OPENING), self.start + min(12, slot.duration * 0.45))
        elif self.scene == "outro" and not self.hosted:
            self.poll = Poll(("画室", "探险", "杂谈"), self.start + slot.duration * 0.6)
            self.outro_tally = False
        if keep and self.messages:
            if self.scene == "reverse":
                allowed = deque(maxlen=self.messages.maxlen)
                for item in self.messages:
                    if self.reverse or leaks(item[-1], slot.topic):
                        self.note("chat_isolated", seq=item[2])
                    else:
                        allowed.append(item)
                self.messages = allowed
            if self.messages:
                self.note("chat_carried", seqs=[row[2] for row in self.messages])
        self.checkpoint = self.now

    def pick(self, rows):
        if self.lottery and len(rows) > 1:
            self.note("lottery", candidates=len(rows))
            return secrets.choice(tuple(rows))
        return next(iter(rows), "")

    def begin_drawing(self, topic):
        for uid, expiry in list(self.painters.items()):
            if self.now >= expiry:
                del self.painters[uid]
        uid = self.pick(self.painters)
        if uid:
            del self.painters[uid]
            self.draft_id += 1
            self.reverse = Reverse(uid, topic, self.until)
            self.note("ticket")

    def visible(self, name, text, kind):
        self.panel.append((self.stats["accepted"], name, text, kind))
        seq = self.stats["accepted"]
        self.note("on_screen", seq=seq, category=kind)

    def enqueue(self, uid, name, text, kind):
        if len(self.messages) == self.messages.maxlen:
            self.note("chat_overflow", seq=self.messages[0][2])
        self.messages.append((self.now, uid, self.stats["accepted"], kind, name, text))

    def ingest(self, event):
        source = event.get("source")
        text = event.get("text")
        text = text.strip() if isinstance(text, str) else ""
        name = event.get("sender", "")
        raw = event.get("uid", "")
        if (
            self.stopped
            or source not in ("openblive", "simulation", "operator")
            or not isinstance(raw, str)
            or not isinstance(event.get("mid", ""), str)
        ):
            self.stats["rejected"] += 1
            return
        uid = (
            f"{source}/{raw}"
            if (source == "openblive" and re.fullmatch("[1-9][0-9]{0,19}", raw))
            or (source == "simulation" and raw)
            else ""
        )
        # Revocation must work even if the name fails the display filter or input is paused.
        if text == "忘记我" and event.get("kind", "comment") == "comment":
            if self.visits is not None and source == "openblive" and uid:
                self.no_recall.add(uid)
                if uid in self.greeted:
                    self.reset(True)
                    self.history.clear()
                try:
                    if self.visits.forget(uid):
                        self.note("forgotten")
                except (OSError, sqlite3.Error):
                    self.visits = None
                    self.note("forget_failed")
                    print(
                        "回访记录删除失败，已停用本场回访识别。请场控检查本机档案。",
                        flush=True,
                    )
            return
        withdraw = (
            uid
            and text in ("撤回", "取消报名", "不评了", "取消画画")
            and event.get("kind", "comment") == "comment"
        )
        if not withdraw and (not public(text) or not public(name, 14)):
            self.stats["rejected"] += 1
            return
        if not self.book.fresh(source, event.get("mid")):
            self.stats["duplicates"] += 1
            return
        self.stats["accepted"] += 1
        seq = self.stats["accepted"]
        self.note("audience_received", seq=seq)
        if uid:
            self.used.add(uid)
        if (
            event.get("kind", "comment") == "comment"
            and text in ("撤回", "取消报名", "不评了", "取消画画")
            and uid
        ):
            if text != "不评了":
                self.painters.pop(uid, None)
            active = text != "取消画画" and uid == self.entries.current
            if text != "取消画画":
                self.entries.withdraw(uid)
                if self.tiers is not None:
                    self.tiers.withdraw(uid)
            if text != "不评了" and self.reverse and self.reverse.uid == uid:
                active = True
                self.reverse.withdraw()
                self.reverse = None
            if active:
                self.reset(True)
                self.approved = False
            self.note("withdraw")
            return
        if self.rest_until is not None:
            return
        if self.pause or self.freeze or not event.get("kind", "comment") == "comment":
            if (
                not self.pause
                and not self.freeze
                and event.get("kind") == "gift"
                and not self.reverse
            ):
                self.visible(name, text, "gift")
                self.enqueue(uid, name, text, "礼物")
            else:
                self.note("chat_isolated", seq=seq)
            return
        match = re.fullmatch(r"评我(?: (温柔|吐槽|加辣))?", text)
        if match:
            if self.entries.enroll(
                uid, name, match[1] or "吐槽", event.get("face", ""), self.now
            ):
                self.note("registered")
            return
        if text == "我来画" and uid:
            if self.reverse and self.reverse.uid == uid:
                return
            if len(self.painters) < 24:
                self.painters.setdefault(uid, self.now + 180)
            if (
                self.scene == "reverse"
                and not self.reverse
                and self.until - self.now > 4
            ):
                self.begin_drawing(self.slots[self.index].topic)
                self.reset()
            return
        if self.scene == "portrait" or (
            self.scene == "reverse"
            and (self.reverse or leaks(text, self.slots[self.index].topic))
        ):
            # While waiting for a painter, ordinary conversation is allowed.
            # The active guessing round still cannot see crowd answers.
            self.note("chat_isolated", seq=seq)
            return
        if self.quiz and self.quiz.ended is None:
            if self.quiz.submit(self.now, text, name, uid, self.book, self.index):
                self.reveal()
                return
            if leaks(text, self.quiz.subject):
                return
        if not self.focused and self.quiz and self.quiz.review:
            if self.quiz.review.vote(uid, text, self.now):
                self.stats["review_votes"] += 1
                return
            if re.fullmatch(r"(?:[abc]|(?:回放|第)[0-9]{1,2}笔?)", compact(text)):
                return
        if self.poll and (
            self.scene not in ("talk", "outro") or self.now < self.poll.deadline
        ):
            pairs = {str(i + 1): c for i, c in enumerate(self.poll.choices)}
            option = pairs.get(compact(text), compact(text))
            if option in self.poll.choices:
                previous = self.poll.ballots.get(uid)
                counted = self.poll.cast(uid, option, self.now)
                if counted and previous is None:
                    self.stats["votes"] += 1
                self.note(
                    "audience_vote",
                    seq=seq,
                    counted=counted,
                    changed=bool(counted and previous and previous != option),
                )
                if counted or self.scene not in ("talk", "outro"):
                    return
        # Keep short, distinct follow-ups together. One viewer repeating
        # a queued line does not suppress another viewer with the same text.
        chatting = self.scene in ("talk", "outro")
        repeat = any(
            m[-1] == text and (not chatting or m[1] == uid) for m in self.messages
        )
        burst = (
            sum(1 for m in self.messages if m[1] == uid and self.now - m[0] < 1) >= 4
            if chatting
            else self.now - self.last.get(uid, -100) < 1
        )
        if repeat or burst:
            self.stats["suppressed"] += 1
            self.note("chat_suppressed", seq=seq, reason="repeat" if repeat else "rate")
            return
        self.last[uid] = self.now
        self.visible(name, text, "comment")
        self.enqueue(uid, name, text, "弹幕")

    def reveal(self):
        self.reset()
        self.poll = None if self.focused else self.quiz.ballot
        self.note(
            "won" if self.quiz.winner else "time_up",
            answer=ANSWERS[self.quiz.subject][0],
            planned_strokes=len(self.quiz.board.lines),
        )
        # Keep the one already playing line, invalidate all proposed hints.
        if self.until - self.now > 18:
            self.until = self.now + 12
        self.quiz.open_review(self.until)
        progress = self.quiz.review.frozen
        self.note("pen_stopped", completed=int(progress), progress=round(progress, 3))

    def finish_review(self):
        if self.focused:
            return
        review = self.quiz.review if self.quiz else None
        if review and not review.closed and self.now >= review.deadline:
            review.closed = True
            self.note("review_result", **review.result())
            # Pending commentary may have been based on an earlier vote.
            self.reset()

    def control(self, cmd):
        if cmd == "owner-back":
            if not (self.owner_back or self.stopped or self.scene == "outro"):
                self.owner_back = True
                if self.direction != "finish":
                    # Discard pending plans, let the playing utterance finish.
                    self.reset()
                self.note("owner_returned")
            return
        if self.recovery is not None and cmd in (
            "stop",
            "skip",
            "end",
            "pause",
            "takeover",
            "mute",
            "clear",
            "hold",
            "freeze",
            "resume",
        ):
            self.recovery = None
            self.note("recovery_overridden")
        if cmd == "stop":
            self.stopped = self.mute = True
            self.painters.clear()
            self.rest_until = None
            self.reset(True)
            self.entries = Signups()
            if self.reverse:
                self.reverse.withdraw()
            if self.tiers is not None:
                self.tiers.enter(False)
            self.note("emergency_stop")
        elif cmd == "skip":
            self.switch()
        elif cmd in ("pause", "mute", "clear", "takeover"):
            if cmd in ("pause", "takeover"):
                self.rest_until = None
                self.pause = True
            self.reset(True)
            if cmd == "mute":
                self.mute = True
        elif cmd == "resume":
            self.rest_until = None
            self.pause = self.mute = self.freeze = self.hold = False
            self.broken = 0
            self.retry_at = 0
            if self.window:
                self.window.focus(True)
            self.next_host = self.now
        elif cmd == "freeze":
            self.cancel_direction()
            self.freeze = True
        elif cmd == "hold":
            self.cancel_direction()
            self.hold = True
        elif cmd == "play":
            self.hold = self.awaiting_play = False
        elif cmd == "approve" and self.scene == "portrait" and self.entries.image:
            self.approved = True
            self.reset()
        elif cmd == "dismiss" and self.reverse:
            self.reverse.withdraw()
            self.reverse = None
            self.reset(True)
        elif cmd == "dismiss" and self.scene == "portrait" and self.entries.current:
            self.entries.withdraw(self.entries.current)
            self.approved = False
            self.reset(True)
        elif cmd.startswith("approve ") and self.reverse:
            self.reverse.approve(int(cmd.split()[1]))
            self.reset()
            self.note("drawing_approved", revision=self.reverse.version)
        elif cmd == "end" and self.scene != "outro":
            self.switch(len(self.slots) - 1)
        else:
            raise ValueError("unknown or unavailable control")
        if self.tiers is not None:
            self.tiers.suspend(self.pause)
            if cmd == "clear":
                self.tiers.call("clear")
        self.note("control", action=cmd.split()[0])

    def advance(self, now):
        if not math.isfinite(now) or now < self.now:
            raise ValueError("clock")
        if self.stopped:
            return
        self.now = now
        for uid, expiry in list(self.painters.items()):
            if now >= expiry:
                del self.painters[uid]
        if self.pause:
            return
        if self.rest_until is not None:
            if now < self.rest_until:
                return
            self.rest_until = None
            if self.window:
                self.window.focus(True)
            self.next_host = now
            self.note("host_rest_ended")
        self.finish_review()
        if now >= self.until and not self.current:
            if self.waiting_for_reply():
                return
            end = self.owner_back and self.scene != "outro"
            self.switch(len(self.slots) - 1 if end else None, natural=not end)
            return
        if self.scene == "talk" and self.poll and now >= self.poll.deadline:
            self.settle_opening()
        if (
            self.scene == "outro"
            and self.poll
            and not self.outro_tally
            and now >= self.poll.deadline
        ):
            self.outro_tally = True
            # Invalidate an old poll announcement, not a pending audience
            # answer. Preserve comments that arrived during host generation.
            if not self.reply_until:
                self.reset(keep_chat=True)
            self.note("outro_result", result=self.poll.result())
        if self.quiz and self.quiz.expire(now):
            self.reveal()
        if self.trip:
            rev = self.trip.version
            self.trip.tick(now)
            if rev != self.trip.version:
                self.reset()
        old = self.entries.version
        self.entries.expire(now)
        if old != self.entries.version:
            self.reset(True)
            self.approved = False
        if self.scene == "portrait":
            if not self.entries.current:
                self.approved = False
            self.entries.start(self.fetch, self.pick)
            status = self.entries.poll()
            if status:
                self.note("preview", state=status)
        if (
            self.scene == "reverse"
            and not self.reverse
            and self.painters
            and self.until - now > 4
            and not self.freeze
        ):
            self.begin_drawing(self.slots[self.index].topic)
            self.reset()
        if self.reverse and self.reverse.status == "等待预览":
            key = (self.draft_id, self.reverse.draft.rev)
            if key != getattr(self, "waiting_draft", None):
                self.waiting_draft = key
                # Old guesses may finish remotely. They cannot enter the output queue.
                self.reset()
        if self.reverse and not self.reverse.ticket and self.reverse.status == "猜对啦":
            self.until = min(self.until, now + 6)

    def settle_budget(self):
        # Let issued audio play out and never initiate a paid farewell.
        if (
            not self.budget_reason
            or self.budget_ending
            or self.current
            or self.stopped
            or self.pause
        ):
            return
        self.budget_ending = True
        if self.scene != "outro":
            self.switch(len(self.slots) - 1)
        self.freeze = True
        self.until = self.now + 3
        if self.poll:
            self.poll.deadline = self.now
        self.note("local_goodbye")

    def fail(self, transient=False, stage="host"):
        self.broken += 1
        self.note("host_failure", stage=stage, transient=transient)
        self.retry_at = self.next_host = self.now + min(12, 2**self.broken)
        if self.broken >= 3:
            unattended = transient and not (
                self.pause
                or self.mute
                or self.hold
                or self.freeze
                or self.stopped
                or self.budget_reason
                or self.recoveries >= 2
                or self.calls >= self.limit
            )
            self.control("pause")
            if unattended:
                self.recoveries += 1
                self.recovery = self.recoveries
                self.note("recovery_wait")
            else:
                self.note("manual_required")

    def resume_after_probe(self, incident):
        if (
            self.recovery != incident
            or not self.pause
            or self.stopped
            or self.budget_reason
        ):
            return
        self.recovery = None
        self.reset(True)
        self.pause = False
        self.broken = 0
        self.retry_at = 0
        if self.window:
            self.window.focus(True)
        self.next_host = (
            self.now + 1
        )  # Allow a fresh event before an unsolicited fallback.
        if self.tiers is not None:
            self.tiers.suspend(False)
        self.note("recovery_connected")

    def context(self):
        state = {
            "节目": NAMES[self.scene],
            "可选编排": self.available_actions(),
            "get_live_state": self.director.context(self),
            "下个节目": NAMES[self.slots[self.index + 1].scene]
            if self.index + 1 < len(self.slots)
            else None,
            "剩余秒": round(self.until - self.now),
            "已说": self.history[-3:],
        }
        if self.owner_back and self.scene != "outro":
            state["场控提醒"] = (
                "电脑主人已回来。由你决定如何自然收尾，适时选择 finish 进入告别。"
                "不要口播这条提醒或透露电脑的使用情况。"
            )
            state["下个节目"] = NAMES["outro"]
        if self.follow_up:
            state["表演复盘建议"] = self.follow_up
        if self.scene == "talk":
            state.update(标题=self.title, 允许引用=self.cards)
            if "vote" in state["可选编排"]:
                state["可邀请点播"] = self.vote_options()
            if self.poll:
                state["本场点播" if self.hosted else "开场点播"] = self.poll.choices
                state.update(
                    剩余投票秒数=max(0, math.ceil(self.poll.deadline - self.now)),
                    票数=dict(self.poll.counts()),
                    已截止=self.opening_tally,
                    结果=self.poll.result() if self.opening_tally else None,
                )
                if not self.opening_tally:
                    state["下个节目"] = "投票尚未截止"
        if self.quiz:
            q = self.quiz
            state.update(
                笔数=len(q.board.lines),
                上限=q.board.limit,
                题目=ANSWERS[q.subject][0],
                阶段="揭晓" if q.ended is not None else "画画",
                提示=q.tip,
            )
            if q.ended is not None:
                r = q.review
                state.update(
                    猜中者=q.winner,
                    误猜=dict(zip(r.miss.choices, r.guesses)),
                    积分=self.book.top(),
                    实画笔数=round(r.frozen, 2),
                    下一题加减笔=dict(q.ballot.counts()),
                )
                if r.closed:
                    state.update(最佳误猜=r.miss.result(), 点播第几笔=r.stroke.result())
                else:
                    state.update(投票提示="发 A/B/C 选最佳误猜，发回放加数字选一笔")
            else:
                state.update(笔画=q.board.lines)
        if self.trip:
            state["游戏"] = self.trip.observe()
        if self.scene == "reverse":
            state.pop("已说")
            state["状态"] = (
                self.reverse.status
                if self.reverse
                else "邀请发我来画，无人则聊自己的画技"
            )
            if self.reverse:
                state["我猜过"] = self.reverse.attempts
        if self.scene == "portrait":
            if self.approved:
                name, style, *_ = self.entries.rows[self.entries.current]
                state.update(画面="本人的报名头像", 昵称=name, 风格=style)
                if self.tiers is not None:
                    from tier_screen import TIERS

                    state["头像分档"] = TIERS
            else:
                state["画面"] = "没有获准的头像，邀请发评我或讲自己的形象"
        if self.scene == "outro":
            state["积分"] = self.book.top()
        if self.scene == "outro" and self.poll:
            state.update(
                下期投票=dict(self.poll.counts()),
                下期候选=self.poll.choices,
                已截止=self.outro_tally,
                结果=self.poll.result() if self.outro_tally else None,
            )
        if self.focused:
            for key in ("剩余秒", "投票提示", "下一题加减笔", "最佳误猜", "点播第几笔"):
                state.pop(key, None)
            state["现场主持"] = True
            state["节奏"] = "自然收尾" if self.until - self.now < 15 else "继续互动"
        return state

    def select(self):
        if (
            self.mute
            or self.direction
            or self.rest_until is not None
            or self.pause
            or self.stopped
            or self.hold
            or self.now < self.retry_at
            or self.budget_reason
            or self.awaiting_play
            or self.calls >= self.limit
            or self.now >= self.until
        ):
            return
        # Normal conversation can outlast the previous model/voice call.
        # Keep the shorter window for games and other time-sensitive cues.
        chatting = self.scene in ("talk", "outro") or (
            self.scene == "reverse" and not self.reverse
        )
        self.expire_chat(30 if chatting else 10)
        if self.calls == self.limit - 1 and self.scene != "outro":
            return
        if self.now < self.next_host and not self.messages:
            return
        if self.scene == "portrait" and self.current:
            return
        if self.scene == "portrait" and self.entries.current and not self.approved:
            return
        if self.scene == "outro" and self.current:
            return
        if (
            self.scene == "reverse"
            and self.reverse
            and self.reverse.status == "等待预览"
        ):
            return
        if self.quiz and self.quiz.ended is None and self.now >= self.quiz.deadline:
            return
        if self.quiz and self.quiz.ended is not None and self.current:
            return
        if self.scene == "reverse" and self.current:
            return
        env = self.context()
        when = self.now
        self.selected_events = []
        if self.messages:
            when, uid, seq, *msg = self.messages.popleft()
            self.selected_events.append(seq)
            env["新消息"] = msg
            if chatting and msg[0] == "弹幕":
                while (
                    self.messages
                    and self.messages[0][3] == "弹幕"
                    and len(self.selected_events) < 6
                ):
                    _, _, extra_id, *extra = self.messages.popleft()
                    self.selected_events.append(extra_id)
                    env.setdefault("同批弹幕", []).append(extra)
            if (
                self.visits is not None
                and uid
                and uid not in self.greeted
                and uid not in self.no_recall
                and self.scene in ("talk", "outro")
            ):
                try:
                    if self.visits.returning(uid):
                        self.greeted.add(uid)
                        env["回访提示"] = (
                            "此账号之前公开参与过，允许简单欢迎回来。不要推测身份或编造往事。"
                        )
                        self.note("returning_selected")
                except (OSError, sqlite3.Error):
                    self.visits = None
                    self.note("archive_unavailable")
        self.calls += 1
        self.next_host = self.now + 35
        return self.epoch, when, env

    def can_rank(self):
        return (
            self.tiers is not None
            and self.scene == "portrait"
            and self.approved
            and self.entries.current is not None
            and self.entries.image is not None
            and not self.pause
            and not self.stopped
        )

    def apply(self, action):
        if "director" in action:
            self.director.apply(self, action["director"])
        tier = action.get("tier")
        if tier:
            if not self.can_rank():
                raise ValueError("no approved portrait")
            self.tiers.rank_avatar(self.entries.current, self.entries.image, tier)
            self.note("tier_ranked", tier=tier)

        if (
            self.quiz
            and self.quiz.ended is None
            and self.now < self.quiz.deadline
            and action.get("strokes")
        ):
            board = self.quiz.board
            self.quiz.edit(self.now, action["strokes"])
            self.note("strokes", count=len(board.lines))
        if self.trip and action.get("choice"):
            g = self.trip
            selected = g.observe()["choices"].index(action["choice"])
            result = self.window.input(
                g.game, g.version, "press", key=str(selected + 1)
            )
            self.note(
                "move",
                action=action["choice"],
                done=result["done"],
                found=result.get("found"),
            )
        if self.reverse and action.get("guess"):
            self.reverse.answer(self.reverse.version, action["guess"])
            self.note("guess", result=self.reverse.status)
