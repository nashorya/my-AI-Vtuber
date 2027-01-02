"""Local-only event relay, opt-in avatar intake and single-round drawing tickets."""

import base64
import http.client
import io
import json
import os
import re
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from her.live_program.audience import ANSWERS, public
from PIL import Image, ImageOps

MAX = 1_048_576


def normalize(raw):
    if len(raw) > MAX:
        raise ValueError("oversize")
    with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as im:
        if (
            min(im.size) < 16
            or max(im.size) > 2048
            or getattr(im, "is_animated", False)
        ):
            raise ValueError("invalid size or animation")
        img = ImageOps.exif_transpose(im).convert("RGBA")
        img.thumbnail((512, 512), Image.Resampling.LANCZOS)
        out = Image.new("RGB", img.size, "white")
        out.paste(img, mask=img.getchannel("A"))
        return out


def jpeg(image):
    buf = io.BytesIO()
    image.convert("RGB").save(buf, "JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def avatar(uid, face, token, connection=http.client.HTTPConnection):
    # Use only the configured local service. Never fetch a URL supplied in chat.
    if not re.fullmatch("[1-9][0-9]{0,19}", uid) or not token:
        raise ValueError("unverified account")
    query = {"uid": uid}
    if face:
        uri = urlsplit(face)
        if (
            uri.scheme == "https"
            and re.fullmatch(r"i[0-9]+\.hdslb\.com", uri.netloc)
            and re.fullmatch(
                r"/bfs/face/[a-zA-Z0-9_-]+\.(?:jpg|png|webp)(?:@[a-zA-Z0-9_.-]+)?",
                uri.path,
            )
            and not uri.query
            and not uri.fragment
        ):
            query["face"] = face
    conn = connection("127.0.0.1", 12450, timeout=4)
    try:
        conn.request(
            "GET",
            "/api/avatar_url?" + urlencode(query),
            headers={"x-openblive-token": token},
        )
        r = conn.getresponse()
        if r.status != 200:
            raise ValueError("avatar unavailable")
        payload = json.loads(r.read(MAX * 2))
        header, encoded = payload["avatarUrl"].split(",", 1)
        if header not in (
            "data:image/jpeg;base64",
            "data:image/jpg;base64",
            "data:image/png;base64",
            "data:image/webp;base64",
        ):
            raise ValueError("default or unsupported avatar")
        return normalize(base64.b64decode(encoded, validate=True))
    finally:
        conn.close()


class Signups:
    """Require an explicit first-person opt-in and a trusted identity, separate sources."""

    def __init__(self):
        self.rows = {}
        self.current = None
        self.image = None
        self.intent = None
        self.version = 0

    def enroll(self, uid, name, style, face, now):
        if uid in self.rows or not uid or not public(name, 14) or len(self.rows) >= 30:
            return False
        self.rows[uid] = (name, style, face, now + 180)
        return True

    def withdraw(self, uid):
        if not uid or uid not in self.rows:
            return False
        del self.rows[uid]
        if self.current == uid:
            self.current = self.image = self.intent = None
            self.version += 1
        return True

    def expire(self, now):
        for uid, (_, _, _, until) in list(self.rows.items()):
            if now >= until:
                self.withdraw(uid)

    def start(self, fetch, choose):
        if self.rows and not self.current:
            self.current = choose(self.rows)
            self.version += 1
            name, style, face, _ = self.rows[self.current]
            self.intent = fetch(self.current, face)

    def poll(self):
        if self.intent and self.intent.done():
            try:
                self.image = self.intent.result()
                if not isinstance(self.image, Image.Image):
                    raise ValueError("no picture")
            except Exception:
                self.withdraw(self.current)
                return "头像不可用"
            self.intent = None
            return "已到预览"
        return ""


def relay_environment():
    return {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in (
            "PATH",
            "DOTNET_ROOT",
            "SYSTEMROOT",
            "HOME",
            "HER_OPENBLIVE_TOKEN",
            "HER_ROOM",
            "TEMP",
            "TMP",
            "USERPROFILE",
            "LOCALAPPDATA",
            "APPDATA",
        )
    }


def check_events(exe):
    """Probe only session.get. Validate the current room and require an active listener."""
    result = subprocess.run(
        [str(exe), "events-check"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        env=relay_environment(),
        timeout=13,
    )
    if result.returncode or result.stdout.strip() != b"EVENTS_READY":
        raise RuntimeError("OpenBLive listener not ready for this room")


def relay(exe, inbox, stop):
    """Read-only Rehearsal events pipe. On reconnect discard history and recheck room."""
    delay = 1
    env = relay_environment()
    while not stop.is_set():
        proc = subprocess.Popen(
            [str(exe), "events"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            env=env,
        )

        def close(child):
            while child.poll() is None:
                if stop.wait(0.2):
                    child.terminate()
                    return

        threading.Thread(target=close, args=(proc,), daemon=True).start()
        try:
            for row in proc.stdout:
                if stop.is_set():
                    break
                if len(row) > 16384:
                    continue
                try:
                    obj = json.loads(row)
                    if not all(
                        type(obj.get(k)) is str
                        for k in ["text", "mid", "uid", "face", "sender"]
                    ):
                        continue
                    obj["source"] = "openblive"
                    obj["received"] = time.monotonic()
                    inbox.put(obj)
                    delay = 1
                except (ValueError, AttributeError):
                    continue
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait()
        if not stop.is_set():
            inbox.put({"disconnect": True})
        stop.wait(delay)
        delay = min(15, delay * 2)


class Drawer:
    """The ticket lives in the fragment, never in HTTP access logs. Loopback only."""

    def __init__(self):
        self.current = None
        self.lock = threading.Lock()
        self.now = 0.0
        holder = self
        page = Path(__file__).with_name("draw.html").read_bytes()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body, mime="application/json"):
                self.send_response(status)
                self.send_header("Content-Type", mime + "; charset=UTF-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/":
                    self.reply(200, page, "text/html")
                else:
                    self.reply(404, b"{}")

            def do_POST(self):
                try:
                    self.connection.settimeout(2)
                    length = int(self.headers["Content-Length"])
                    if (
                        self.path != "/draw"
                        or not 1 <= length <= 16384
                        or self.headers.get("Origin") != holder.origin
                    ):
                        raise ValueError("invalid request")
                    body = json.loads(self.rfile.read(length))
                    with holder.lock:
                        slot = holder.current
                        if not slot or not slot.valid(body["ticket"], holder.now):
                            raise ValueError("closed")
                        if "batch" in body:
                            slot.submit(
                                body["ticket"], holder.now, body["batch"], body["rev"]
                            )
                        result = dict(
                            subject=ANSWERS[slot.subject][0],
                            rev=slot.draft.rev,
                            lines=slot.draft.lines,
                            status=slot.status,
                        )
                    self.reply(200, json.dumps(result).encode())
                except (KeyError, ValueError, TypeError, AttributeError):
                    self.reply(409, b"{}")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
