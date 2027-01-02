"""Rehearsal measurements and opt-in, structured notes for a later stage."""

from collections import Counter
from pathlib import Path
import hashlib
import json
import re

FOCUS = {
    "eyes": "观察闭眼和眼角的过渡，别把眼睑压到极限。",
    "mouth": "口播时放松嘴角，让口型有活动空间。",
    "gaze": "先看向正在回应的区域，停一会再自然回正。",
    "intensity": "先想清楚情绪强度，避免一上来就把动作做满。",
    "timing": "表情先起势再回落，给转场和眨眼留出时间。",
    "body": "让头肩配合视线变化，注意自然停顿。",
}


def follow_up(folder, fixture=False):
    """Never insert a previous model's free text or a viewer's input into the next prompt."""
    if folder is None:
        return []
    folder = Path(folder)
    manifest = json.loads((folder / "clips.json").read_text(encoding="utf-8"))
    clips = manifest["clips"]
    if (
        manifest.get("private") is not True
        or type(manifest.get("fixture")) is not bool
        or (manifest["fixture"] and not fixture)
        or not isinstance(clips, list)
        or len(clips) > 12
    ):
        raise ValueError("not a compatible private review")
    output = []
    for number, info in enumerate(clips, 1):
        file = folder / f"verdict-{number:02d}.json"
        if not file.is_file():
            continue
        review = json.loads(file.read_text(encoding="utf-8"))
        if review.get("status") != "reviewed":
            continue
        media = folder / f"review-{number:02d}.mp4"
        if (
            review.get("private") is not True
            or review.get("model") != "gemini-helium-low"
            or media.stat().st_size > 6 * 1024 * 1024
            or not review["sha256"]
            == info["sha256"]
            == hashlib.sha256(media.read_bytes()).hexdigest()
        ):
            raise ValueError("review does not match the approved video")
        row = review["assessment"]
        focus = row.get("focus")
        if row.get("verdict") != "revise" or focus not in FOCUS:
            continue
        take = info["take"]
        if not re.fullmatch("[0-9]{2}-[0-9]{2,3}", take):
            raise ValueError("invalid performance reference")
        item = dict(参考表演=take, 注意=FOCUS[focus])
        if item not in output:
            output.append(item)
    return output[:3]


def diagnostics(report):
    """Measure gaps between local utterances, not silence on a viewer's device."""
    timeline = report["timeline"]
    turns = report["turns"]
    stats = report["events"]
    frames = report["frames"]
    gaps = []
    speech_frames = last = 0
    start = None
    moments = []
    for row in timeline:
        edge = min(frames, row.get("frame", round(row["at"] * 24)))
        kind = row["event"]
        if kind in (
            "won",
            "review_result",
            "move",
            "recovery_connected",
            "outro_result",
        ):
            moments.append(dict(event=kind, frame=edge))
        if kind in ("play_start", "transition_voice"):
            if start is None:
                gaps.append((last, edge))
            start = edge
        elif (
            kind
            in (
                "played",
                "play_interrupted",
                "transition_played",
                "transition_interrupted",
            )
            and start is not None
        ):
            speech_frames += max(0, edge - start)
            start = None
            last = edge
    if start is not None:
        speech_frames += max(0, frames - start)
    else:
        gaps.append((last, frames))
    longest = sorted(
        ((end - begin, begin) for begin, end in gaps if end > begin), reverse=True
    )
    replies = [turn for turn in turns if turn.get("origin") == "audience"]
    failed = Counter(turn["failed_at"] for turn in turns if turn.get("failed_at"))
    return dict(
        scope="private_rehearsal",
        fixture=report["fixture"],
        public_live=False,
        play_s=round(speech_frames / 24, 3),
        program_s=round(frames / 24, 3),
        no_speech_segments_over_5s=sum(n >= 120 for n, _ in longest),
        longest_gaps=[
            dict(start_frame=at, duration_s=round(n / 24, 3)) for n, at in longest[:5]
        ],
        selections=len(replies) if turns else None,
        audience_replies_completed=sum(m.get("outcome") == "played" for m in replies)
        if turns
        else None,
        played=stats.get("played", 0),
        transition_plays=stats.get("transition_played", 0),
        interrupted=stats.get("play_interrupted", 0),
        returning_selected=stats.get("returning_selected", 0),
        failed_at=dict(failed),
        probes=stats.get("probe_started", 0),
        recovered=stats.get("recovery_connected", 0),
        manual=stats.get("manual_required", 0),
        prior_notes=report.get("prior_notes", 0),
        highlights=moments[:60],
    )
