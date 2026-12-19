"""When a card comes back. The same rules as StarkStudy (src/data/scheduler.ts), so both apps agree.

Times are milliseconds, as they are there.
"""
from __future__ import annotations

import math
from typing import Literal, TypedDict

DAY = 86_400_000
RELEARN = 10 * 60_000
Grade = Literal[0, 1, 2, 3]  # again, hard, good, easy


class Srs(TypedDict):
    ease: float
    ivl: int  # days; 0 means minutes
    due: int
    reps: int
    lapses: int
    first: int


def _round(value: float) -> int:
    """JavaScript's Math.round. Python rounds halves to the even neighbour."""
    return math.floor(value + 0.5)


def grade(prev: Srs | None, g: Grade, now: int) -> Srs:
    ease = prev["ease"] if prev else 2.5
    ivl = prev["ivl"] if prev else 0
    lapses = prev["lapses"] if prev else 0
    seen = {"reps": (prev["reps"] if prev else 0) + 1, "first": prev["first"] if prev else now}
    if g == 0:
        return {"ease": max(1.3, ease - 0.2), "ivl": 0, "due": now + RELEARN, "lapses": lapses + 1, **seen}
    if g == 1:
        days = 1 if ivl == 0 else max(1, _round(ivl * 1.2))
        ease = max(1.3, ease - 0.15)
    elif g == 2:
        days = 1 if ivl == 0 else _round(ivl * ease)
    else:
        days = 3 if ivl == 0 else _round(ivl * ease * 1.3)
        ease = min(3.2, ease + 0.05)
    days = min(365, days)
    return {"ease": ease, "ivl": days, "due": now + days * DAY, "lapses": lapses, **seen}
