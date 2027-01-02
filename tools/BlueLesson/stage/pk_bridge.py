"""Optional one-show bilibilive sidecar. No streaming, account or arbitrary RPC tools."""

from __future__ import annotations

import http.client
import json
import select
import socket
import threading
import time

from pk_media import RATE, Capture
from pk_stage import Peer, State


class Sidecar:
    METHODS = frozenset(
        (
            "pk.session",
            "pk.link.panel",
            "pk.link.connect",
            "pk.link.cancel",
            "pk.accept",
            "pk.reject",
            "pk.link.start",
            "pk.end",
            "pk.link.disconnect",
            "rtc.preview.stop",
            "rtc.subscribe",
            "danmaku.connect",
            "danmaku.read",
            "config.get",
        )
    )

    def __init__(self, port, token, uid):
        if (
            not 1024 <= port <= 65535
            or not token
            or not uid.isdecimal()
            or int(uid) <= 0
        ):
            raise ValueError("PK configuration")
        self.port, self.token, self.uid = port, token, uid
        self.generation = None
        self.invalid = False

    def __call__(self, method, **params):
        if self.invalid:
            raise RuntimeError("sidecar identity expired")
        if method not in self.METHODS:
            raise ValueError("unknown sidecar operation")
        # A local authenticated long-running process owns the RTC session.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=4)
        try:
            conn.request(
                "POST",
                "/api/call",
                json.dumps({"method": method, "arguments": params}),
                {
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + self.token,
                },
            )
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError("sidecar request not confirmed")
            raw = response.read(2**20 + 1)
            if len(raw) > 2**20:
                raise ValueError("oversized sidecar reply")
            data = json.loads(raw)
        finally:
            conn.close()
        ctx = data.get("_context") or {}
        if str(ctx.get("uid")) != self.uid or type(ctx.get("generation")) is not int:
            self.invalid = True
            raise RuntimeError("sidecar identity missing")
        if self.generation is not None and ctx["generation"] != self.generation:
            self.invalid = True
            raise RuntimeError("sidecar identity changed")
        self.generation = ctx["generation"]
        if data.get("ok") is False or data.get("error"):
            raise RuntimeError("sidecar operation failed")
        return data


class RtpReceiver:
    """Dedicated local H.264/Opus tracks. Never sample the speaker or desktop mix."""

    def __init__(self, call, uid, audio, video):
        self.capture = Capture()
        self.stop = threading.Event()
        self.sockets = {}
        self.reader = None
        self.error = None
        try:
            for kind in ("video", "audio"):
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self.sockets[kind] = s
                s.bind(("127.0.0.1", 0))
                s.setblocking(False)
            call("rtc.preview.stop")
            result = call(
                "rtc.subscribe",
                uid=uid,
                audio=audio,
                video=video,
                preview=False,
                video_port=self.sockets["video"].getsockname()[1],
                audio_port=self.sockets["audio"].getsockname()[1],
            )
            if str(result.get("subscribed")) != uid:
                raise RuntimeError("unconfirmed peer")
            self.reader = threading.Thread(
                target=self.receive, args=(audio, video), daemon=True
            )
            self.reader.start()
        except Exception:
            self.close()
            raise

    def receive(self, audio, video):
        try:
            import av
            from aiortc.codecs.h264 import H264Decoder, h264_depayload
            from aiortc.codecs.opus import OpusDecoder
            from aiortc.jitterbuffer import JitterFrame
            from aiortc.rtp import RtpPacket

            pictures, voice = H264Decoder(), OpusDecoder()
            resample = av.AudioResampler(format="s16", layout="mono", rate=RATE)
            access = bytearray()
            previous = stamp = None
            while not self.stop.is_set():
                for s in select.select(list(self.sockets.values()), [], [], 0.1)[0]:
                    raw, addr = s.recvfrom(65536)
                    if addr[0] != "127.0.0.1" or len(raw) < 12 or 192 <= raw[1] <= 223:
                        continue
                    try:
                        packet = RtpPacket.parse(raw)
                        if s is self.sockets["audio"]:
                            if audio:
                                for f in voice.decode(
                                    JitterFrame(packet.payload, packet.timestamp)
                                ):
                                    f.pts = None
                                    for block in resample.resample(f):
                                        self.capture.audio(block.to_ndarray().tobytes())
                        elif video:
                            if (
                                stamp != packet.timestamp
                                or previous != packet.sequence_number
                            ):
                                access.clear()
                            stamp, previous = (
                                packet.timestamp,
                                (packet.sequence_number + 1) % 65536,
                            )
                            access.extend(h264_depayload(packet.payload))
                            if len(access) > 4 * 1024 * 1024:
                                access.clear()
                            if packet.marker and access:
                                for f in pictures.decode(
                                    JitterFrame(bytes(access), stamp)
                                ):
                                    self.capture.picture(f.to_image())
                                access.clear()
                    except (ValueError, av.error.FFmpegError):
                        access.clear()
        except Exception as e:  # noqa: BLE001 - report codec failures to the desk
            self.error = type(e).__name__

    def close(self):
        self.stop.set()
        if self.reader:
            self.reader.join(1)
        for s in self.sockets.values():
            s.close()


def active_round(info):
    if info is None:
        return False
    if info.get("event") in ("PK_BATTLE_PRE", "PK_BATTLE_START", "PK_BATTLE_END"):
        return info["event"] != "PK_BATTLE_END"
    if "pk_basic" in info:
        status = int(info["pk_basic"]["status"])
        matching = int((info.get("pk_match_info") or {}).get("match_status", 0))
        return status != 1401 and (status != 0 or matching != 0)
    return int(info["pk_status"]) not in (0, 1401)


def identity(value):
    v = str(value)
    if v.isascii() and v.isdecimal() and 0 < int(v) < 2**64:
        return str(int(v))
    raise ValueError("invalid peer")


def invitation(data, own, now):
    remaining = data.get("invitation_timeout")
    source = data.get("source")
    sid = data.get("biz_session_id")
    if (
        not isinstance(sid, str)
        or not 0 < len(sid) <= 256
        or type(remaining) is not int
        or not 0 < remaining <= 300
        or type(source) is not int
        or source not in (4, 7)
        or str(data.get("uid")) != own
    ):
        return None
    try:
        partner = identity(data.get("peer_uid") or data.get("initiator"))
    except ValueError:
        return None
    if partner == own:
        return None
    user = data.get("user_info") or {}
    return State(
        "incoming",
        (Peer(partner, user.get("uname") or user.get("name", "")),),
        sid,
        source,
        now + remaining,
    )


class Bilibilive:
    """Bind consent to the exact invitation/session. A POST is never evidence of JOIN."""

    def __init__(
        self, call, receiver=RtpReceiver, clock=time.monotonic, *, receive_video=False
    ):
        self.receive_video = receive_video
        self.call, self.receiver, self.clock = call, receiver, clock
        self.capture = self.media = self.tracks = None
        self.metrics = {}
        self.state = None
        self.next_panel = 0
        self.seen = set()
        self.pending = None
        self.until = 0
        self.closed = False
        self.owned = None
        self.last_round = False

    @classmethod
    def configured(cls, env):
        return cls(
            Sidecar(
                int(env.get("HER_PK_PORT", 18779)),
                env["BILIBILIVE_API_TOKEN"],
                env["HER_PK_UID"],
            ),
            receive_video=env.get("HER_PK_HEAR") == "video",
        )

    def _stop_media(self):
        if self.media:
            self.media.close()
            self.metrics["received"] = self.capture.stats()
        self.media = self.capture = self.tracks = None

    def _events(self, now):
        batch = self.call("danmaku.read", limit=100)
        if not batch.get("connected"):
            raise RuntimeError("PK events disconnected")
        for event in batch["events"]:
            cmd = event.get("cmd")
            data = event.get("data") or {}
            if cmd == "BILIBILIVE_PK_ERROR":
                raise RuntimeError("media service error")
            if cmd == "UNIVERSAL_INTERACT_INVITATION":
                item = invitation(data, self.call.uid, now)
                if item and item.sid not in self.seen:
                    self.seen.add(item.sid)
                    if self.state.phase == "idle":
                        self.state = item
            elif (
                self.state.sid
                and data.get("biz_session_id") == self.state.sid
                and (
                    cmd == "UNIVERSAL_INTERACT_LEAVE"
                    or (
                        cmd == "UNIVERSAL_INTERACT_OPERATION"
                        and self.state.phase in ("incoming", "outgoing")
                        and data.get("action") in (2, 3)
                    )
                )
            ):
                self._stop_media()
                self.state = State("idle")
                self.next_panel = 0
                self.pending = self.owned = None
                self.last_round = False

    def poll(self):
        if self.closed:
            return State("closed")
        now = self.clock()
        if self.state and self.state.phase == "closed":
            if now < self.next_panel:
                return self.state
            self.state = State("idle")
        if self.state is None:
            cfg = self.call("config.get")
            if cfg.get("auto_pk_media") is not True:
                raise ValueError(
                    "enable auto_pk_media on the dedicated local PK service"
                )
            self.call("danmaku.connect")
            self.state = State("idle")
        self._events(now)
        s = self.state
        if s.phase == "incoming" and now >= s.expires:
            self.state = s = State("idle")
        if s.phase == "idle" and now >= self.next_panel:
            peers = {}
            for candidate in self.call("pk.link.panel")["users"]:
                row = candidate["user"]
                uid = identity(row.get("uid"))
                if (
                    uid != self.call.uid
                    and not candidate.get("biz_session_id")
                    and not candidate.get("other_users_num")
                ):
                    peers[uid] = Peer(
                        uid,
                        row.get("uname") or row.get("name", ""),
                        candidate.get("title", ""),
                    )
                if len(peers) >= 8:
                    break
            self.state = s = State("idle", tuple(peers.values()))
            self.next_panel = now + 40
        status = self.call("pk.session")
        if status.get("last_error"):
            raise RuntimeError("PK session error")
        joined = status.get("interaction")
        if s.phase == "leaving":
            if joined:
                if joined.get("session_id") != s.sid or now >= self.until:
                    raise RuntimeError("disconnect not confirmed")
                return s
            self.state = State("closed")
            self.next_panel = now + 5
            return self.state
        if joined:
            if (
                not s.sid
                or self.owned != s.sid
                or s.sid != joined.get("session_id")
                or not joined.get("joined")
                or str(joined.get("uid")) != self.call.uid
                or joined.get("business") != "universal_multi_conn"
            ):
                self.owned = None
                raise RuntimeError("foreign session")
            peer = joined.get("peer")
            battle = active_round(status.get("round"))
            self.last_round = battle
            if peer and identity(peer["uid"]) != s.peers[0].uid:
                raise RuntimeError("unexpected participant")
            tracks = (
                (
                    peer.get("audio") is True,
                    self.receive_video and peer.get("video") is True,
                )
                if peer
                else (False, False)
            )
            if tracks != self.tracks:
                self._stop_media()
                if any(tracks):
                    self.media = self.receiver(self.call, s.peers[0].uid, *tracks)
                    self.capture = self.media.capture
                self.tracks = tracks
            if self.media and self.media.error:
                raise RuntimeError("PK receiver failed")
            if self.pending in ("start_pk", "end_pk"):
                if battle != (self.pending == "start_pk"):
                    if now >= self.until:
                        raise RuntimeError("unconfirmed round")
                    return s
                self.pending = None
            rid = str((status.get("round") or {}).get("pk_id", ""))
            self.state = State(
                "battle" if battle else "linked", s.peers, s.sid, round_id=rid
            )
        elif s.phase in ("linked", "battle"):
            self._stop_media()
            self.state = State("closed")
            self.next_panel = now + 5
            self.owned = None
            self.last_round = False
        elif s.phase in ("outgoing", "joining", "ending") and now >= self.until:
            raise RuntimeError("unconfirmed call")
        return self.state

    def act(self, state, action):
        if state != self.state or action not in state.choices(self.clock(), True):
            raise ValueError("stale PK action")
        call = self.call
        self.until = self.clock() + 40
        if action.startswith("invite:"):
            peer = state.peers[int(action.split(":")[1]) - 1]
            response = call("pk.link.connect", uid=peer.uid)
            sid = response.get("session_id")
            if (
                str(response.get("uid")) != peer.uid
                or not isinstance(sid, str)
                or not sid
            ):
                raise RuntimeError("unconfirmed invitation")
            self.owned = sid
            self.state = State("outgoing", (peer,), sid)
        elif action in ("accept", "reject"):
            call(
                "pk." + action,
                peer_uid=state.peers[0].uid,
                source=state.source,
                session_id=state.sid,
            )
            if action == "accept":
                self.owned = state.sid
                self.state = State("joining", state.peers, state.sid)
            else:
                self.state = State("idle")
                self.next_panel = 0
        elif action in ("cancel", "hangup"):
            self._leave()
        elif action in ("start_pk", "end_pk"):
            if action == "start_pk":
                call("pk.link.start", session_id=state.sid)
            else:
                call("pk.end")
            self.pending = action
            self.state = State("ending", state.peers, state.sid)

    def _leave(self):
        s = self.state
        if not self.owned or s.sid != self.owned:
            return
        self.owned = None
        self._stop_media()
        if s.phase == "outgoing":
            self.call("pk.link.cancel", uid=s.peers[0].uid)
        else:
            result = self.call(
                "pk.link.disconnect", session_id=s.sid, end_round=self.last_round
            )
            if result.get("status") != "quit_requested" or result.get("ok") is not True:
                raise RuntimeError("partial disconnect")
        self.state = State("leaving", s.peers, s.sid)
        self.pending = None
        self.last_round = False

    def close(self):
        if not self.closed:
            self.closed = True
            self._stop_media()
            self._leave()
