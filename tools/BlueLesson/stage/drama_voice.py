"""Fish Drama 3. Keep the voice fixed and direct the performance server-side."""

import asyncio
import re
from contextlib import AsyncExitStack
from dataclasses import dataclass, replace

from voice_expression import DRAMA_MODEL as MODEL
from voice_expression import RESET_MS, validate_line

# 上限是自然说话的表演幅度。强度分四档，避免把小数或标签本身读出来。
DIRECTIONS = {
    "focused": (
        "平稳专注",
        "认真解释，吐字清晰",
        "专心梳理，突出重点",
        "很专注，语气坚定而清晰",
    ),
    "gentle": (
        "语气稍柔和",
        "温和亲近，轻声说",
        "像在哄朋友，轻柔又耐心",
        "很温柔，贴近轻声安慰，放慢收尾",
    ),
    "happy": (
        "嘴角微微带笑",
        "心情愉快，含着笑说",
        "忍不住开心地笑了，语调轻快",
        "喜出望外，笑意溢出来，别喊",
    ),
    "playful": (
        "语带一丝笑意",
        "带着坏笑打趣",
        "憋着笑逗对方，故意停一下",
        "恶作剧得逞，快要笑出声了",
    ),
    "shy": (
        "稍有点不好意思",
        "有点害羞，声音轻一些",
        "脸红又害羞，稍微迟疑，越说越轻",
        "羞得不敢看对方，含着笑小声说",
    ),
    "surprised": (
        "略感意外",
        "有些惊讶，语气扬起",
        "突然惊喜，开头一顿，后面语速加快",
        "大吃一惊，急着确认，别尖叫",
    ),
    "curious": (
        "略带好奇",
        "好奇地探问",
        "很好奇，期待对方接话",
        "迫不及待地追问，语调上扬",
    ),
    "upset": (
        "略有顾虑",
        "有些不安，话里带着担心",
        "担心又不安，语气犹豫",
        "很紧张，急切又克制",
    ),
    "sad": (
        "有点失落",
        "失落，声音低下来",
        "强忍难过，语速放慢，尾音沉下去",
        "很难过，强忍哽咽，轻轻说完",
    ),
    "angry": (
        "有点不满",
        "有些生气，句尾收紧",
        "压着怒气，一字一句地说",
        "真的生气了，重音有力，克制音量",
    ),
}


# 70 is an everyday acting target, not an acoustic measurement or a Fish API parameter.
BASE_ENERGY = 70
# At full strength, move away from the conversational baseline by this many points.
CONVERSATION = {
    "neutral": (0, ""),
    "focused": (-5, "认真解释，吐字清楚"),
    "gentle": (-10, "温柔亲近"),
    "happy": (10, "心情愉快"),
    "playful": (7, "俏皮地打趣"),
    "shy": (-12, "脸红又害羞，稍微迟疑，越说越轻"),
    "surprised": (13, "有点意外，开头一顿"),
    "curious": (5, "好奇地问"),
    "upset": (-8, "有点担心，稍微迟疑"),
    "sad": (-20, "难过，尾音低下去"),
    "angry": (7, "不服气地反问"),
}


def _mood_cue(emotion, strength):
    if emotion == "angry" and strength >= 0.60:
        return "生气，重音收紧"
    if emotion == "shy" and strength <= 0.50:
        return "有点不好意思"
    return CONVERSATION[emotion][1]


def _conversation(emotion, strength, chuckle):
    delta = CONVERSATION[emotion][0]
    cue = _mood_cue(emotion, strength)
    energy = BASE_ENERGY + round(delta * strength)
    if chuckle and emotion not in ("happy", "playful"):
        raise ValueError("a chuckle requires a happy or playful performance")
    if emotion == "surprised" and strength <= 0.85:
        return energy, "有些意外，开头一顿，声线柔和偏低"
    if energy <= 54:
        body = "声音低缓，放慢收尾"
    elif energy <= 61:
        body = "温暖低声，放慢一点"
    elif energy <= 66:
        body = "放松，轻声说，音调稍低"
    elif energy <= 72:
        body = "像平时聊天一样自然放松，音调稍低"
    elif energy <= 76:
        body = "语气轻松，声线温暖偏低"
    elif energy <= 80:
        body = "语调轻快，声线柔和偏低"
    else:
        body = "有精神，声线柔和，语调有起伏"
    if emotion == "angry" and strength >= 0.60:
        body = "坚定，音量适中，声线偏低"
    direction = f"{cue}，{body}" if cue else body
    return energy, direction


@dataclass(frozen=True)
class DramaPlan:
    text: str
    emotion: str
    intensity: float
    direction: str
    energy: int | None = None
    chuckle: bool = False

    @property
    def delivery(self):
        delivery = self.text
        if (
            self.energy is not None
            and (
                self.emotion == "shy"
                or (self.emotion == "surprised" and self.intensity <= 0.85)
            )
            and ("!" in delivery or "！" in delivery)
        ):
            # Keep punctuation on screen. In moderate reactions, avoid a second
            # emphasis cue competing with the selected emotion.
            if self.emotion == "shy":
                delivery = re.sub(r"[!！]+$", "。", delivery)
            else:
                delivery = re.sub(r"[!！]+(?![!！?？])", "。", delivery)
        return delivery

    @property
    def spoken(self):
        prefix = "[轻笑一声]" if self.chuckle else ""
        return (
            f"{prefix}[{self.direction}]{self.delivery}"
            if self.direction
            else self.delivery
        )


def plan(
    text, emotion="neutral", intensity=0.6, *, conversational=False, chuckle=False
):
    text, emotion, intensity = validate_line(text, emotion, intensity)
    if type(conversational) is not bool or type(chuckle) is not bool:
        raise ValueError("invalid voice options")
    if conversational:
        energy, direction = _conversation(emotion, intensity, chuckle)
        return DramaPlan(text, emotion, intensity, direction, energy, chuckle)
    if chuckle:
        raise ValueError("a chuckle requires conversational mode")
    if intensity == 0:
        return DramaPlan(text, emotion, intensity, "")
    level = sum(intensity > edge for edge in (0.25, 0.50, 0.85))
    return DramaPlan(text, emotion, intensity, DIRECTIONS[emotion][level])


# Keep one vocal performance for a single speaker's uninterrupted turn.
# The base voice stays constant. Only mark the places where delivery changes.
_PASSAGE_CUES = {
    "gentle": "柔声",
    "happy": "语气轻快起来",
    "focused": "平静下来",
    "playful": "带着点调皮",
    "shy": "慢慢有点害羞，越说越轻",
    "surprised": "愣了一下",
    "curious": "轻声问",
    "upset": "有点心疼",
    "sad": "声音渐渐低下来",
    "angry": "略带不服气",
}
_PASSAGE_BASE = "像平时聊天一样自然放松，声线温暖偏低"


@dataclass(frozen=True)
class PassagePlan:
    lines: tuple[DramaPlan, ...]
    spoken: str


def _entry(previous, target):
    """Only validated performance metadata, no old words or model-authored tags."""
    if previous is None:
        return target
    if not isinstance(previous, dict) or set(previous) != {
        "emotion",
        "intensity",
        "gap_ms",
    }:
        raise ValueError("invalid playback context")
    gap = previous["gap_ms"]
    if type(gap) is not int or gap < 0:
        raise ValueError("invalid playback interval")
    _, mood, strength = validate_line(
        target.text, previous["emotion"], previous["intensity"]
    )
    if gap >= RESET_MS:
        return target
    prior, _ = _conversation(mood, strength, False)
    # Fish receives one utterance only. Describe an audible starting point,
    # not "like last time" (the provider has no memory of the preceding line).
    change = (target.energy - prior) * (1 - gap / RESET_MS)
    if (
        target.emotion == "surprised"
        and target.intensity <= 0.85
        and gap < RESET_MS // 2
    ):
        return replace(target, direction="有些意外，轻轻停顿，放松地接话，音调稍低")
    if abs(change) < 2:
        return target
    start = "轻声起句" if prior < BASE_ENERGY - 3 else "平声起句"
    if change <= -5:
        start = "语气渐渐放轻"
    elif change >= 5:
        start += "，渐渐放松"
    else:
        start = "自然接话"
    mood_cue = _mood_cue(target.emotion, target.intensity)
    cue = "，".join(x for x in (start, mood_cue, "声线温暖偏低") if x)
    return replace(target, direction=cue)


def plan_passage(lines, *, previous=None):
    """One already written turn. Never wait for future messages to fill a turn."""
    if not isinstance(lines, (tuple, list)) or not 1 <= len(lines) <= 6:
        raise ValueError("expected one to six lines")
    plans = []
    for row in lines:
        if (
            not isinstance(row, dict)
            or "text" not in row
            or row.keys() - {"text", "emotion", "intensity", "chuckle"}
        ):
            raise ValueError("expected a line with optional performance fields")
        plans.append(plan(**row, conversational=True))
    if sum(len(q.text) for q in plans) > 120:
        raise ValueError("speech turn exceeds 120 characters")
    first = plans[0]
    plans[0] = _entry(previous, first)
    if len(plans) == 1:
        return PassagePlan(tuple(plans), plans[0].spoken)
    if sum(q.chuckle for q in plans) > 1:
        raise ValueError("at most one chuckle per turn")
    parts = [f"[{_PASSAGE_BASE}]"]
    for i, q in enumerate(plans):
        before = plans[i - 1] if i else None
        after = plans[i + 1] if i + 1 < len(plans) else None
        # Mark a coming drop in the delivery of the preceding line, so the
        # speaker can start easing into it before the next sentence starts.
        ease_down = (
            after is not None
            and after.emotion in ("gentle", "sad", "shy", "upset")
            and q.energy - after.energy >= 8
        )
        changed = (
            not before
            or before.emotion != q.emotion
            or abs(before.energy - q.energy) >= 5
        )
        strong = abs(q.energy - BASE_ENERGY) >= 5 or (
            q.emotion in ("angry", "upset") and q.intensity >= 0.35
        )
        if q.chuckle:
            parts.append("[轻笑一声]")
        elif i == 0 and q is not first:
            parts.append(f"[{q.direction}]")
        elif ease_down:
            parts.append("[说到后半句，声音渐渐放轻]")
        elif (
            before
            and q.emotion == "neutral"
            and before.emotion in ("gentle", "shy", "sad", "upset")
            and before.energy <= BASE_ENERGY - 5
        ):
            parts.append("[接着轻声说，渐渐放松]")
        elif strong and changed:
            parts.append(f"[{_PASSAGE_CUES[q.emotion]}]")
        text = q.delivery
        if after and text.endswith("。"):
            if ease_down:
                text = text[:-1] + "……"
            elif (
                not after.chuckle
                and abs(q.energy - after.energy) <= 4
                and len(text) <= 18
            ):
                text = text[:-1] + "，"
        if after and text[-1] not in "。！？!?，,；;、…：:.～~”":
            text += "，"
        parts.append(text)
    return PassagePlan(tuple(plans), "".join(parts))


class _StagePCM:
    """Validate PCM incrementally, retaining only split headers and half samples."""

    def __init__(self, on_first, seconds):
        self.limit = 48000 * seconds
        self.on_first = on_first
        self.size = 0
        self.signal = False
        self.tail = b""

    def feed(self, part):
        if not part:
            return
        self.size += len(part)
        if self.size > self.limit:
            raise ValueError("voice line exceeds stage limit")
        data = self.tail + part
        if self.size < 4:
            self.tail = data
            return
        if self.size == len(data):
            if data[:4] in (b"RIFF", b"OggS", b"fLaC"):
                raise ValueError("invalid Fish PCM")
            if self.on_first is not None:
                self.on_first()
        end = len(data) & ~1
        self.tail = data[end:]
        for offset in range(0, end, 4096):
            block = data[offset : min(end, offset + 4096)]
            self.signal = self.signal or any(block)
            yield block

    def finish(self):
        if self.size <= 6000 or self.tail or not self.signal:
            raise ValueError("invalid Fish PCM")


class DramaVoice:
    """One request per line or passage using one private reference. Return the stage's mono PCM."""

    def __init__(self, client, key, voice_id):
        if not key.strip() or not voice_id.strip():
            raise ValueError("missing Fish Audio credentials or private voice")
        self.client = client
        self._key = key.strip()
        self._voice_id = voice_id.strip()

    async def synthesize(
        self,
        text,
        emotion="neutral",
        intensity=0.6,
        *,
        on_first=None,
        conversational=False,
        chuckle=False,
        previous=None,
    ):
        stream = self.synthesize_stream(
            text,
            emotion,
            intensity,
            on_first=on_first,
            conversational=conversational,
            chuckle=chuckle,
            previous=previous,
        )
        return b"".join([part async for part in stream])

    def synthesize_stream(
        self,
        text,
        emotion="neutral",
        intensity=0.6,
        *,
        on_first=None,
        conversational=False,
        chuckle=False,
        previous=None,
    ):
        """One turn, one request. Close early consumers with contextlib.aclosing.

        A late failure invalidates the turn; callers must not replay its prefix.
        """
        line = plan(
            text, emotion, intensity, conversational=conversational, chuckle=chuckle
        )
        if previous is not None:
            if not conversational:
                raise ValueError("playback context requires conversational mode")
            line = _entry(previous, line)
        return self._packets(PassagePlan((line,), line.spoken), on_first, 30)

    def synthesize_passage_stream(self, lines, *, on_first=None, previous=None):
        return self._packets(plan_passage(lines, previous=previous), on_first, 48)

    async def synthesize_passage(self, lines, *, on_first=None, previous=None):
        stream = self.synthesize_passage_stream(
            lines, previous=previous, on_first=on_first
        )
        return b"".join([part async for part in stream])

    async def _packets(self, passage, on_first, seconds):
        # The default provider strips square-bracket directions. Add them only here,
        # after the public text check. The explicit model header avoids Fish's default.
        body = {
            "text": passage.spoken,
            "reference_id": self._voice_id,
            "format": "pcm",
            "sample_rate": 24000,
            "latency": "balanced",
        }
        headers = {"Authorization": "Bearer " + self._key, "model": MODEL}
        pcm = _StagePCM(on_first, seconds)
        deadline = asyncio.get_running_loop().time() + 42
        async with AsyncExitStack() as cleanup:
            # Do not leave a timeout active in the consumer while yielding PCM.
            async with asyncio.timeout_at(deadline):
                response = await cleanup.enter_async_context(
                    self.client.stream(
                        "POST",
                        "https://api.fish.audio/v1/tts",
                        json=body,
                        headers=headers,
                        follow_redirects=False,
                        timeout=36,
                    )
                )
            response.raise_for_status()
            mime = (
                response.headers.get("content-type", "")
                .partition(";")[0]
                .lower()
                .strip()
            )
            if mime not in ("audio/pcm", "audio/x-pcm", "application/octet-stream"):
                raise ValueError("unexpected Fish PCM format")
            parts = aiter(response.aiter_bytes())
            while True:
                async with asyncio.timeout_at(deadline):
                    part = await anext(parts, None)
                if part is None:
                    break
                for block in pcm.feed(part):
                    yield block
        pcm.finish()
