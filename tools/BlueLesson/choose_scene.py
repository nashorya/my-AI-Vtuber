"""One elective per still ambiguous expression, chosen before animating."""

import sys

from new_round import (
    ROOT,
    check_quota,
    checked,
    encode,
    fcntl,
    gl,
    levels,
    os,
    read,
    save,
    send,
    topics,
)
from scene_practice import play


def choose(path, ids):
    prompts = {}
    for i in ids:
        history = []
        for f in sorted(ROOT.glob(f"{i:02}-*/experience.json")):
            r = read(f)
            history.append(checked(r["verdict"], r["targets"]))
        assert len(history) >= 2
        if any(t["satisfied"] for s in history for t in s.values()):
            continue
        prompts[str(i)] = {
            "emotion": topics[i - 1][1],
            "attempt": len(history),
            "observations": [
                [k, t["perceived"], t["feeling"][:52], t["lesson"][:82]]
                for s in history[-2:]
                for k, t in s.items()
            ],
        }
    if not prompts:
        return {}
    check_quota()
    folder = path.parent / path.stem
    folder.mkdir(exist_ok=True)
    notes = read(ROOT / "curriculum.json")["guide"]
    prompt = (
        """小双，还有几种情绪你觉得没找到合适的分寸。最后做一组你自己选题的即兴练习。先看你自己的观摩笔记和实际回看，为每一种选择一个你能代入的真实直播情境、你内心会有的自然浓度（20、50、80、100中选一个），以及你想怎样在Blue上表达。情境与强度要先决定，看到录像后不要改目标。你仍然自己写所有的动作数值。换一个有新意的情境，把上一版容易演偏的地方考虑进去。专注、担心、走神、紧张、慌张彼此不同。候选情境要能用上身与面部表达，不用手、道具或文字。只回JSON，外层是输入里的情绪编号字符串，每条为 {"scene":"你想演的事情","level":整数,"idea":"理由和具体想试的节奏、肢体和表情动作"}。\n"""
        + encode(notes)
        + encode(prompts)
    )
    answer = send(folder, "choose", prompt)
    assert set(answer) == set(prompts)
    job = read(folder / "choose.json")["job"]
    for k, row in answer.items():
        assert row["level"] in levels and row["scene"] and row["idea"]
        row.update(job=job, attempt=prompts[k]["attempt"])
    save(path, answer)
    return answer


if __name__ == "__main__":
    os.environ["BLUE_EXTENSIONS"] = "1"
    mutex = open(ROOT / "scenes.lock", "w")
    fcntl.flock(mutex, fcntl.LOCK_EX | fcntl.LOCK_NB)
    ids = list(map(int, sys.argv[1:]))
    path = ROOT / ("choices-" + "-".join(map(str, ids)) + ".json")
    choices = read(path) if path.is_file() else choose(path, ids)
    for k, row in choices.items():
        print(k, row["level"], row["scene"], flush=True)
        play(int(k), row["level"], row["attempt"], row)
    gl.shutdown()
