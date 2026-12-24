"""Estimate ability per skill from a handful of judged answers.

A one-parameter item-response model with a normal belief about ability, updated
once per answer (the approach behind Glicko ratings). Compared with the
alternatives: Bayesian knowledge tracing needs fitted learn, guess and slip
rates per skill, and calibrated item banks need hundreds of answers per
question. Neither exists here, because questions are written on the spot. This
works from the first answer and says how unsure it is.

The difficulty of each level is an assumption, not a measurement, so estimates
are for choosing the next question, not for comparing people.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

SKILLS = {
    "concepts": "Explaining ideas",
    "reasoning": "Justifying decisions",
    "evidence": "Backing up claims",
    "tradeoffs": "Weighing alternatives",
    "adaptability": "Adapting to change",
}

LEVELS: Dict[int, Dict[str, Any]] = {
    1: {"name": "Explain", "ask": "Explain one idea or something they have used, with one simple example.",
        "constraints": 0, "ambiguity": "none", "depth": 1},
    2: {"name": "Justify", "ask": "Explain why they chose or would choose it for a stated purpose.",
        "constraints": 1, "ambiguity": "none", "depth": 2},
    3: {"name": "Compare", "ask": "Compare it with a real alternative and say when each one wins.",
        "constraints": 1, "ambiguity": "low", "depth": 2},
    4: {"name": "Adapt", "ask": "Change one or two constraints and ask how their decision changes.",
        "constraints": 2, "ambiguity": "medium", "depth": 3},
    5: {"name": "Defend", "ask": "Raise the strongest expert objection to their position and ask them to defend or revise it.",
        "constraints": 2, "ambiguity": "high", "depth": 4},
}

PRIOR_MEAN, PRIOR_VAR = -0.5, 1.5
MIN_VAR, FORGET_PER_DAY = 0.08, 0.01


def difficulty(level: int) -> float:
    return (level - 3) * 0.9


def expected(mean: float, level: int) -> float:
    return 1.0 / (1.0 + math.exp(difficulty(level) - mean))


def update(mean: float, variance: float, level: int, outcome: float, days_since: float = 0.0) -> tuple[float, float]:
    """``outcome`` is 0 to 1. Old estimates loosen a little, so people can change."""
    variance = min(PRIOR_VAR, variance + FORGET_PER_DAY * max(0.0, days_since))
    p = expected(mean, level)
    new_variance = 1.0 / (1.0 / variance + p * (1.0 - p))
    return mean + new_variance * (outcome - p), max(MIN_VAR, new_variance)


def next_level(current: int, mean: float, last_outcome: Optional[float]) -> int:
    """The hardest level they have about an even chance at, one step at a time."""
    if last_outcome is None:
        target = max((lv for lv in LEVELS if expected(mean, lv) >= 0.5), default=1)
        return min(3, target)
    if last_outcome >= 0.7:
        return min(5, current + 1)
    if last_outcome <= 0.35:
        return max(1, current - 1)
    return current


def next_skill(beliefs: Mapping[str, Mapping[str, float]], recent: Sequence[str]) -> str:
    """Weak or uncertain skills first, but never the same one three times running."""
    blocked = recent[-1] if len(recent) >= 2 and recent[-1] == recent[-2] else None

    def need(skill: str) -> float:
        b = beliefs.get(skill) or {"mean": PRIOR_MEAN, "variance": PRIOR_VAR}
        return math.sqrt(b["variance"]) - b["mean"] - 0.6 * list(recent).count(skill)

    return max((s for s in SKILLS if s != blocked), key=need)


def describe(rows: Mapping[str, Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """For people: a level with a range, and no estimate at all until there is one."""
    out = []
    for skill, label in SKILLS.items():
        b = rows.get(skill)
        if not b or not b.get("observations"):
            out.append({"skill": skill, "label": label, "level": None, "low": None, "high": None,
                        "observations": 0, "confidence": "none"})
            continue

        def as_level(x: float) -> float:
            return round(max(1.0, min(5.0, x / 0.9 + 3)), 1)

        sd = math.sqrt(b["variance"])
        out.append({
            "skill": skill, "label": label, "level": as_level(b["mean"]),
            "low": as_level(b["mean"] - 1.28 * sd), "high": as_level(b["mean"] + 1.28 * sd),
            "observations": b["observations"],
            "confidence": "low" if b["observations"] < 5 else "medium" if b["observations"] < 15 else "high",
        })
    return out
