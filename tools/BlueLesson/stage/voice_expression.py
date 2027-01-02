"""Stage emotion vocabulary shared by the avatar, Drama 3 and MOSS."""

import re

MOSS_MODEL = "moss-tts-2.0-pro-preview"
DRAMA_MODEL = "drama-3"

GROUPS = {
    "neutral": "平静 普通 自然 悠闲 日常",
    "focused": "专注",
    "gentle": "soft 温柔 轻声 依恋 安心 如释重负 担心又安慰 舍不得又满足",
    "happy": "开心 愉快 高兴 感激 兴奋 期待 得意",
    "playful": "调皮 憋笑 俏皮 不服气又佩服",
    "shy": "害羞 尴尬 害羞又开心 嘴硬又心虚",
    "surprised": "惊讶 惊喜 恍然大悟 慌张",
    "curious": "好奇 困惑 怀疑 紧张又好奇",
    "upset": "紧张 担心 委屈 无奈 不满",
    "sad": "难过 想念 失落 悲伤",
    "angry": "生气 愤怒",
}
ALIASES = {label: key for key, labels in GROUPS.items() for label in labels.split()}


def validate_line(text, emotion, intensity):
    if type(intensity) not in (float, int) or not 0 <= intensity <= 1:
        raise ValueError("intensity must be a number in [0,1]")
    if not isinstance(emotion, str):
        raise TypeError("invalid emotion")
    emotion = emotion.strip().lower()
    emotion = ALIASES.get(emotion, emotion)
    if emotion not in GROUPS:
        raise ValueError("unknown emotion")
    if (
        not isinstance(text, str)
        or not 1 <= len(text.strip()) <= 100
        or not any(c.isalnum() for c in text)
    ):
        raise ValueError("invalid spoken line")
    text = text.strip()
    if re.search(r"[\[\]<>\x00-\x1f]|https?://", text, re.IGNORECASE):
        raise ValueError("expected plain speech")
    if not intensity or emotion == "neutral":
        emotion = "neutral"
        intensity = 0.0
    return text, emotion, float(intensity)


def performance(decision, library):
    """Take strength × the same blend weight Blue uses. Never infer mood from chat text."""
    entry = library[decision["take"]]
    mood = entry.get("emotion", "neutral")
    if not isinstance(mood, str) or (mood not in ALIASES and mood not in GROUPS):
        mood = "neutral"
    strength = entry.get("intensity", 100)
    weight = decision["weight"]
    if (
        type(strength) not in (float, int)
        or not 0 <= strength <= 100
        or type(weight) not in (float, int)
        or not 0 <= weight <= 1
    ):
        raise ValueError("invalid performance intensity")
    return {"emotion": mood, "intensity": round(weight * strength / 100, 4)}


def normalize_arc(value):
    """Accept ordered mood/strength pairs only, never raw TTS instructions."""
    if not isinstance(value, list) or not 2 <= len(value) <= 3:
        return None
    steps = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {"emotion", "intensity"}:
            return None
        try:
            _, mood, strength = validate_line("声", item["emotion"], item["intensity"])
        except (ValueError, TypeError):
            return None
        steps.append({"emotion": mood, "intensity": strength})
    return steps


def voice_fields(link, decision, library):
    # Older workers may already report drama-3 for unmodified voice notes.
    info = getattr(link, "info", {})
    if info.get("voice") == MOSS_MODEL or (
        info.get("voice") == DRAMA_MODEL and info.get("directed") is True
    ):
        expression = performance(decision, library)
        if info.get("provider") == "colab-l4":
            arc = normalize_arc(decision.get("voice_arc"))
            if arc:
                expression["voice_arc"] = arc
        return expression
    return {}


# Measured in the show's playback clock, not wall time or TTS request time.
RESET_MS = 6000


def continuous_drama(link):
    info = getattr(link, "info", {})
    return (
        info.get("voice") == DRAMA_MODEL
        and info.get("directed") is True
        and info.get("voice_continuity") == 1
    )


class DeliveryHistory:
    """Observe the presenter's playback receipt. No queued text crosses the wire."""

    def __init__(self):
        self.last = None

    def started(self, slot, epoch, receipt, expression):
        if expression.get("voice_arc"):
            expression = expression["voice_arc"][-1]
        self.last = (
            slot,
            epoch,
            receipt,
            ALIASES.get(expression["emotion"], expression["emotion"]),
            expression["intensity"],
        )

    def previous(self, slot, epoch, now, current):
        if self.last is None or self.last[:2] != (slot, epoch):
            return None
        _, _, receipt, mood, strength = self.last
        start = receipt.get("first_sound")
        if start is None or now < start:
            return None
        state = receipt.get("outcome")
        if state == "played":
            end = receipt.get("end")
            if end is None or end <= start or end > now:
                return None
            gap = round(1000 * (now - end))
        elif state == "started" and current and receipt.get("first_frame") is not None:
            # Prefetch while the screen is playing. Its epoch fences this job
            # too, so a cut/reset invalidates the prefetch without a retry.
            gap = 0
        else:
            return None
        if gap >= RESET_MS:
            return None
        return {"emotion": mood, "intensity": strength, "gap_ms": gap}
