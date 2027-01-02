"""Timestamped pose mixer for V3. Coordinates are avatar-local, never reflected."""

import itertools
import math
from pathlib import Path

from blue_mesh import MESH_REVISION, render_pose
from idle_v3 import DIGEST, EYES, active_model, compose, sample
from study import channels, controls

from performer import LAYOUTS, checked_track

REST = {k: s[2] for k, s in controls.items()}
IDLE_OFFSET = 1.1


def clip(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def smooth(t):
    u = clip(t)
    return u * u * (3 - 2 * u)


def gaze_at(keys, progress):
    """Read a gaze without committing any of its facial or body channels."""
    goal, row = "rest", {}
    for kf in keys:
        if kf["t"] > progress * 100:
            break
        if goal != kf["look"]:
            row.pop("u", None)
            row.pop("v", None)
        goal = kf["look"]
        row.update(kf)
    return goal, row


def interp(track, t):
    for (a, p), (b, q) in itertools.pairwise(track):
        if t < b:
            k = smooth((t - a) / (b - a))
            return {name: v + (q[name] - v) * k for name, v in p.items()}
    return track[-1][1].copy()


def collect(rows, field, factor, start):
    pose = start.copy()
    frames = [(0, pose)]
    for raw in rows:
        at = raw[field] * factor
        if not math.isfinite(at) or at < frames[-1][0]:
            raise ValueError("timestamps")
        pose = pose.copy()
        for key, value in raw.items():
            if key in pose:
                pose[key] = value
        if at == 0:
            frames.clear()
        frames.append((at, pose))
    return frames


def rect(mode, name):
    key = {
        "chat": "弹幕区",
        "gift": "礼物界面",
        "avatar": "虚拟形象",
        "pen": "桌面",
        "banner": "滚动横幅",
    }[name]
    for a in LAYOUTS[mode]["areas"]:
        if a["name"].split("（")[0] == key:
            return tuple(
                round(a[q] * s)
                for q, s in zip(("x", "y", "width", "height"), (1600, 900, 1600, 900))
            )
    raise ValueError(f"{mode} has no {name}")


def anchor(mode, goal, point):
    if goal == "rest":
        return 0, 0
    x, y, w, h = rect(mode, goal)
    u, v = point
    tx = x + w * clip(u)
    ty = y + h * clip(v)
    # The drawing inset is at bottom right. Preserve sight-lines to the paper
    # to its left, even if the nib is near the right edge of the desktop.
    if mode == "desktop" and goal == "chat":
        return clip((tx - 800) / 660, -1, 1), clip((750 - ty) / 680, 0.18, 0.7)
    if mode == "desktop" and goal == "pen":
        return clip((tx - 1440) / 1080, -1, -0.15), clip((710 - ty) / 840, -0.4, 0.62)
    return clip((tx - 800) / 660, -1, 1), clip((450 - ty) / 490, -0.8, 0.8)


class Rig:
    def __init__(self, mode, ready, library, *, revision=MESH_REVISION):
        self.mode = mode
        self.revision = revision
        self.idle = active_model(ready, DIGEST)
        self.library = library
        self.samples = {}
        self.last = REST.copy()
        self.steps = []
        self.glance_track = None
        self.follow = [0.0, 0.0, 0.0, 0.0]
        self.time = None

    def idle_blink(self, t):
        """Check only the natural track, never force a deliberate wink to end."""
        state = sample(self.idle, t + IDLE_OFFSET)
        return any(state.get(key, 1) < 0.9 for key in EYES)

    def cue(self, at, duration, keys, take=None, weight=0.0):
        checked_track(keys, self.mode)
        if duration <= 0 or not 0 <= weight <= 1:
            raise ValueError("invalid duration or strength")
        if take and take not in self.samples:
            a = self.library[take]
            if a["idle_sha256"] != DIGEST:
                raise ValueError("wrong avatar")
            self.samples[take] = collect(
                a["plan"]["keys"], "ms", 1 / a["duration_ms"], REST
            )
        self.steps = keys
        self.glance_track = None
        self.at, self.duration = at, duration
        self.take, self.weight = take, weight
        self.base = self.last.copy()
        self.param = collect(keys, "t", 0.01, REST)
        self.written = set().union(*(k.keys() for k in keys)) & set(REST)

    def glance(self, at, duration, keys):
        """Let the actor glance at a new event without cancelling the current take."""
        checked_track(keys, self.mode)
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("invalid glance duration")
        self.glance_track = at, duration, keys

    def pose(self, t, level, targets):
        dt = min(0.125, 1 / 24 if self.time is None else max(0, t - self.time))
        self.time = t
        pose = REST.copy()
        aim = "rest"
        row = {}
        if self.steps:
            progress = clip((t - self.at) / self.duration)
            if self.take and self.weight > 0:
                prior = interp(self.samples[self.take], progress)
                # Eyelid openings are absolute, not expression intensities.
                # Live keys below can still override each eye independently.
                for key, value in prior.items():
                    rest = REST[key]
                    if key in EYES and self.revision >= 7:
                        pose[key] = value
                    else:
                        pose[key] = rest + (value - rest) * self.weight
            layer = interp(self.param, progress)
            for k in self.written:
                pose[k] = layer[k]
            # Blend from the actual preceding muscular state on interruption.
            blend = smooth((t - self.at) / 0.26)
            pose = {
                k: self.base[k] + blend * (v - self.base[k]) for k, v in pose.items()
            }
            aim, row = gaze_at(self.steps, progress)
        if self.glance_track:
            start, length, keys = self.glance_track
            if start <= t < start + length:
                aim, row = gaze_at(keys, (t - start) / length)
            elif t >= start + length:
                self.glance_track = None
        self.last = pose.copy()
        uv = targets.get(aim, (0.5, 0.5))
        dx, dy = anchor(self.mode, aim, (row.get("u", uv[0]), row.get("v", uv[1])))
        for i, coord in enumerate([dx, dy, dx, dy]):
            speed = 0.056 if i < 2 else 0.235
            strength = row.get("eyes", 0.90) if i < 2 else row.get("head", 0.8)
            self.follow[i] += (coord * strength - self.follow[i]) * (
                1 - math.exp(-dt / speed)
            )
        ex, ey, hx, hy = self.follow
        for name, offset in {
            "EyeBallX": ex * 0.92,
            "EyeBallY": ey * 0.8,
            "LookX": ex * 0.52,
            "LookY": ey * 0.32,
            "AngleX": hx * 18,
            "AngleY": hy * 9,
            "Turn": hx * 0.97,
            "Nod": hy * 0.45,
            "BodyAngleX": hx * 7,
            "PositionX": hx * 0.038,
        }.items():
            pose[name] = (
                pose[name]
                * (
                    1 - 0.78 * abs(hx if name in ("AngleX", "Turn") else ex)
                    if name in ("EyeBallX", "Turn", "AngleX")
                    else 1
                )
                + offset
            )
        pose["HairFront"] += 0.74 * (ex - hx)
        pose["AhogeSwing"] += 0.8 * (hx - ex)
        pose["BowSwing"] += 0.55 * (ex - hx)
        pose["HairBack"] += 0.35 * (hx - ex)
        if level is not None:
            pose["MouthOpenY"] = min(
                0.79, 0.74 * clip(level) + 0.055 * pose["MouthOpenY"]
            )
            pose["LipTuck"] *= 1 - clip(level * 2)
            pose["Press"] *= 1 - clip(level * 2)
        for k in pose:
            pose[k] = clip(pose[k], *controls[k][:2])
        pose = compose(pose, self.idle, t + IDLE_OFFSET, channels)
        return render_pose(pose, self.revision), aim


class Blue:
    def __init__(self, ready, *, monitor=False):
        import hashlib

        import pygame as pg
        from blue_mesh import BlueGL, core_path
        from OpenGL import GL

        root = Path(ready)
        if (
            hashlib.sha256((root / "Blue-R15-HD.moc3").read_bytes()).hexdigest()
            != "f124685e26dbbfc87dd258869230da5334dc6f62a73d7349748818020e7413be"
        ):
            raise ValueError("Blue rig mismatch")
        self.pg = pg
        self.backend = None
        self.closed = False
        self.gl = GL
        if monitor:
            pg.mixer.pre_init(24000, -16, 1, 512, allowedchanges=0)
        try:
            pg.init()
            if monitor and pg.mixer.get_init() != (24000, -16, 1):
                raise RuntimeError("monitor needs a 24 kHz mono playback device")
            pg.display.gl_set_attribute(pg.GL_STENCIL_SIZE, 8)
            pg.display.set_mode(
                (1600 if monitor else 960, 900), pg.OPENGL | pg.DOUBLEBUF
            )
            if core_path() is None:
                import live2d

                live2d.init()
                live2d.glInit()
                self.backend = live2d
                live2d.enableLog(False)
            self.glmodel = BlueGL(str(ready))
        except BaseException:
            self.close()
            raise

    def close(self):
        """Release the backend before pygame destroys its OpenGL context."""
        if self.closed:
            return
        self.closed = True
        self.glmodel = None
        try:
            if self.backend is not None:
                self.backend.glRelease()
                self.backend.dispose()
        finally:
            self.pg.quit()

    def show(self, frame, signal=None):
        """Preview the exact composited frame going to the local recording."""
        pg, gl = self.pg, self.gl
        gl.glViewport(0, 0, *frame.size)
        gl.glDisable(gl.GL_BLEND)
        gl.glDisable(gl.GL_STENCIL_TEST)
        gl.glWindowPos2i(0, 0)
        gl.glDrawPixels(
            *frame.size,
            gl.GL_RGB,
            gl.GL_UNSIGNED_BYTE,
            frame.tobytes("raw", "RGB", 0, -1),
        )
        pg.display.flip()
        if signal is not None:
            channel = pg.mixer.Channel(0)
            sound = pg.mixer.Sound(buffer=(signal * 32767).astype("<i2").tobytes())
            if channel.get_busy():
                channel.queue(sound)
            else:
                channel.play(sound)

    def paint(self, background, pose, t):
        from PIL import Image

        gl = self.gl
        w, h = background.size
        self.pg.event.pump()
        gl.glViewport(0, 0, w, h)
        gl.glDisable(gl.GL_BLEND)
        gl.glDisable(gl.GL_STENCIL_TEST)
        gl.glPixelStorei(gl.GL_UNPACK_ALIGNMENT, 1)
        gl.glPixelStorei(gl.GL_PACK_ALIGNMENT, 1)
        gl.glWindowPos2i(0, 0)
        gl.glDrawPixels(
            w,
            h,
            gl.GL_RGB,
            gl.GL_UNSIGNED_BYTE,
            background.tobytes("raw", "RGB", 0, -1),
        )
        self.glmodel.draw(pose, 2.49, -1.67, w, h, t)
        raw = gl.glReadPixels(0, 0, w, h, gl.GL_RGB, gl.GL_UNSIGNED_BYTE)
        return Image.frombytes("RGB", (w, h), raw, "raw", "RGB", 0, -1)
