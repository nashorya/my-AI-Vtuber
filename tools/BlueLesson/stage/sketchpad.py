"""Rehearsal drawing tool. Nib and hit point come from the same curve sample."""

import itertools
from bisect import bisect_left
from math import cos, hypot, pi, sin

from PIL import ImageDraw

INK = "#253554"
FUR = "#354568"
CREAM = "#fff8e9"
SUN = "#ffca65"
PINK = "#fa8f85"
TEAL = "#56cbbb"


def oval(x, y, w, h):
    return [(x + w * cos(i * pi / 50), y + h * sin(i * pi / 50)) for i in range(101)]


def path(start, *segments):
    out = [start]
    for seg in segments:
        if len(seg) == 2:
            out.append(seg)
            continue
        a, b = out[-1]
        p, q, r, s, x, y = seg
        for i in range(1, 41):
            t = i / 40
            z = 1 - t
            out.append(
                (
                    a * z**3 + 3 * p * z * z * t + 3 * r * t * t * z + x * t**3,
                    b * z**3 + 3 * q * z * z * t + 3 * s * t * t * z + y * t**3,
                )
            )
    return out


def star(x, y, r):
    return [
        (
            x + r * (0.5 if i % 2 else 1) * sin(pi * i / 5),
            y - r * (0.5 if i % 2 else 1) * cos(pi * i / 5),
        )
        for i in range(11)
    ]


def ink(layer="base"):
    # Stroke length weights are independent of frame rate.
    if layer == "base":
        yield oval(635, 623, 313, 28), "#e7e5ec", "#e7e5ec", 4
        yield (
            path(
                (810, 565),
                (936, 617, 1000, 490, 937, 443),
                (895, 410, 887, 464, 909, 479),
                (941, 522, 863, 535, 801, 513),
            ),
            INK,
            FUR,
            9,
        )
        yield (
            path(
                (463, 592),
                (449, 487, 460, 335, 630, 325),
                (770, 328, 830, 424, 813, 595),
                (822, 662, 447, 659, 463, 592),
            ),
            INK,
            FUR,
            10,
        )
        yield (
            path(
                (412, 309),
                (406, 282, 398, 128, 423, 123),
                (449, 113, 531, 164, 554, 186),
                (602, 173, 662, 171, 717, 182),
                (767, 150, 825, 97, 852, 122),
                (875, 154, 848, 284, 851, 299),
                (928, 479, 690, 469, 627, 465),
                (465, 474, 347, 409, 412, 309),
            ),
            INK,
            FUR,
            11,
        )
        yield path((440, 240), (430, 153), (511, 198), (440, 240)), INK, PINK, 7
        yield path((762, 193), (828, 149), (821, 232), (762, 193)), INK, PINK, 7
        for x in (526, 730):
            yield oval(x, 321, 37, 44), INK, SUN, 8
            yield oval(x + 4, 319, 14, 34), INK, INK, 4
            yield oval(x - 4, 299, 8, 8), CREAM, CREAM, 3
        yield (
            path((616, 352), (625, 346, 638, 346, 644, 352), (631, 366), (616, 352)),
            PINK,
            PINK,
            4,
        )
        yield (
            path(
                (594, 370),
                (599, 386, 617, 383, 631, 367),
                (644, 383, 658, 387, 667, 369),
            ),
            CREAM,
            None,
            7,
        )
        for sign in (-1, 1):
            yield oval(630 + sign * 153, 371, 22, 10), PINK, PINK, 3
            for j in (-1, 1):
                yield (
                    [
                        (630 + sign * 190, 357 + j * 10),
                        (630 + sign * 269, 353 + j * 24),
                    ],
                    INK,
                    None,
                    6,
                )
        yield (
            path(
                (414, 551),
                (438, 525, 510, 508, 555, 540),
                (601, 580, 538, 624, 463, 610),
                (419, 606, 389, 590, 414, 551),
            ),
            INK,
            CREAM,
            8,
        )
        yield (
            path(
                (715, 542),
                (750, 511, 850, 529, 860, 565),
                (876, 614, 802, 624, 748, 606),
                (701, 591, 692, 565, 715, 542),
            ),
            INK,
            CREAM,
            8,
        )
    elif layer == "bow":
        yield (
            path(
                (631, 489),
                (506, 404, 510, 469, 539, 541),
                (550, 554, 606, 522, 631, 499),
                (753, 555, 734, 556, 740, 467),
                (731, 424, 667, 479, 631, 489),
            ),
            INK,
            "#fa7670",
            7,
        )
        yield [(570, 482), (603, 493)], "#b63f52", None, 6
        yield [(692, 480), (656, 495)], "#b63f52", None, 6
        yield oval(630, 495, 24, 22), INK, "#ffb090", 7
    elif layer == "game":
        yield (
            path(
                (469, 636),
                (472, 589, 498, 518, 534, 519),
                (608, 530, 653, 528, 723, 519),
                (768, 509, 794, 599, 796, 644),
                (796, 691, 750, 682, 702, 619),
                (651, 625, 602, 625, 551, 620),
                (512, 679, 461, 705, 469, 636),
            ),
            INK,
            TEAL,
            9,
        )
        yield [(508, 575), (559, 575)], INK, None, 14
        yield [(534, 551), (534, 600)], INK, None, 14
        yield oval(706, 585, 12, 12), INK, PINK, 5
        yield oval(739, 560, 12, 12), INK, SUN, 5
        yield [(612, 576), (641, 576)], CREAM, None, 10
    elif layer == "spark":
        yield star(372, 211, 32), "#e6a543", SUN, 5
        yield star(936, 253, 40), "#e6a543", SUN, 5
        yield star(322, 471, 22), "#e6a543", SUN, 5
        yield [(950, 175), (969, 140)], "#eba554", None, 8
        yield [(981, 197), (1019, 177)], "#eba554", None, 8
    else:
        raise ValueError(layer)


class Canvas:
    def __init__(self, paper):
        self.paper = paper.copy()
        self.finished = -1
        self.index = 0
        self.at = 0.0
        self.items = []
        self.nib = (375, 380)

    def start(self, t, layer, length):
        self.at = max(t, self.at)
        for key in layer:
            strokes = list(ink(key))
            weighted = []
            for points, col, fill, width in strokes:
                distances = [0.0]
                for p, q in itertools.pairwise(points):
                    distances.append(distances[-1] + hypot(q[0] - p[0], q[1] - p[1]))
                weighted.append(
                    (distances[-1] ** 0.63, distances, points, col, fill, width)
                )
            span = length * {"base": 1.0, "bow": 0.27, "game": 0.44, "spark": 0.22}[key]
            total = sum(x[0] for x in weighted)
            for weight, *shape in weighted:
                end = self.at + span * weight / total
                self.items.append((self.at, end, *shape))
                self.at = end

    def freeze(self, t):
        # Bake the visible partial line, invalidate every remaining stroke.
        page, self.nib, _ = self.paint(t)
        self.paper = page.copy()
        self.items.clear()
        self.index = 0
        self.at = t

    def paint(self, t):
        while self.index < len(self.items) and self.items[self.index][1] <= t:
            _, _, _, pts, col, fill, width = self.items[self.index]
            draw = ImageDraw.Draw(self.paper)
            if fill:
                draw.polygon(pts, fill)
            draw.line(pts, col, width=width, joint="curve")
            self.nib = pts[-1]
            self.index += 1
        if self.index >= len(self.items):
            return self.paper, self.nib, False
        start, end, ds, pts, col, fill, width = self.items[self.index]
        if t < start:
            return self.paper, self.nib, False
        fraction = (t - start) / (end - start)
        canvas = self.paper.copy()
        draw = ImageDraw.Draw(canvas)
        f = max(0, min(1, (fraction - 0.12) / 0.88))
        d = ds[-1] * f
        j = max(1, min(len(ds) - 1, bisect_left(ds, d)))
        k = (d - ds[j - 1]) / max(0.001, ds[j] - ds[j - 1])
        x, y = tuple(a + (b - a) * k for a, b in zip(pts[j - 1], pts[j]))
        if fraction < 0.12:
            x, y = tuple(
                a + (b - a) * fraction / 0.12 for a, b in zip(self.nib, pts[0])
            )
        else:
            draw.line(pts[:j] + [(x, y)], col, width=width, joint="curve")
        draw.ellipse((x - 6, y - 6, x + 6, y + 6), INK)
        draw.polygon(
            [(x, y), (x + 10, y - 34), (x + 32, y - 17)],
            fill="#f0bd84",
            outline=INK,
            width=3,
        )
        draw.line([(x + 21, y - 25), (x + 74, y - 94)], INK, width=29)
        draw.line([(x + 21, y - 25), (x + 74, y - 94)], "#ffb348", width=21)
        draw.line([(x + 68, y - 87), (x + 78, y - 100)], PINK, width=21)
        return canvas, (x, y), True
