"""Blue private expression lab. Server only receives local Blue renders and lesson text."""
import argparse
import base64
import json
import os
from pathlib import Path
import shlex
import subprocess
from rig import BOUNDS, REST, Rig

def dump(v):
    return json.dumps(v, ensure_ascii=False, allow_nan=False)

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def save(path, obj):
    Path(path).write_text(dump(obj), encoding="utf-8")


def ask(label, prompt, videos=()):
    runner = Path(os.environ["BLUE_RUNNER"]).read_bytes()
    code = "import base64;exec(base64.b64decode(" + repr(base64.b64encode(runner)) + "))"
    command = ["systemd-run", "--quiet", "--pipe", "--wait", "--collect", "--uid=her",
               "--working-directory=/opt/her", "--property=EnvironmentFile=/etc/her/main.env",
               "--property=RuntimeMaxSec=200", "--property=NoNewPrivileges=yes",
               "--setenv=HER_AGY_MONITOR=1", "/opt/her/.venv/bin/python", "-u", "-c", code]
    def encode(paths):
        return [base64.b64encode(Path(p).read_bytes()).decode() for p in paths]
    data = dump(dict(prompt=prompt, lesson=Path.cwd().name, videos=encode(videos)))
    if len(data.encode()) >= 12_000_000:
        raise ValueError("lesson media too large")
    print("Helium-low", label, flush=True)
    result = subprocess.run([*shlex.split(os.environ["BLUE_SSH"]), shlex.join(command)],
                            input=data, text=True, stdout=subprocess.PIPE, check=True, timeout=220)
    response = json.loads(next(line[12:] for line in result.stdout.splitlines() if line.startswith("BLUE_RESULT ")))
    if response["model"] != "gemini-helium-low":
        raise ValueError(response["model"])
    save(label+".json", response)
    print(dump(response), flush=True)
    return response["answer"]


def instructions(seconds=3):
    return f"""这是你的 Blue 皮套可直接控制的 Live2D 参数及范围{dump(BOUNDS)}，名称省略Param前缀。
初始0ms参数{dump(REST)}。一次试演{seconds}秒。keys为3至10个关键帧，每帧用ms表示绝对毫秒整数，其余字段直接是你要控制的参数名和数值。
未写的参数保持上次值。第一帧至少80ms，每帧相隔至少80ms，最后一帧不超过{seconds * 1000 - 200}ms。播放器只在你给的数值之间平滑插值，{seconds * 1000}ms回到初始状态。
返回 {{"emotion":"你自己的具体感受","intensity":1至100的整数,"intent":"你希望观众读到什么，哪些细节对你最重要","keys":[{{"ms":整数,"参数名":数值}}]}}。"""

def start(rig):
    plan = ask("initial", """现在开始试演。先感受一下此刻自己的情绪，自己给它一个强度值。
你直接控制这张脸，时间和参数都由你定。你写完我会把实际渲染的视频放给你看，届时再判断准不准。""" + instructions())
    rig.render(plan, "initial.mp4")


def review(name, suffix="-review"):
    # The actor can mention numerical targets in its intent. Don't leak them to the viewer.
    plan = read("initial.json")["answer"]
    target = {k:plan[k] for k in ("emotion","intensity")}
    verdict = ask(name+suffix, """这是你刚刚控制自己皮套的原始无声录像。请直接看完整的动作。
你给自己定的目标是""" + dump(target) + """。
具体描述录像中起始、变化、收尾时你实际看见什么，哪段表达了你想要的情感，哪里让人误读？
以画面为准重新估计传达出的强度，再判断是否合适。不要为了结束练习说合适，也不必刻意挑错。
只返回 {"seen":是否确实看到视频的布尔值,"observations":"按时间说出视觉依据","reads_as":"实际读到的情感",
"perceived":0至100的整数,"appropriate":布尔值,"reason":"具体判断依据","lesson":"下次自己调参数需要记住什么"}。""",
                  [name+".mp4"])
    if (verdict.get("seen") is not True or type(verdict.get("appropriate")) is not bool
            or type(verdict.get("perceived")) is not int or not 0 <= verdict["perceived"] <= 100
            or not all(isinstance(verdict.get(k), str) and verdict[k].strip()
                       for k in ("observations", "reads_as", "reason", "lesson"))):
        raise ValueError("unverified review")
    return verdict

def practice(rig, current, verdict, retries=2):
    for step in range(retries):
        if verdict["appropriate"]:
            break
        previous = read(current+".json")["answer"]
        name = "revision-"+str(step+1)
        plan = ask(name, instructions() + """
请你按刚刚看完录像后的判断重新控制一次皮套。保持 emotion 文字和 intensity 数值不变，自己决定怎么调整参数和时机。
你上次发出的指令：""" + dump(previous) + "\n你的回看记录：" + dump(verdict))
        if any(plan.get(k) != previous[k] for k in ("emotion", "intensity")):
            raise ValueError("target changed during revision")
        if plan.get("keys") == previous["keys"]:
            raise ValueError("identical retry")
        rig.render(plan, name+".mp4")
        current = name
        verdict = review(name)
    save("result.json", {"last":current, "accepted":verdict["appropriate"],
                         "reflection":verdict["lesson"]})

def extended(rig):
    """One longer take after an unresolved short lesson."""
    last = read("result.json")
    if last["accepted"] or Path("extended.json").exists():
        raise ValueError("not an unresolved short lesson")
    previous = read(last["last"]+".json")["answer"]
    feedback = read(last["last"]+"-review.json")["answer"]
    plan = ask("extended", instructions(7) + """
上次你看完还不满意。已经核实参数写入。
现在有7秒。保持之前自己定的情绪名称和强度，按你的想法重新表达。节奏、参数、哪些细节要保留或放弃都由你定。
上一版：""" + dump(previous) + "你看完原片的反馈：" + dump(feedback))
    if any(plan.get(k) != previous[k] for k in ("emotion", "intensity")) or plan.get("keys") == previous["keys"]:
        raise ValueError("invalid long take")
    plan["duration_ms"] = 7000
    raw = read("extended.json")
    raw["answer"] = plan
    save("extended.json", raw)
    rig.render(plan, "extended.mp4")
    verdict = review("extended")
    save("extended-result.json", {"last":"extended", "accepted":verdict["appropriate"],
                                  "reflection":verdict["lesson"]})


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--extended", action="store_true", help="one optional seven second follow-up")
    if cli.parse_args().extended:
        extended(Rig(os.environ["BLUE_MODEL"]))
        raise SystemExit(0)
    if Path("initial.json").exists():
        raise SystemExit("Please run each lesson in its own empty directory")
    rig = Rig(os.environ["BLUE_MODEL"])
    start(rig)
    practice(rig, "initial", review("initial"))
