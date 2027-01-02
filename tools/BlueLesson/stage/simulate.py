"""Offline exercise of the live compositor and concurrent presenter using test doubles.

The cue requests and audio bursts are synthetic timing data. This never creates a
StageLink to a service. For a listenable archive replay use studio.py --demo.
"""

import argparse
import base64
import json
from pathlib import Path
import os
from unittest.mock import patch

import numpy as np
import studio
from showcase import CAT


class LocalWorker:
    def __init__(self):
        self.count = 0
        self.connections = 1

    def close(self):
        pass

    def request(self, **task):
        if task["op"] == "voice":
            signal = (np.sin(np.arange(9800) * 0.15) * 1700).astype("<i2")
            return dict(dt=0.02, first_pcm=0.01, pcm=base64.b64encode(signal).decode())
        state = json.loads(task["event"])
        self.count += 1
        if "题库" in state:
            response = dict(
                go=True,
                title="本机联调",
                topics=["cat", "moon"],
                order=["draw", "talk", "portrait"],
            )
        else:
            scene = state["节目"]
            actions = state["可选编排"]
            response = dict(
                text="这里是离线联调",
                take="11-50",
                weight=0.55,
                keys=[dict(t=0, look="rest"), dict(t=100, look="chat")],
                flow="stay",
            )
            if scene == "海边杂谈":
                response["flow"] = "rest" if "rest" in actions else "next"
            elif scene == "十笔画室" and state["阶段"] == "画画":
                assert task.get("jpeg")
                n = state["笔数"]
                response["strokes"] = CAT[n : n + 3]
            elif scene == "黑猫找挂件":
                assert task.get("jpeg")
                opts = state["游戏"]["choices"]
                if opts:
                    response["choice"] = opts[0]
                elif state["游戏"]["done"] and "next" in actions:
                    response["flow"] = "next"
            elif scene == "画手接力":
                assert "题目" not in state and "已说" not in state
            elif scene == "头像锐评" and "finish" in actions:
                response["flow"] = "finish"
        return dict(
            text=json.dumps(response),
            dt=0.1,
            usage=dict(input_tokens=10, output_tokens=3, cached_tokens=5),
            quota=[
                dict(
                    before=dict(weekly=100, five_hour=100),
                    after=dict(weekly=100, five_hour=100),
                    weekly_pp=0,
                    five_hour_pp=0,
                )
            ],
            cost=dict(amount=0.0001, currency="USD"),
        )


def run(path, attention, limit=None, calls=46):
    args = argparse.Namespace(
        ready="Ready",
        out=path,
        monitor=False,
        events=None,
        library="params.json",
        attention=attention,
        demo=None,
        model=True,
        fast=True,
        obs=None,
        autoplan=True,
        seconds=110,
        calls=calls,
        preview=False,
        cards=None,
        voice_limit=limit,
        fixture=True,
    )
    with (
        patch.dict(os.environ, {"BLUE_SSH": "unused"}),
        patch.object(studio, "StageLink", LocalWorker),
        patch.object(studio, "operator", lambda *args: None),
    ):
        studio.run(args)
    obj = json.loads((path / "report.json").read_text())
    events = obj["events"]
    assert obj["fixture"] and events["finished"] and not events.get("host_failure")
    assert obj["public_broadcast"] is False
    if calls == 2:
        assert obj["turns"][-1]["outcome"] == "played" and events["played"] == 1
    elif limit is None:
        assert events["move"] and events["strokes"]
        assert [
            row["action"] for row in obj["timeline"] if row["event"] == "host_action"
        ][:2] == ["rest", "next"]
    else:
        assert (
            obj["voice_chars_requested"] <= limit
            and obj["budget_stop_reason"] == "voice_characters"
        )
    print("synthetic integration", events)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--attention", type=Path, required=True)
    parser.add_argument("--voice-limit", type=int)
    args = parser.parse_args()
    run(args.out, args.attention, args.voice_limit)
