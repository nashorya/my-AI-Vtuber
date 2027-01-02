"""Blue V3 revision 9 -> WebGL. Cubism stays with its native owner.

Topology and texture are immutable. A live packet contains absolute positions,
so a slow consumer may drop any packet. Only the offline archive uses deltas.
"""

import math

import blue_mesh as blue
import numpy as np


class Accents:
    """Collect the existing eyelid shade, lip ribbon and tear strips unchanged."""

    GL_TRIANGLE_STRIP, GL_TRIANGLE_FAN, GL_TEXTURE_2D = 5, 6, 3553

    def __init__(self):
        self.vertices = []
        self.parts = []
        self.color = (1, 1, 1, 1)

    def glEnable(self, _):
        pass

    glDisable = glEnable

    def glColor4f(self, *rgba):
        self.color = rgba

    def glBegin(self, mode):
        self.mode = mode
        self.start = len(self.vertices)

    def glVertex2f(self, x, y):
        self.vertices.append((x, y, *self.color))

    def glEnd(self):
        self.parts.append([self.mode, self.start, len(self.vertices) - self.start])


class WebMesh:
    def __init__(self, ready):
        self.q = q = blue.Geometry(ready / "Blue-R15-HD.moc3")
        if not np.all(q.flags == 4) or any(mask.size > 1 for mask in q.masks):
            raise ValueError("Expected the single-atlas Blue V3 rig")
        self.topology = []
        indices = []
        start = first = 0
        for i, (xy, tri) in enumerate(zip(q.points, q.indices)):
            self.topology.append([first, tri.size, start, len(xy)])
            indices.append(tri.flatten().astype(np.int32) + start)
            first += tri.size
            start += len(xy)
        if start > 65535:
            raise ValueError("WebGL index overflow")
        self.indices = np.concatenate(indices).astype("<u2")
        self.uv = np.concatenate(q.uv).astype("<f4")
        self.closed = q.names.index("MouthClose")
        self.brows = [q.names.index("Eyebrow" + s) for s in "LR"]
        self.is_face = [q.part_names[i] == "PartFace" for i in q.parts]

    def packet(self, pose, t):
        q = self.q
        if pose.get("_revision") != 9:
            raise ValueError("Expected version 9 final pose")
        native = q.pose(pose)
        pose = blue.facial_response(blue.oscillation(pose, t))
        points = blue.deform(native, pose, t)
        xy = np.concatenate([points[name] for name in q.names])
        if not np.all(np.isfinite(xy)) or np.max(np.abs(xy)) >= 1:
            raise ValueError("Vertex outside Blue V3 bounds")
        # 1/32767 model units, <0.06 output pixels of rounding per axis.
        pos = np.rint(xy * 32767).astype("<i2")
        extra = Accents()
        layers = []
        skin = [pose.get("Face" + c, 1) for c in ("Red", "Green", "Blue")]
        tint = 1.0 - pose.get("BrowThick", 0) * 0.34
        for index in q.order.argsort():
            i = int(index)
            name = q.names[i]
            first = len(extra.parts)
            if name == "EyewhiteL":
                blue.orbital_shade(extra, points, pose)
            elif name == "FrontHair3":
                blue.pressed_lip(extra, points, pose, q.opa[self.closed])
                blue.moisture(extra, points, pose)
            if len(extra.parts) > first:
                layers.append(["accent", extra.parts[first:]])
            alpha = float(q.opa[i])
            if name == "FrontHair2":
                alpha *= 1 - np.clip((pose.get("TuftFold", 0) - 0.4) / 0.54, 0, 1)
            elif name == "MouthClose":
                alpha *= 1 - blue.lip_weight(pose)
            if alpha < 0.0001:
                continue
            rgb = skin if self.is_face[i] else (1, 1, 1)
            if name == "Neck":
                rgb = [1 + (c - 1) * pose.get("NeckMatch", 0) for c in skin]
            if name.startswith("Irides"):
                rgb = [c * pose.get("IrisLight", 1) for c in rgb]
            if name.startswith("Eyebrow"):
                rgb = [c * tint for c in rgb]
            # Same square, softly sampled eye-white mask as the native renderer.
            mask = None
            if q.masks[i].size:
                j = int(q.masks[i].item())
                white = points[q.names[j]]
                lo, hi = white.min(0), white.max(0)
                span = max(float(max(hi - lo)) * 1.2, 1e-6)
                mask = [j, *((lo + hi - span) * 0.5).tolist(), span]
            folded = name.startswith("Eyelash") and bool(
                blue.wing_weight(pose.get("Eye" + name[-1] + "Open", 1))
            )
            layers.append([i, [*rgb, float(alpha)], mask, folded])
        visible = pose.get("BrowVisible", 0)
        if visible > 0:
            hair = [
                i
                for i, name in enumerate(q.names)
                if name.startswith("FrontHair") and q.opa[i] > 0.5
            ]
            layers.append(
                [
                    "brows",
                    hair,
                    [
                        [i, [tint, tint, tint, float(0.72 * visible * q.opa[i])]]
                        for i in self.brows
                    ],
                ]
            )
        z = pose.get("Approach", 0)
        scale = 2.49
        transform = [
            pose.get("PositionX", 0),
            -1.67 - 0.63 * scale * z + pose.get("PositionY", 0),
            2 * scale * (1 + z),
        ]
        if not all(math.isfinite(v) for v in transform):
            raise ValueError("Invalid transform")
        return (
            pos,
            np.array(extra.vertices, dtype="<f4"),
            {"layers": layers, "tr": transform},
        )
