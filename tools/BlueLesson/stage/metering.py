"""Private call accounting. Missing prices and overlapping quotas are not zero."""

from dataclasses import dataclass, asdict
from decimal import Decimal
import math
import re


def number(value):
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


def readings(turns):
    rows = [r for t in turns for r in t.get("quota", [])]
    totals = {
        "observations": len(rows),
        "overlapping": sum(bool(r.get("overlap")) for r in rows),
    }
    for name in ("weekly", "five_hour"):
        values = [r.get(name + "_pp") for r in rows if not r.get("overlap")]
        usable = [x for x in values if number(x)]
        totals[name] = dict(
            first_before=rows[0].get("before", {}).get(name) if rows else None,
            last_after=rows[-1].get("after", {}).get(name) if rows else None,
            measured_pp=round(sum(usable), 6) if usable else None,
            measured_calls=len(usable),
        )
    return totals


@dataclass(frozen=True)
class Budget:
    currency: str = ""
    amount: float | None = None
    chars: int | None = None
    weekly: float | None = None
    five_hour: float | None = None

    def __post_init__(self):
        if self.amount is not None:
            if (
                not number(self.amount)
                or not self.amount
                or not re.fullmatch("[A-Z]{3}", self.currency)
            ):
                raise ValueError("expected CURRENCY and positive model amount")
        elif self.currency:
            raise ValueError("missing amount")
        if self.chars is not None and (type(self.chars) is not int or self.chars < 1):
            raise ValueError("positive character limit required")
        for reserve in (self.weekly, self.five_hour):
            if reserve is not None and (not number(reserve) or reserve > 100):
                raise ValueError("reserve must be between 0 and 100")

    @classmethod
    def from_args(cls, args):
        cost = getattr(args, "model_limit", None)
        return cls(
            cost[0].upper() if cost else "",
            float(cost[1]) if cost else None,
            getattr(args, "voice_limit", None),
            getattr(args, "weekly_reserve", None),
            getattr(args, "five_hour_reserve", None),
        )

    def settings(self):
        return {k: v for k, v in asdict(self).items() if v is not None and v != ""}

    def reason(self, turns, pending=0):
        """Check between requests. A completed model call can cross its threshold."""
        if self.chars is not None:
            used = sum(t.get("voice_chars", 0) for t in turns)
            if used >= self.chars or used + pending > self.chars:
                return "voice_characters"
        if self.amount is not None:
            total = Decimal(0)
            for t in turns:
                price = t.get("cost") or {}
                if price.get("currency") != self.currency or not number(
                    price.get("amount")
                ):
                    return "model_price_unknown"
                total += Decimal(str(price["amount"]))
            if total >= Decimal(str(self.amount)):
                return "model_cost"
        if turns:
            rows = turns[-1].get("quota") or [{}]
            for name, reserve in (
                ("weekly", self.weekly),
                ("five_hour", self.five_hour),
            ):
                if reserve is not None:
                    value = rows[-1].get("after", {}).get(name)
                    if not number(value) or value > 100:
                        return name + "_unknown"
                    if value <= reserve:
                        return name + "_reserve"
        return None


def distribution(samples):
    known = sorted(x for x in samples if number(x))

    def pct(q):
        return round(known[math.ceil(len(known) * q) - 1], 3) if known else None

    return {"samples": len(known), "median": pct(0.5), "p95": pct(0.95)}


def latency(turns):
    def gap(a, b):
        return (m[b] - m[a] for m in turns if number(m.get(a)) and number(m.get(b)))

    return dict(
        audience_to_selection=distribution(
            m["selected"] - m["received"]
            for m in turns
            if m.get("origin") == "audience"
        ),
        model_reply=distribution(m.get("model_s") for m in turns),
        voice_worker_first_pcm=distribution(m.get("first_pcm_s") for m in turns),
        voice_worker_complete=distribution(m.get("voice_s") for m in turns),
        local_play_queue=distribution(gap("ready", "first_sound")),
        selection_to_local_start=distribution(gap("selected", "first_sound")),
        local_playback=distribution(gap("first_sound", "end")),
        viewer=None,
    )
