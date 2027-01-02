"""Local-only, callable five-tier browser source for the independent live stage."""

import argparse
import base64
import io
import json
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

TIERS = ("夯", "顶级", "人上人", "NPC", "拉完了")
MAX_CARDS = 40
MAX_INPUT = 1_500_000


def thumbnail(image):
    """Take only decoded pixels, never a profile URL, filename or metadata."""
    from PIL import Image, ImageOps

    if (
        not isinstance(image, Image.Image)
        or not 1 <= min(image.size) <= max(image.size) <= 4096
    ):
        raise ValueError("image dimensions")
    if getattr(image, "is_animated", False):
        raise ValueError("still pictures only")
    pic = ImageOps.exif_transpose(image).convert("RGBA")
    pic.thumbnail((256, 256), Image.Resampling.LANCZOS)
    pic.info.clear()
    buf = io.BytesIO()
    pic.save(buf, format="WEBP", quality=91, method=3)
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def decode_image(data):
    from PIL import Image

    if not isinstance(data, str) or len(data) > MAX_INPUT:
        raise ValueError("image size")
    if data.startswith("data:"):
        header, _, data = data.partition(",")
        if header not in {
            "data:image/" + f + ";base64" for f in ("jpeg", "webp", "png")
        }:
            raise ValueError("image format")
    raw = base64.b64decode(data, validate=True)
    with Image.open(io.BytesIO(raw), formats=("JPEG", "WEBP", "PNG")) as img:
        return thumbnail(img)


class TierBoard:
    """The live host only supplies a tier. The stage owns consent, images and revocation."""

    def __init__(self, *, stage=False):
        self.stage = stage
        self.lock = threading.RLock()
        self.active = not stage
        self.paused = False
        self.hidden = False
        self.cards = {}
        self.owners = {}
        self.revision = secrets.token_hex(8)

    def changed(self):
        self.revision = secrets.token_hex(8)

    def snapshot(self, *, private=False):
        with self.lock:
            visible = self.active and not self.paused and not self.hidden
            return {
                "rev": self.revision,
                "visible": visible,
                "stage": self.stage,
                "items": list(self.cards.values()) if visible or private else [],
            }

    def enter(self, active):
        with self.lock:
            self.cards.clear()
            self.owners.clear()
            self.active = active
            self.paused = False
            self.changed()

    def suspend(self, paused):
        with self.lock:
            if self.paused != paused:
                self.paused = paused
                self.changed()

    def withdraw(self, uid):
        with self.lock:
            key = self.owners.pop(uid, None)
            if key is not None:
                self.cards.pop(key, None)
                self.changed()

    def _place(self, tier, image, key=None):
        if tier not in TIERS:
            raise ValueError("tier")
        if key is None:
            if len(self.cards) >= MAX_CARDS:
                raise ValueError("full")
            key = secrets.token_urlsafe(12)
        self.cards[key] = {"id": key, "tier": tier, "image": image}
        self.changed()
        return key

    def rank_avatar(self, uid, image, tier):
        with self.lock:
            if not self.stage or not self.active or self.paused or not uid:
                raise ValueError("unavailable")
            key = self._place(tier, thumbnail(image), self.owners.get(uid))
            self.owners[uid] = key
            return key

    def call(self, action, *, tier=None, image=None, id=None):
        """Manual command surface. Live signups can only enter via rank_avatar."""
        if action == "rank":
            if self.stage or id is not None or tier not in TIERS:
                raise ValueError("rank")
            picture = decode_image(image)
        with self.lock:
            if action == "rank":
                return self._place(tier, picture)
            if action in ("move", "remove"):
                if not isinstance(id, str) or id not in self.cards:
                    raise ValueError("missing item")
                if action == "move":
                    return self._place(tier, self.cards[id]["image"], id)
                del self.cards[id]
                self.owners = {k: v for k, v in self.owners.items() if v != id}
            elif action == "clear":
                self.owners.clear()
                self.cards.clear()
            elif action in ("show", "hide"):
                self.hidden = action == "hide"
            else:
                raise ValueError("unknown action")
            self.changed()


class TierServer:
    """Single local browser source. Never publish a listener to the LAN."""

    def __init__(self, port=17653, *, stage=False):
        self.board = TierBoard(stage=stage)
        page = Path(__file__).with_name("tier_screen.html").read_bytes()
        page = page.replace(
            b'<html lang="zh-CN">', b'<html lang="zh-CN" data-tier-service>', 1
        )
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def setup(self):
                super().setup()
                self.connection.settimeout(3)

            def allowed(self):
                return (
                    self.headers.get("Host") == owner.address
                    and self.headers.get("Origin", owner.origin) == owner.origin
                    and self.headers.get("Sec-Fetch-Site", "none")
                    in ("none", "same-origin")
                )

            def send(self, status, body=b"", kind="application/json"):
                if not isinstance(body, bytes):
                    body = json.dumps(
                        body, ensure_ascii=False, separators=(",", ":")
                    ).encode()
                self.send_response(status)
                self.send_header("Content-Type", kind + "; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'none'; img-src data: blob:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
                )
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_GET(self):
                if not self.allowed():
                    return self.send(403)
                path = urlsplit(self.path).path
                if path in ("/", "/board", "/control"):
                    return self.send(200, page, "text/html")
                if path in ("/state", "/private"):
                    private = path == "/private"
                    if private and self.headers.get("X-Tier-Control") != "1":
                        return self.send(403)
                    state = owner.board.snapshot(private=private)
                    if self.headers.get("X-Tier-Revision") == state["rev"]:
                        return self.send(204)
                    return self.send(200, state)
                return self.send(404)

            def do_POST(self):
                if not self.allowed() or self.headers.get("X-Tier-Control") != "1":
                    return self.send(403)
                if self.path != "/call":
                    return self.send(404)
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if (
                        not 0 < size <= MAX_INPUT
                        or self.headers.get_content_type() != "application/json"
                    ):
                        raise ValueError("size or format")
                    request = json.loads(self.rfile.read(size))
                    if not isinstance(request, dict):
                        raise TypeError("command")
                    key = owner.board.call(**request)
                    self.send(200, {"ok": True, "id": key})
                except (ValueError, TypeError, OSError, RecursionError, OverflowError):
                    self.send(400, {"ok": False})

        self.http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.address = "127.0.0.1:" + str(self.http.server_port)
        self.origin = "http://" + self.address
        self.thread = threading.Thread(
            target=self.http.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True
        )

    def __enter__(self):
        self.thread.start()
        print("OBS", self.origin + "/board", flush=True)
        print("控制页", self.origin + "/control", flush=True)
        return self

    def __exit__(self, *_):
        self.board.enter(False)
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=17653)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    try:
        from PIL import Image as _Image  # noqa: F401
    except ImportError:
        parser.error("Pillow is required. Run python -m pip install Pillow")
    with TierServer(args.port) as server:
        if args.open:
            webbrowser.open(server.origin + "/control")
        try:
            server.thread.join()
        except KeyboardInterrupt:
            pass
