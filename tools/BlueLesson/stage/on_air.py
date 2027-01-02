"""Opt-in, single-show Bilibili lifecycle. No platform access on rehearsal paths."""

from concurrent.futures import ThreadPoolExecutor
import os
import time

from bili_room import BiliRoom


def require_air(args, env):
    if not getattr(args, "public_live", False):
        return False
    if not (
        args.supervised
        and args.model
        and args.autoplan
        and args.events
        and args.obs
        and not args.preview
        and not args.demo
        and not args.fast
        and not getattr(args, "fixture", False)
        and env.get("HER_AIR_ARMED") == "one-show"
        and env.get("HER_BILI_ROOM_FILE")
        and env.get("HER_STAGE_LAYOUTS")
        and env.get("HER_ROOM", "").isdigit()
    ):
        raise ValueError("公开场次需要本机单场授权、房间、实时主持、事件和 OBS")
    return True


class AirSession:
    """Serialize all SDK calls on a single worker. Never persist the endpoint."""

    def __init__(self, room, cancelled):
        self.room = room
        self.cancelled = cancelled
        self.pending = None
        self.requested = None
        self.next_check = 0
        self.closed = False
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="room")

    @classmethod
    def local(cls, cancelled):
        room = BiliRoom.from_file(os.environ["HER_BILI_ROOM_FILE"])
        if str(room.room_id) != os.environ["HER_ROOM"]:
            raise ValueError("弹幕与开播房间不一致")
        return cls(room, cancelled)

    def begin(self, program):
        if self.cancelled() or self.requested is not None:
            raise RuntimeError("场次已取消或已启动")
        self.requested = (program.title, program.director.category)
        address = self.pool.submit(self.room.start, *self.requested).result()
        if self.cancelled():
            raise RuntimeError("准备期间已取消")
        return address

    def verify(self):
        if self.cancelled():
            raise RuntimeError("开场已取消")
        self.pending = self.pool.submit(self.room.check)
        self.next_check = time.monotonic() + 5

    def tick(self, program):
        if self.pending:
            if not self.pending.done():
                return
            self.pending.result()
            self.pending = None
        desired = (program.title, program.director.category)
        if desired != self.requested:
            self.requested = desired
            self.pending = self.pool.submit(self.room.update, *desired)
        elif time.monotonic() >= self.next_check:
            self.pending = self.pool.submit(self.room.check)
            self.next_check = time.monotonic() + 5

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            if self.requested is not None:
                if self.pending:
                    self.pending.cancel()
                if not self.pool.submit(self.room.stop).result():
                    raise RuntimeError("关房未确认，请人工检查")
                if self.pending and not self.pending.cancelled():
                    self.pending.result()
        finally:
            self.pool.shutdown()
