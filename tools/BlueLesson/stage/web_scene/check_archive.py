"""Offline shape, clock and byte-budget checks for the browser fixture."""

import base64
import gzip
import json
import sys
import wave
from pathlib import Path

import numpy as np


def verify(folder):
    with gzip.open(folder / "motion.gz") as fp:
        data = json.load(fp)
    with wave.open(str(folder / "audio.wav"), "rb") as audio:
        assert (
            audio.getnframes() * data["fps"]
            == len(data["frames"]) * audio.getframerate()
        )
    count = len(data["frames"])
    vertices = len(base64.b64decode(data["uv"], validate=True)) // 8
    assert vertices == sum(row[3] for row in data["meshes"]) == 12019
    indices = np.frombuffer(
        base64.b64decode(data["indices"], validate=True), dtype="<u2"
    )
    for start, length, offset, size in data["meshes"]:
        tri = indices[start : start + length]
        assert len(tri) == length and length % 3 == 0
        assert np.all((tri >= offset) & (tri < offset + size))
    delta = np.frombuffer(base64.b64decode(data["xy"], validate=True), dtype="<i2")
    coords = delta.reshape(count, vertices, 2).cumsum(axis=0, dtype=np.int32)
    assert np.max(np.abs(coords)) <= 32767
    extra = np.frombuffer(base64.b64decode(data["accents"], validate=True), dtype="<f4")
    assert np.isfinite(extra).all() and data["offsets"][-1] == len(extra)
    sizes = []
    for j, frame in enumerate(data["frames"]):
        length = data["offsets"][j + 1] - data["offsets"][j]
        assert length >= 0 and length % 6 == 0
        assert np.isfinite(frame["tr"]).all()
        for layer in frame["layers"]:
            if layer[0] == "accent":
                for mode, first, n in layer[1]:
                    assert mode in (5, 6) and 0 <= first < first + n <= length // 6
            elif layer[0] != "brows":
                i, _, mask, _ = layer
                assert 0 <= i < len(data["meshes"])
                if mask is not None:
                    assert mask[0] in (15, 16) and mask[3] > 0
        assert 0 <= frame["progress"] <= len(data["paths"])
        sizes.append(4 * vertices + 4 * length)
    print(f"verified {count} frames @ {data['fps']} Hz, {vertices} vertices")
    print(
        f"GPU dynamic buffer bytes mean={np.mean(sizes):.0f}, peak={max(sizes)} (positions and accents)"
    )


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
