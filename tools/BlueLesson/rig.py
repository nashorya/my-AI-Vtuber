"""Direct Cubism channels. No emotion lookup or motion assets."""
import math
import subprocess
from pathlib import Path

WIDTH, HEIGHT, FPS = 480, 512, 30
# Use the vendor limits, capped for face framing during calibration.
BOUNDS = {
    "AngleX": (-35, 35), "AngleY": (-28, 28), "AngleZ": (-26, 26),
    "EyeLOpen": (0, 1), "EyeROpen": (0, 1),
    "EyeBallX": (-1, 1), "EyeBallY": (-1, 1), "EyeBallForm": (-1, 1),
    "BrowLY": (-1, 1), "BrowRY": (-1, 1), "Cheek": (0, 1),
    "MouthForm": (-1, 1), "MouthOpenY": (0, 1),
    "BodyAngleX": (-10, 10), "BodyAngleY": (-10, 10), "BodyAngleZ": (-10, 10),
}
REST = {k: int(k in ("EyeLOpen", "EyeROpen")) for k in BOUNDS}


def number(x, lo, hi):
    return type(x) in (float, int) and math.isfinite(x) and lo <= x <= hi


def compile_frames(plan):
    if not isinstance(plan, dict) or not isinstance(plan.get("emotion"), str) or not plan["emotion"].strip():
        raise ValueError("missing emotion")
    if not number(plan.get("intensity"), 1, 100):
        raise ValueError("intensity must be 1..100")
    duration = plan.get("duration_ms", 3000)
    if type(duration) is not int or duration not in (3000, 7000):
        raise ValueError("unsupported duration")
    keys = plan.get("keys")
    if not isinstance(keys, list) or not 3 <= len(keys) <= 10:
        raise ValueError("need 3..10 keyframes")
    frames = [(0, REST)]
    for key in keys:
        if not isinstance(key, dict) or len(key) < 2 or type(key.get("ms")) is not int:
            raise ValueError("each keyframe needs ms and parameters")
        if not frames[-1][0] + 80 <= key["ms"] <= duration - 200:
            raise ValueError("each keyframe must advance 80ms or more, leave at least 200ms to return")
        pose = frames[-1][1].copy()
        for name, value in key.items():
            if name == "ms":
                continue
            if name not in BOUNDS or not number(value, *BOUNDS[name]):
                raise ValueError(f"invalid {name}={value}, bounds {BOUNDS.get(name)}")
            pose[name] = value
        frames.append((key["ms"], pose))
    if all(f == REST for _, f in frames):
        raise ValueError("no movement")
    return frames + [(duration, REST)]


def sample(frames, ms):
    for (a, start), (b, end) in zip(frames, frames[1:]):
        if a <= ms <= b:
            u = (ms - a) / (b - a)
            w = u*u*(3-2*u)
            return {k: round(start[k] + w*(end[k]-start[k]), 5) for k in REST}
    raise ValueError("time outside clip")


class Rig:
    def __init__(self, model_path):
        import pygame as pg
        import live2d as l
        pg.init()
        pg.display.set_mode((WIDTH, HEIGHT), pg.OPENGL | pg.DOUBLEBUF)
        l.init()
        l.glInit()
        l.enableLog(False)
        m = self.model = l.Model()
        m.LoadModelJson(str(Path(model_path).resolve()))
        m.Resize(WIDTH, HEIGHT)
        m.SetScale(2.35)
        m.SetOffset(0, -1.08)
        m.SetAutoBlink(False)
        for name, (lo, hi) in BOUNDS.items():
            k = 'Param' + name
            if (k not in m.GetParamIds() or lo < m.GetParamMinById(k)
                    or hi > m.GetParamMaxById(k) or REST[name] != m.GetParamDefaultById(k)):
                raise ValueError(f"Blue rig mismatch: {k}")

    def draw(self, pose):
        import pygame as pg
        import live2d as l
        from OpenGL.GL import glReadPixels, GL_RGBA, GL_UNSIGNED_BYTE
        from PIL import Image
        m = self.model
        pg.event.pump()
        m.Update(1 / FPS)
        for k, v in pose.items():
            m.SetParamById('Param'+k, v)
            if abs(m.GetParamValueById('Param'+k) - v) > .001:
                raise ValueError(f"readback failed: {k}")
        l.clearBuffer(.86, .91, .97, 1)
        m.Draw()
        data = glReadPixels(0, 0, WIDTH, HEIGHT, GL_RGBA, GL_UNSIGNED_BYTE)
        return Image.frombytes("RGBA", (WIDTH, HEIGHT), data).transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB')

    def render(self, plan, out):
        frames = compile_frames(plan)
        cmd = ['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s',f'{WIDTH}x{HEIGHT}',
               '-r',str(FPS),'-i','-','-an','-c:v','libx264','-crf','16','-pix_fmt','yuv420p',
               '-movflags','+faststart',str(out)]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
            for _ in range(12):
                self.draw(REST)
            for i in range(frames[-1][0] * FPS // 1000):
                proc.stdin.write(self.draw(sample(frames, i*1000/FPS)).tobytes())
        if proc.returncode:
            raise RuntimeError("render failed")
