"""Local operator-owned Bilibili room. Importing this module never contacts a service."""

import asyncio
import json
import os
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from her.live_program.audience import public

CATEGORIES = {"互动绘画", "虚拟聊天", "单机游戏"}


class RoomError(RuntimeError):
    """Public error with no response body, account, credentials or push URL."""


def _positive(x):
    return type(x) is int and x > 0


class _Sdk:
    """Only instantiated for a locally configured room. Never log SDK payloads."""

    def __init__(self, room_id, cookies):
        from bilibili_api import (
            Api,
            Credential,
            live,
            request_log,
            request_settings,
            sync,
            user,
        )

        request_log.set_on(False)
        request_settings.set_timeout(5)
        request_settings.set_enable_auto_buvid(False)
        self.credential = Credential(**cookies)
        self.room = live.LiveRoom(room_id, credential=self.credential)
        self.user, self.api, self.sync = user, Api, sync

    def call(self, action, **data):
        if action == "identity":
            task = self.user.get_self_info(credential=self.credential)
        elif action == "read":
            task = self.room.get_room_info()
        elif action == "start":
            task = self.room.start(data["area_id"])
        elif action == "stop":
            task = self.room.stop()
        elif action == "update":
            task = (
                self.api(
                    url="https://api.live.bilibili.com/room/v1/Room/update",
                    method="POST",
                    verify=True,
                    credential=self.credential,
                )
                .update_data(room_id=self.room.room_display_id, **data)
                .result
            )
        else:
            raise RoomError("未知房间操作")
        return self.sync(asyncio.wait_for(task, timeout=7))


def _destination(result):
    # Accept only a server and a stream name, never a command or a local path.
    rtmp = result.get("rtmp")
    if isinstance(rtmp, dict):
        addr, key = rtmp.get("addr"), rtmp.get("code")
        if all(
            isinstance(x, str)
            and x
            and x.isascii()
            and x.isprintable()
            and not any(c in x for c in (" ", "\\", "#"))
            for x in (addr, key)
        ):
            try:
                url = urlsplit(addr)
                if (
                    url.scheme in ("rtmp", "rtmps")
                    and url.hostname
                    and not url.username
                    and not url.password
                    and not url.query
                    and url.path.strip("/")
                    and not key.startswith("/")
                    and "://" not in key
                ):
                    return addr, key
            except ValueError:
                pass
    raise RoomError("开播回执缺少有效的推流信息")


class BiliRoom:
    @classmethod
    def from_file(cls, path):
        try:
            path = Path(path).resolve(strict=True)
            row = json.loads(path.read_text(encoding="utf-8-sig"))
            room_id, uid, areas = row["room_id"], row["uid"], row["areas"]
            if (
                not _positive(room_id)
                or not _positive(uid)
                or not isinstance(areas, dict)
                or set(areas) != CATEGORIES
                or not all(map(_positive, areas.values()))
            ):
                raise ValueError
            secret = (path.parent / row["credentials"]).resolve(strict=True)
            if secret == path or (os.name == "posix" and secret.stat().st_mode & 0o077):
                raise ValueError
            cookies = json.loads(secret.read_text(encoding="utf-8-sig"))
            required = {"sessdata", "bili_jct", "dedeuserid"}
            if (
                not required <= cookies.keys() <= required | {"buvid3", "buvid4"}
                or not all(
                    isinstance(x, str) and x and x.isprintable()
                    for x in cookies.values()
                )
                or cookies["dedeuserid"] != str(uid)
            ):
                raise ValueError
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            raise RoomError(
                "请检查本机房间配置、分区、账号和独立凭据文件权限"
            ) from None
        try:
            sdk = _Sdk(room_id, cookies)
        except Exception:  # noqa: BLE001 - SDK exceptions may include private payloads.
            raise RoomError("无法初始化本机 B 站 SDK") from None
        return cls(room_id, uid, areas, sdk)

    def __init__(self, room_id, uid, areas, sdk):
        self.room_id, self.uid, self.areas = room_id, uid, dict(areas)
        self._sdk = sdk
        self._lock = threading.RLock()
        self._attempted = self._closing = self._uncertain = False
        self._session = None

    def _call(self, operation, **data):
        try:
            return self._sdk.call(operation, **data)
        except Exception as exc:  # noqa: BLE001 - translate SDK exceptions without the response.
            if getattr(exc, "code", None) in (60024, 60043, 13660024):
                raise RoomError(
                    "平台要求本人在官方客户端完成身份验证，未自动重试"
                ) from None
            raise RoomError(
                f"B 站 {operation} 未获确认，请检查客户端和本场状态"
            ) from None

    def _identity(self):
        user = self._call("identity")
        if not isinstance(user, dict) or user.get("mid") != self.uid:
            raise RoomError("本机登录账号不匹配")

    def _read(self):
        data = self._call("read")
        info = data.get("room_info") if isinstance(data, dict) else None
        if (
            not isinstance(info, dict)
            or info.get("room_id") != self.room_id
            or info.get("uid") != self.uid
            or type(info.get("live_status")) is not int
            or info["live_status"] not in (0, 1)
        ):
            raise RoomError("直播间身份或状态不符")
        return info

    def _owned(self, *, allow_off=False):
        if self._session is None:
            raise RoomError("当前没有本程序持有的场次")
        info = self._read()
        if not info["live_status"] and allow_off:
            return None
        if not info["live_status"] or info.get("live_start_time") != self._session:
            raise RoomError("本场状态已变化，停止自动操作")
        return info

    def _metadata(self, title, category):
        if (
            not public(title, 20)
            or not title.isprintable()
            or not isinstance(category, str)
            or category not in self.areas
        ):
            raise RoomError("标题或分区不可用")
        return {"title": title, "area_id": self.areas[category]}

    def _apply(self, metadata):
        before = self._owned()
        if any(before.get(k) != v for k, v in metadata.items()):
            self._call("update", **metadata)
            for i in range(3):
                if i:
                    time.sleep(0.5)
                info = self._owned()
                if all(info.get(k) == v for k, v in metadata.items()):
                    return
            raise RoomError("未确认本场标题和分区")

    def start(self, title, category):
        with self._lock:
            if self._attempted:
                raise RoomError("本次开播请求已使用，不自动重试")
            meta = self._metadata(title, category)
            self._identity()
            before = self._read()
            if (
                before["live_status"] != 0
                or before.get("is_locked")
                or before.get("is_hidden")
            ):
                raise RoomError("该房间已在播或不可用")
            self._attempted = self._uncertain = True
            requested = int(time.time())
            result = self._call("start", area_id=meta["area_id"])
            if not isinstance(result, dict) or result.get("change") not in (1, True):
                raise RoomError("未确认新建场次，需人工核对，未接管已有直播")
            for i in range(5):
                if i:
                    time.sleep(0.5)
                current = self._read()
                if current["live_status"] == 1:
                    break
            stamp = current.get("live_start_time")
            if (
                not current["live_status"]
                or not _positive(stamp)
                or stamp == before.get("live_start_time")
                or not requested - 5 <= stamp <= int(time.time()) + 5
                or result.get("start_time", stamp) != stamp
            ):
                raise RoomError("未核实新场次归属，需人工检查房间")
            self._session = stamp
            self._uncertain = False
            try:
                destination = _destination(result)
                self._apply(meta)
                return destination
            except RoomError:
                self.stop()
                raise

    def update(self, title, category):
        with self._lock:
            if self._closing:
                raise RoomError("正在结束本场")
            meta = self._metadata(title, category)
            self._identity()
            self._apply(meta)
            return True

    def check(self):
        with self._lock:
            self._owned()
            return True

    def stop(self):
        with self._lock:
            if self._uncertain:
                raise RoomError("开播结果未知，请手动确认房间状态")
            if self._session is None:
                return True
            self._identity()
            if self._owned(allow_off=True) is not None and not self._closing:
                self._closing = True
                self._call("stop")
            previous_off = False
            for i in range(6):
                if i:
                    time.sleep(0.5)
                off = self._owned(allow_off=True) is None
                if off and previous_off:
                    self._session = None
                    return True
                previous_off = off
            raise RoomError("未确认房间已结束，请在本机手动检查")
