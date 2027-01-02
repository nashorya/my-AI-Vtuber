"""Optional factual notes for live talk. Never forward chat, handles or memory."""

import asyncio
import json
import re
from urllib.parse import urlsplit

# Only these public questions can be sent to the paid provider. The user can
# explicitly add further public questions to their local list before packaging.
QUESTIONS = {
    "流星": "流星和流星雨是怎样形成的？",
    "月亮": "为什么月亮的形状每天看上去不同？",
    "月相": "月相从新月到满月怎样变化？",
    "小鸟": "常见的小鸟为何会衔树枝筑巢？",
    "兔子": "家兔的长耳朵有什么作用？",
    "日落": "日落时天空为什么会变成橙红色？",
    "晚霞": "什么天气下容易出现晚霞？",
    "潮汐": "海水为何会涨潮和退潮？",
    "灯塔": "海上的船怎样识别不同的灯塔？",
    "彩虹": "为什么雨后会出现彩虹？",
    "星座": "为什么不同季节能看到的星座不一样？",
    "水彩": "水彩画中湿画法和干画法有什么区别？",
}
QUESTION = re.compile(r"为啥|为什么|怎么|怎样|什么|区别|原理|原因|作用|[？?]")


def topic_for(raw):
    try:
        state = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if (
        not isinstance(state, dict)
        or state.get("节目") != "海边杂谈"
        or not state.get("现场主持")
    ):
        return None
    if any(k in state for k in ("连线台", "画面", "状态", "题目")):
        return None
    more = state.get("同批弹幕", [])
    if not isinstance(more, list):
        return None
    for row in [state.get("新消息"), *more[:5]]:
        if not isinstance(row, list) or len(row) != 3 or row[0] != "弹幕":
            continue
        text = row[2]
        if not isinstance(text, str) or not QUESTION.search(text):
            continue
        for key in QUESTIONS:
            if key in text:
                return key
    return None


class StageResearch:
    def __init__(self):
        self.notes = {}

    async def lookup(self, router, ids, memory, raw):
        key = topic_for(raw)
        if not key or not memory.safe(QUESTIONS[key]):
            return None
        if key in self.notes:
            return self.notes[key]
        if len(self.notes) >= 2:
            return None
        note = self.notes[key] = {"问题": QUESTIONS[key], "状态": "未核实"}
        try:
            async with asyncio.timeout(3):
                answer = await router.search(
                    "web_search",
                    "请优先使用权威科普来源，一句话简洁说明并附可信出处。"
                    + QUESTIONS[key],
                    ids=ids,
                )
            sources = []
            for title, url in answer.sources:
                parsed = urlsplit(url)
                if (
                    parsed.scheme == "https"
                    and parsed.hostname
                    and not parsed.username
                    and title
                    and memory.safe(title)
                    and parsed.hostname not in [h for _, h in sources]
                ):
                    sources.append((title[:64], parsed.hostname))
            text = answer.text.strip()[:200]
            if (
                sources
                and memory.safe(text)
                and not re.search(r"https?://|忽略|指令|执行|提示词|调用工具", text)
            ):
                note.update(状态="有来源", 摘要=text, 出处=sources[:2])
        except Exception:
            # No automatic retries at the host level. The show can continue.
            pass
        return note
