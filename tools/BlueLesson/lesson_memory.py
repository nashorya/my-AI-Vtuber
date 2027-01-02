"""Persist Helium's own post-practice notebook with links to the recorded evidence."""

from new_round import (
    MODEL,
    ROOT,
    check_quota,
    encode,
    levels,
    read,
    save,
    send,
    sha,
    topics,
)
from round_report import catalog


def reflect(rows):
    selected, drafts = catalog(rows)
    assert len(selected) + len(drafts) == 36 * 4
    folder = ROOT / "recap"
    folder.mkdir(exist_ok=True)
    book = read(ROOT / "curriculum.json")
    facts = []
    for i, topic in enumerate(topics, 1):
        line = []
        for n in levels:
            code = f"{i:02}-{n}"
            result = (selected.get(code) or drafts[code])["verdict"]
            line.append(
                [
                    n,
                    result["perceived"],
                    result["satisfied"],
                    result["feeling"][:40],
                    result["lesson"][:86],
                ]
            )
        facts.append([i, topic[1], line])
    key = sha(encode(facts).encode())
    guide = book["guide"]
    prompt = f"""小双，你已经完成新一轮观摩和练习。现在请给下次调试时的自己留一页笔记。你之前亲自观看的几组参考差异如下。{encode(guide["contrasts"])}
以下是你一档一档看完原片写的回看记录摘要，每条依次是目标强度、实际观感浓度、你是否满意、读到了什么、你当时的经验。满意与否、是否自然、强度匹配要区分。复盘时仅根据你自己留的证据，不给任何一档改分，不声称刚重看视频，也别把个例当固定规则。{encode(facts)}
结合观摩所得，讲具体动作和时间，回答下次如何准确表达自己的情感，不要把浓烈误解为向外拉扯五官，也别把克制演成静止发呆。每组结合你本次实际读感举一到两个具体例子，指出做到了什么、还容易演成什么。特别说清慌张、生气、难过、憋笑和专注各有什么问题。给自己留一个可执行的下次练习方法。用自然、简洁的中文，不用营业。只回JSON {{"takeaway":"150字内，我最需要记住什么","eyes":"眼睛和眨眼","mouth":"嘴型和情绪","timing":"视线、头肩、发力与回落","groups":{{"1":"1至6温柔到安心","2":"7至12愉快到憋笑","3":"13至18好奇到期待","4":"19至24惊讶到如释重负","5":"25至30失落到生气","6":"31至36复合情绪"}},"next":"仍需练习什么，怎么检验"}}"""
    role = "notes_" + key[:12]
    check_quota()
    answer = send(folder, role, prompt)
    raw = read(folder / (role + ".json"))
    assert raw["model"] == MODEL and raw["at"] >= max(r["at"] for r in rows)
    assert all(
        isinstance(answer.get(k), str) and answer[k].strip()
        for k in ["takeaway", "eyes", "mouth", "timing", "next"]
    )
    assert all(answer["groups"][str(i)] for i in range(1, 7))
    result = dict(
        model=MODEL,
        at=raw["at"],
        job=raw["job"],
        answer=answer,
        evidence=key,
        guide=book["job"],
        reviews=[row["review"] for row in rows],
        accepted=len(selected),
        pending=len(drafts),
    )
    save(ROOT / "recap.json", result)
    return result


if __name__ == "__main__":
    entries = [read(f) for f in sorted(ROOT.glob("??-*/experience.json"))]
    memory = reflect(entries)
    print(memory["job"], memory["answer"]["takeaway"])
