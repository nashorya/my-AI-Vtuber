"""Single-show control over OpenBlive Studio's authenticated local WS v1.

The application owns Bilibili authentication. Only an armed local stage can
claim one live.start. No cookies, stream keys or raw replies belong in reports.
"""

import json
import os
import socket
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from bili_room import BiliRoom, RoomError, _destination
from push_route import (
    DEFAULT_HOST,
    RouteError,
    check_route,
    configured_server,
    obs_family,
    resolve,
    trusted_server,
)

AREA_NAMES = {
    371: ("虚拟主播", "虚拟日常"),
    627: ("生活", "手工绘画"),
    745: ("虚拟主播", "虚拟Gamer"),
}
READ_ONLY = {"session.get", "live.status.sync", "profile.sync"}
WRITES = {"profile.area.update", "live.start", "live.stop"}


def studio_error(action, error):
    """Only display known diagnostics. Studio may include URLs or credentials."""
    error = error if isinstance(error, dict) else {}
    message = error.get("message")
    code = error.get("code")
    message = message.strip() if isinstance(message, str) else ""
    if message in {
        "i18n.common.login_expired_relogin",
        "i18n.common.not_logged_in",
        "i18n.account.error.local_credential_empty",
        "i18n.live.error.csrf_missing",
    } or code in (-101, -111):
        hint = "主播登录失效或不完整，请在 Studio 的账户管理里重新登录。"
    elif message == "i18n.live.face_auth_required" or code in (60024, 60043, 13660024):
        hint = "B 站要求本人验证，请查看 Studio 和 B 站官方客户端。"
    elif message == "i18n.live.error.update_title_failed":
        hint = "Studio 开播前提交当前标题失败，请在直播控制中检查标题和审核状态。"
    elif message in ("invalid partition", "i18n.live.error.update_area_failed"):
        hint = "分区不可用或更新失败，请在 Studio 里核对当前分区。"
    elif message == "i18n.live.error.room_id_missing":
        hint = "Studio 没有获取到当前主播的房间号。"
    elif message in (
        "i18n.live.error.srt_unavailable",
        "i18n.live.error.start_linkage_failed_with_rollback",
    ):
        hint = "请在 Studio 检查 RTMP 设置、联动设置和房间状态。"
    elif code in (-412, 412, -509, 429):
        hint = "平台限制了请求，请在 Studio 查看提示，勿连续重试。"
    elif type(code) is int and -99999999 <= code <= 99999999:
        hint = f"平台返回码 {code}，请查看 Studio 的直播控制和日志。"
    elif code == "ACTION_FAILED":
        hint = "Studio 返回 ACTION_FAILED，请在 Studio 日志中核对该操作的具体原因。"
    else:
        hint = "回执不完整，请在 Studio 核对当前房间。"
    return RoomError(f"OpenBlive 未确认 {action}。{hint}")


def check_studio_settings():
    base = Path(os.environ.get("BILILIVE_CONFIG_HOME") or Path.home() / ".openblive")
    try:
        settings = json.loads((base / "app.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise RoomError(
            "找不到 OpenBlive Studio 0.3.1 的 app.json。请在系统设置保存全部设置。"
        ) from None
    if (
        not isinstance(settings, dict)
        or settings.get("live_control_mode") != "none"
        or settings.get("obs_ws_enabled")
        or any(
            str(settings.get(k, "")).strip()
            for k in ("on_live_start_command", "on_live_stop_command")
        )
    ):
        raise RoomError(
            "OpenBlive 系统设置请选择「不进行联动」，关闭 OBS 联动及开停播命令并保存。"
        )
    if settings.get("prefer_stream_protocol", "rtmp") != "rtmp":
        raise RoomError("OpenBlive 系统设置的推流协议偏好请选择「RTMP 默认」并保存。")
    server = configured_server(settings)
    if server is not None and not trusted_server(server):
        raise RoomError("请关闭 OpenBlive 的「强制使用特定服务器推流」并保存。")
    return server


def check_network(forced, *, report=False):
    try:
        check_route(forced, report=report)
    except RouteError as error:
        raise RoomError(f"{error} 未申请开播。") from None


def select_endpoint(stream, forced=None, cancelled=lambda: False):
    """Only pair a validated server with the code supplied for that route."""
    primary = _destination({"rtmp": stream.get("rtmp1")})
    if not trusted_server(primary[0]):
        raise RoomError("Studio 未返回有效的 B 站 RTMP 地址。")
    url = urlsplit(primary[0])
    if forced and url.hostname != urlsplit(forced).hostname:
        raise RoomError("Studio 返回的线路与强制推流设置不一致，请检查 OpenBlive。")
    routes = [(primary, "本场首选")]
    seen = {url.hostname}
    if not forced:
        endpoints = stream.get("endpoints")
        if isinstance(endpoints, list):
            for item in endpoints[:12]:
                if not isinstance(item, dict) or item.get("protocol") != "rtmp":
                    continue
                try:
                    alt = _destination({"rtmp": item})
                except RoomError:
                    continue
                if not trusted_server(alt[0]):
                    continue
                other = urlsplit(alt[0])
                if other.hostname in seen or other.scheme != url.scheme:
                    continue
                routes.append((alt, "本场备用"))
                seen.add(other.hostname)
                if len(routes) == 3:
                    break
        # Match the Studio linkage fallback for Bilibili's standard RTMP app.
        # Never downgrade TLS, repurpose a custom app, or reuse any earlier key.
        if (
            DEFAULT_HOST not in seen
            and url.scheme == "rtmp"
            and url.path.rstrip("/") == "/live-bvc"
        ):
            routes.append(
                (
                    (url._replace(netloc=DEFAULT_HOST).geturl(), primary[1]),
                    "OpenBlive 默认",
                )
            )
    family = obs_family()
    deadline = time.monotonic() + 7
    for attempt in range(2):
        if attempt:
            time.sleep(0.35)
        for (server, code), label in routes:
            if cancelled():
                raise RoomError("本场已取消")
            remaining = deadline - time.monotonic()
            if remaining < 0.1:
                break
            host = urlsplit(server).hostname
            if resolve(host, family, min(1.6, remaining)):
                print(f"推流地址解析成功，使用{label}线路 {host}。", flush=True)
                return server, code
            print(
                f"{label}线路 {host} 暂时无法解析，检查备用线路或重试解析。", flush=True
            )
    raise RoomError("本场推流域名解析失败（DNS），未向 OBS 发送推流指令。")


def call_studio(action, params=None):
    """No redirects, proxies, retries or arbitrary RPC calls."""
    from websockets.sync.client import connect

    if action not in READ_ONLY | WRITES:
        raise RoomError("不支持的 Studio 操作")
    token = os.environ.get("HER_OPENBLIVE_TOKEN")
    if not token:
        raise RoomError("OpenBlive 本机鉴权尚未设置")
    try:
        request_id = uuid.uuid4().hex
        with (
            socket.create_connection(("127.0.0.1", 12450), timeout=4) as raw,
            connect(
                "ws://127.0.0.1:12450/ws",
                sock=raw,
                proxy=None,
                additional_headers={"x-openblive-token": token},
                max_size=12 * 1024 * 1024,
                open_timeout=5,
                close_timeout=1,
            ) as ws,
        ):
            ws.send(
                json.dumps({"id": request_id, "action": action, "params": params or {}})
            )
            deadline = time.monotonic() + (
                12 if action in {"session.get", "live.status.sync"} else 35
            )
            while (left := deadline - time.monotonic()) > 0:
                message = json.loads(ws.recv(timeout=left))
                if not isinstance(message, dict) or message.get("id") != request_id:
                    continue
                result = message.get("result")
                if message.get("ok") is not True or not isinstance(result, dict):
                    raise studio_error(action, message.get("error"))
                if action in {"session.get", "live.status.sync"}:
                    return result
                code = result.get("code")
                if type(code) is not int or code != 0:
                    raise studio_error(
                        action, {"code": code, "message": result.get("msg")}
                    )
                if not isinstance(result.get("data"), dict):
                    raise studio_error(action, None)
                return result["data"]
            raise TimeoutError
    except RoomError:
        raise
    except Exception:  # noqa: BLE001 - Never print WS messages, session data or endpoints.
        raise RoomError(f"OpenBlive {action} 通信未获确认，没有重发请求。") from None


def live_stamp(value):
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    if type(value) is int:
        return value
    try:
        local = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        if local.year >= 2000:
            return int(local.replace(tzinfo=timezone(timedelta(hours=8))).timestamp())
    except (TypeError, ValueError):
        pass
    return 0


def identity(data):
    return tuple(
        v.strip() if isinstance(v, str) else ""
        for v in (data.get("live_key"), data.get("sub_session_key"))
    )


class StudioRoom:
    """Serialized by AirSession. Never adopt a pre-existing or replaced show."""

    def __init__(self, room_id, uid, areas):
        self.room_id, self.uid, self.areas = room_id, uid, areas
        self._session = None
        self._area_id = None
        self._uncertain = self._attempted = self._closing = False
        self.claim = None
        self.cancelled = lambda: False

    def _who(self, s):
        if (
            not isinstance(s, dict)
            or s.get("uid") != self.uid
            or str(s.get("room_id")) != str(self.room_id)
        ):
            raise RoomError(
                f"Studio 当前账号或房间不匹配，需要 UID {self.uid} 和房间 {self.room_id}。"
            )

    def _local(self, monitor=True):
        info = call_studio("session.get")
        self._who(info.get("session"))
        if monitor and info.get("danmu_running") is not True:
            raise RoomError("弹幕监听已停止，请检查 OpenBlive。")
        return info["session"]

    def _sync(self, after=0):
        # Studio can return cached local state for 15s after a transition.
        # Only accept a newer, confirmed remote sync. Never repeat a mutation.
        for i in range(6 if after else 1):
            if after and time.time() < after + 1:
                time.sleep(min(1.05, after + 1.02 - time.time()))
            if i:
                time.sleep(0.7)
            before = int(time.time())
            s = call_studio("live.status.sync")
            self._who(s)
            when = s.get("last_sync_at")
            if s.get("error_code") or s.get("from_cache") is not False:
                raise RoomError("Studio 未能从 B 站同步房间状态，已拒绝缓存结果。")
            if (
                type(when) is not int
                or when < before - 1
                or when > time.time() + 2
                or when <= after
            ):
                continue
            status = s.get("live_status")
            if (
                type(status) is not int
                or status not in (0, 1)
                or s.get("is_live") is not bool(status)
            ):
                raise RoomError("房间状态不确定或正在轮播。")
            if s.get("is_hidden") or s.get("is_locked"):
                raise RoomError("直播间当前不可用。")
            return s
        raise RoomError("没有取得新的 B 站房间状态，请在 Studio 核对。")

    def _offline(self):
        local = self._local()
        if local.get("is_live") or local.get("live_status") not in (0, None):
            raise RoomError("Studio 显示已在播或轮播，未接管。")
        remote = self._sync()
        if remote["is_live"] or any(identity(remote)):
            raise RoomError("房间已有活动场次，不会重复开播。")

    def _profile(self, opening=True):
        data = call_studio("profile.sync")
        if (
            data.get("from_cache") is not False
            or not isinstance(data.get("title"), str)
            or type(data.get("area_id")) is not int
        ):
            raise RoomError("Studio 没有取得实时标题及分区，请核对直播控制页面。")
        if opening:
            # OpenBlive 0.3.1 itself submits the saved title on live.start.
            # Never let a stale draft replace the title read back from Bilibili.
            state = data.get("profile_state")
            title = state.get("title") if isinstance(state, dict) else None
            if not data["title"].strip():
                raise RoomError(
                    "直播间标题为空，请先在 Studio 直播控制中设置标题并确认生效。"
                )
            if not isinstance(title, dict):
                raise RoomError(
                    "Studio 未返回标题同步状态，请在直播控制中同步房间资料。"
                )
            if title.get("review") != "none":
                raise RoomError("Studio 的标题审核状态尚未确认，请在直播控制中检查。")
            if (
                title.get("transport") != "synced"
                or title.get("submitted") != data["title"]
                or title.get("effective") != data["title"]
            ):
                raise RoomError(
                    "Studio 保存的标题与 B 站当前标题不一致，请在直播控制中同步为当前生效标题。"
                )
        return data

    def preflight(self):
        forced = check_studio_settings()
        check_network(forced, report=True)
        if forced:
            print("OpenBlive 正在强制使用特定服务器，本场只使用指定线路。")
        self._offline()
        self._profile()
        self._local()
        print("本场沿用 B 站已生效的标题。小双的节目名仅用于本场编排。")

    def _armed(self):
        if (
            self.claim is None
            or os.getenv("HER_AIR_ARMED") != "one-show"
            or os.getenv("HER_ROOM") != str(self.room_id)
        ):
            raise RoomError("没有本机单场开播授权。")

    def _owned(self, allow_off=False):
        if self._session is None:
            raise RoomError("没有可核实的本场标识。")
        self._local(monitor=False)
        s = self._sync()
        if allow_off and not s["is_live"]:
            return None
        if (
            not s["is_live"]
            or (live_stamp(s.get("live_time")), identity(s)) != self._session
        ):
            raise RoomError("房间场次已变化，不会控制其他场次。")
        return s

    def _set_area(self, area_id, opening):
        self._armed()
        if not opening and area_id == self._area_id:
            return
        if self.cancelled():
            raise RoomError("本场已取消")
        current = self._profile(opening)
        if current["area_id"] != area_id:
            if opening:
                self._offline()
            else:
                self._owned()
            if self.cancelled():
                raise RoomError("本场已取消")
            parent, child = AREA_NAMES[area_id]
            reply = call_studio(
                "profile.area.update", {"parent": parent, "child": child}
            )
            if reply.get("area_id") != area_id:
                raise RoomError("Studio 未确认目标分区。")
            for i in range(3):
                if i:
                    time.sleep(1)
                current = self._profile(opening)
                if current["area_id"] == area_id:
                    break
            else:
                raise RoomError("目标分区还未生效，请在 Studio 中核对分区。")
        self._area_id = area_id

    def start(self, title, category):
        self._armed()
        if self._attempted:
            raise RoomError("本次开播请求已使用。")
        meta = BiliRoom._metadata(self, title, category)
        forced = check_studio_settings()
        check_network(forced)
        self._offline()
        self._set_area(meta["area_id"], True)
        if forced != check_studio_settings():
            raise RoomError("检查期间 OpenBlive 的推流线路设置已变化，请重新检查。")
        self._offline()
        if self.cancelled():
            raise RoomError("本场已取消")
        self.claim()
        self._attempted = self._uncertain = True
        requested = int(time.time())
        result = call_studio("live.start")
        issued = result.get("session")
        self._who(issued)
        stream = result.get("stream_info")
        if (
            not isinstance(stream, dict)
            or issued.get("is_live") is not True
            or not any(identity(stream))
            or identity(stream) != identity(issued)
        ):
            raise RoomError("Studio 未返回可核实的新场次标识。请核对房间，勿重复开播。")
        synced = self._sync(after=int(time.time()))
        stamp = live_stamp(synced.get("live_time"))
        if (
            not synced["is_live"]
            or identity(synced) != identity(stream)
            or not requested - 5 <= stamp <= time.time() + 5
        ):
            raise RoomError("无法核实新场次的开始时间和归属，请人工检查 Studio。")
        self._session = (stamp, identity(synced))
        self._uncertain = False
        try:
            return select_endpoint(stream, forced, self.cancelled)
        except RoomError:
            self.stop()
            raise

    def check(self):
        self._owned()
        return True

    def update(self, title, category):
        if self._closing:
            raise RoomError("本场已结束。")
        self._owned()
        meta = BiliRoom._metadata(self, title, category)
        self._set_area(meta["area_id"], False)
        return self.check()

    def stop(self):
        if self._session is None:
            # An ambiguous opening error is propagated by start. Do not mask it
            # with a second exception or take over a room we cannot prove we own.
            return True
        self._armed()
        if self._owned(allow_off=True) is not None and not self._closing:
            check_studio_settings()
            self._closing = True
            receipt = call_studio("live.stop")
            if (
                receipt.get("live_stopped") is not True
                or receipt.get("session_consistent") is not True
            ):
                raise RoomError("Studio 未确认本场下播，请立刻检查房间状态。")
            self._who(receipt.get("session"))
        for _ in range(2):
            if self._sync(after=int(time.time()))["is_live"]:
                raise RoomError("房间仍在播，需要人工确认。")
        self._session = None
        return True
