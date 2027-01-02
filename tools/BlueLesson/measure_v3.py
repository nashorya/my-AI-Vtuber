"""Motion measurements for missed details. These have no role in selecting takes."""

import threading
from pathlib import Path
import cv2
import numpy as np
from blue_mesh import Geometry, facial_response, deform, oscillation, render_pose
from idle_v3 import active_model, compose, DIGEST
from perform import channels, W, H, FPS, interpolate, compile_plan

lock = threading.Lock()


def lip_pixels(frame, x, y, scale):
    """Width, height and rise of the visible corners. Omit occluded or ambiguous samples."""
    x, y = round(float(x)), round(float(y))
    w, h = int(scale * 0.017), int(scale * 0.013)
    if y < h or x < w or x + w >= W or y + h >= H:
        return None
    patch = frame[y - h : y + h, x - w : x + w]
    green = patch[:, :, 1]
    red = patch[:, :, 2]
    iy, ix = np.where((green < 172) & (red > green))
    if (
        ix.size < 12
        or ix.min() == 0
        or ix.max() == w * 2 - 1
        or iy.min() == 0
        or iy.max() == h * 2 - 1
    ):
        return None
    width = int(np.ptp(ix)) + 1
    height = int(np.ptp(iy)) + 1
    edge = iy[(ix <= ix.min() + 2) | (ix >= ix.max() - 2)]
    mid = iy[np.abs(ix - (ix.min() + ix.max()) * 0.5) < width * 0.17]
    return (width, height, None if not mid.size else round(float(mid.mean() - edge.mean()), 1))


def measurements(take):
    if not take["extensions"]:
        return None
    with lock:
        return sample_clip(take)


def sample_clip(r):
    path = Path(r["video"])
    sec = r["seconds"]
    k = r["intensity"]
    track = compile_plan({str(k): r["plan"]}, [k], r["hold"], sec)[0]
    g = Geometry("Ready/Blue-R15-HD.moc3")
    model = active_model("Ready", DIGEST)
    scale, offset = {"upper": (3.02, -1.48), "close": (3.94, -2.27)}[r["framing"]]
    cap = cv2.VideoCapture(str(path))
    output = []
    try:
        for i in range(sec * FPS):
            assert cap.grab()
            if i % 12 and i != sec * FPS - 1:
                continue
            ok, frame = cap.retrieve()
            assert ok
            pos = interpolate(track, i * sec * 1000 / (sec * FPS - 1))
            pose = compose(pos, model, r["idle_start"] + i / FPS, channels)
            pose = render_pose(pose, r["mesh_revision"])
            meshes = deform(g.pose(pose), facial_response(oscillation(pose, i / FPS)), i / FPS)
            sizing = scale * (1 + pose["Approach"]) * W
            xy = np.array(
                [
                    W * (1 + pose["PositionX"]) * 0.5,
                    H * (1 - offset + 0.63 * scale * pose["Approach"] - pose["PositionY"]) * 0.5,
                ]
            )

            def screen(p):
                return xy + p * np.array([sizing, -sizing])

            left, right = [meshes["Eyewhite" + s].mean(0) for s in "LR"]
            axis = left - right
            axis /= np.linalg.norm(axis)
            eye = screen((left + right) * 0.5)
            iris_relative = (
                sum(
                    float((meshes["Irides" + s].mean(0) - meshes["Eyewhite" + s].mean(0)) @ axis)
                    for s in "LR"
                )
                * sizing
                * 0.5
            )
            eye_offset = (
                round(iris_relative, 1) if min(pose["EyeLOpen"], pose["EyeROpen"]) > 0.61 else None
            )
            mouth = screen(meshes["MouthClose"].mean(0))
            output.append(
                [round(float(v)) for v in eye] + [eye_offset, lip_pixels(frame, *mouth, sizing)]
            )
        return output
    finally:
        cap.release()


LEGEND = """为方便你看清小动作，trace若有是按原速每半秒及片尾的定位参考。每行是[眼部中心横坐标,纵坐标,虹膜相对眼眶横向偏移,[唇线宽,高,嘴角比中间高几像素]]。坐标右下为正。前3项从本次实际渲染网格测算，包含头部与视线移动，闭眼时虹膜会被遮住。最后一组从视频原像素估计，受倾斜、张嘴与压缩干扰。null表示无法稳定测量。数字只帮助定位，用肉眼和原片决定实际读到的情感，不能用数字替代观感或推断没看到的动作。"""
