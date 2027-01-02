"""Offline tests for exporting and evaluating real recordings, without provider traffic."""

import base64
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from record import put, read
from review_show import crop, judge, prepare, probe, spans, validate

SAMPLE = dict(emotion="惊喜", intensity=50)
TRACK = dict(
    frame=6, take="08-50", mode="talk", weight=0.75, keys=[dict(LipCurve=0.1, AngleX=3)]
)
VERDICT = dict(
    verdict="keep",
    seen="惊喜",
    intensity=55,
    natural=True,
    evidence="轻轻抬眉再收回",
    next_show="等目光移回后再接下一句",
)


def report(scene="talk"):
    return dict(
        fixture=True,
        renderer=9,
        frames=36,
        public_broadcast=False,
        memory_written=False,
        timeline=[
            dict(at=0.25, scene=scene, event="play_start"),
            dict(at=1.25, scene=scene, event="played"),
        ],
    )


def select(data, track=TRACK):
    return list(spans(data, [track], {"08-50": SAMPLE}))


class ReviewTests(unittest.TestCase):
    def test_extension_and_original_range(self):
        (record,) = select(report())
        self.assertEqual([record["start"], record["end"]], [6, 30])
        self.assertEqual(record["extension_keys"], ["LipCurve"])
        self.assertEqual(record["reference_intensity"], 50)

    def test_no_views_of_participants_or_unknown_layouts(self):
        for scene in ("portrait", "reverse", "other", "trip"):
            self.assertEqual(select(report(scene)), [])
        self.assertEqual(
            select(report("trip"), dict(TRACK, mode="desktop"))[0]["mode"], "desktop"
        )
        with self.assertRaises(ValueError):
            select(dict(report(), public_broadcast=True))
        for event in ("leave", "enter", "withdraw", "control", "play_interrupted"):
            d = report()
            d["timeline"].insert(1, dict(event=event, at=0.5))
            self.assertEqual(select(d), [])
        data = report()
        data["timeline"][-1]["scene"] = "portrait"
        self.assertEqual(select(data), [])

    def test_panel_insets_for_both_sizes(self):
        for width in (1280, 1600):
            x, y, w, h = crop("talk", width)
            self.assertGreater(x, width * 0.2)
            self.assertLess(x + w, width * 0.8)
            self.assertLess(y + h, width * 0.49)
            x, y, w, h = crop("desktop", width)
            self.assertGreater(x, width * 0.8)
            self.assertGreater(y, width * 0.375)
            self.assertLess(x + w, width)
            self.assertLess(y + h, width * 9 / 16)

    def test_unknown_is_not_a_pass(self):
        data = dict(VERDICT, verdict="unclear", intensity=None, natural=None)
        self.assertIsNone(validate(json.dumps(data))["natural"])
        for extra in (
            dict(intensity=True),
            dict(verdict="unclear"),
            dict(natural=False),
            dict(intensity=101),
            dict(seen="https://example.org"),
            dict(extra=True),
        ):
            with self.assertRaises(ValueError):
                validate(json.dumps(dict(VERDICT, **extra)))

    def test_render_no_audio_no_chat_approved_video_only(self):
        with tempfile.TemporaryDirectory() as temp:
            take = Path(temp)
            video = take / "full.mp4"
            out = take / "review"
            put(take / "report.json", report())
            put(take / "performances.json", [TRACK])
            # Everything outside the model panel, including the caption, is red.
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=red:s=1280x720:r=24:d=1.5,drawbox=x=256:y=0:w=768:h=630:color=black:t=fill",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=24000:cl=mono:d=1.5",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "2",
                    "-c:a",
                    "aac",
                    str(video),
                ],
                check=True,
            )
            data = prepare(take, video, {"08-50": SAMPLE}, out)
            clip = out / "review-01.mp4"
            self.assertEqual(probe(clip)[2:], (96, 1))
            raw = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(clip),
                    "-vf",
                    "scale=16:16",
                    "-pix_fmt",
                    "rgb24",
                    "-f",
                    "rawvideo",
                    "-",
                ]
            )
            self.assertLess(max(raw), 10)
            sha = data["clips"][0]["sha256"]
            mock = Mock()
            mock.return_value.request.return_value = dict(
                text=json.dumps(VERDICT), usage=dict(total=17)
            )
            with self.assertRaises(ValueError):
                judge(out, 1, "bad", mock)
            mock.assert_not_called()
            verdict = judge(out, 1, sha, mock)
            request = mock.return_value.request.call_args.kwargs
            self.assertEqual(base64.b64decode(request["video"]), clip.read_bytes())
            self.assertNotIn("jpeg", request)
            self.assertEqual(verdict["assessment"]["natural"], True)
            self.assertEqual(verdict["usage"]["total"], 17)
            with self.assertRaises(FileExistsError):
                judge(out, 1, sha, mock)
            mock.assert_called_once()
            mock.return_value.close.assert_called_once()
            put(take / "report.json", dict(report(), frames=35))
            with self.assertRaises(ValueError):
                prepare(take, video, {"08-50": SAMPLE}, take / "wrong")

    def test_failed_or_lost_review_never_replays(self):
        import hashlib

        for failure in (TimeoutError, ValueError):
            with (
                tempfile.TemporaryDirectory() as temp,
                patch("review_show.probe", return_value=(100, 100, 20, 1)),
            ):
                out = Path(temp)
                raw = b"fixture"
                sha = hashlib.sha256(raw).hexdigest()
                put(
                    out / "clips.json",
                    dict(private=True, clips=[dict(select(report())[0], sha256=sha)]),
                )
                (out / "review-01.mp4").write_bytes(raw)
                mock = Mock()
                if failure is TimeoutError:
                    mock.return_value.request.side_effect = TimeoutError()
                else:
                    mock.return_value.request.return_value = dict(
                        text="invalid", usage=dict(total=9)
                    )
                with self.assertRaises(failure):
                    judge(out, 1, sha, mock)
                record = read(out / "verdict-01.json")
                self.assertNotIn("assessment", record)
                if failure is ValueError:
                    self.assertEqual(record["usage"]["total"], 9)
                with self.assertRaises(FileExistsError):
                    judge(out, 1, sha, mock)
                mock.assert_called_once()
