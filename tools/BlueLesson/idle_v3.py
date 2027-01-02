"""Sample the uploaded natural idle track with direct actor controls on top."""

from bisect import bisect_right
from functools import lru_cache
import hashlib
import json
from pathlib import Path

FILE = "Blue-NaturalIdle-V3.motion3.json"
DIGEST = "e5318dc9f67acb77c14b075796847d7cdcffbfecd0097296c13f7e7372375e48"
EYES = {"EyeLOpen", "EyeROpen"}


@lru_cache(maxsize=3)
def load_file(path, digest=DIGEST):
    payload = Path(path).read_bytes()
    if hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError("V3 idle motion hash mismatch")
    motion = json.loads(payload)
    tracks = {}
    for curve in motion["Curves"]:
        seq = curve["Segments"]
        times, values = seq[0::3], seq[1::3]
        if (
            curve["Target"] != "Parameter"
            or any(seq[2::3])
            or len(times) != len(values)
            or times[0] != 0
            or times[-1] != motion["Meta"]["Duration"]
            or any(b <= a for a, b in zip(times, times[1:]))
        ):
            raise ValueError("Expected V3 linear parameter segments")
        tracks[curve["Id"].removeprefix("Param")] = (times, values)
    return tracks, motion["Meta"]["Duration"]


def active_model(folder, expected=None):
    definition = json.loads((Path(folder) / "Blue-R15-HD.model3.json").read_bytes())
    idle = definition["FileReferences"].get("Motions", {}).get("Idle", [])
    if not idle or idle[0]["File"] != FILE:
        if expected:
            raise ValueError("This take needs the supplied Blue V3 Ready directory")
        return None
    if expected and expected != DIGEST:
        raise ValueError("V3 identity mismatch")
    return load_file((Path(folder) / FILE).resolve())


def sample(model, sec):
    tracks, period = model
    sec %= period
    state = {}
    for name, (times, values) in tracks.items():
        j = bisect_right(times, sec)
        f = (sec - times[j - 1]) / (times[j] - times[j - 1])
        state[name] = values[j - 1] + f * (values[j] - values[j - 1])
    return state


def compose(pose, model, sec, channels):
    """An unposed rig reproduces V3 exactly. Do not sum two eyelid closures."""
    result = pose.copy()
    for k, idle in sample(model, sec).items():
        lo, hi, default = channels[k][:3]
        value = pose[k]
        if k in EYES:
            combined = min(value, idle)
        elif k == "Breath":
            combined = idle + (1 - idle) * value
        else:
            # Preserve the natural motion in the remaining parameter range.
            room = (
                (hi - value) / (hi - default) if value >= default else (value - lo) / (default - lo)
            )
            combined = value + (idle - default) * room
        result[k] = min(hi, max(lo, combined))
    return result
