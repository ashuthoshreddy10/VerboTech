"""Turn stored sessions into "what should I practise next?". Pure functions."""
from __future__ import annotations

from statistics import mean
from typing import Any, Dict, List, Optional, Sequence

SKILL_LABELS = {
    "relevance": "Answering the question",
    "structure": "Structure",
    "specificity": "Specific detail",
    "impact": "Showing impact",
    "clarity": "Clarity",
    "reasoning": "Reasoning",
    "evidence": "Evidence",
    "explanation": "Explaining",
    "organization": "Order of ideas",
    "conciseness": "Conciseness",
    "correctness": "Factual accuracy",
    "delivery": "Vocal delivery",
    "fluency": "Flow and pauses",
    "language": "Word choice",
    "presence": "On-camera presence",
}

# (what to do, which question category rehearses it)
DRILLS = {
    "relevance": ("Repeat the question in your first sentence, then answer it directly.", "personal"),
    "structure": ("Tell one story in four parts: situation, task, action, result.", "behavioral"),
    "specificity": ("Name one project, one decision and one number in every answer.", "behavioral"),
    "impact": ("End on what changed because of you, not on what you did.", "leadership"),
    "clarity": ("Explain it for someone outside your field, one idea per sentence.", "pitch"),
    "reasoning": ("After each decision say 'because', and finish the sentence.", "behavioral"),
    "evidence": ("Back each claim once: an example, a number or something you saw happen.", "behavioral"),
    "explanation": ("Explain one term you used as if to a friend from another field.", "pitch"),
    "organization": ("Say how many points you have, then make them in that order.", "situational"),
    "conciseness": ("Give the same answer again in half the time.", "pitch"),
    "correctness": ("Say what you are sure of, and mark the rest as something you would check.", "growth"),
    "delivery": ("Stress the key word in each sentence and let your pitch move.", "pitch"),
    "fluency": ("Pause at the end of a sentence, not in the middle of one.", "casual"),
    "language": ("Swap 'I think' and 'kind of' for a plain statement.", "self_evaluation"),
    "presence": ("Put the camera at eye height and speak to the lens.", "personal"),
}

RECENT = 5
MIN_FOR_TREND = 4


def skill_summary(history: Sequence[Dict[str, float]]) -> List[Dict[str, Any]]:
    """Recent average per skill, oldest session first in ``history``.

    ``change`` compares the recent half with the earlier half, and is ``None``
    until there are enough sessions for a difference to mean anything.
    """
    out = []
    for skill, label in SKILL_LABELS.items():
        values = [float(s[skill]) for s in history if isinstance(s.get(skill), (int, float))]
        if not values:
            continue
        change: Optional[float] = None
        if len(values) >= MIN_FOR_TREND:
            half = min(RECENT, len(values) // 2)
            change = round(mean(values[-half:]) - mean(values[:half]), 1)
        out.append(
            {
                "skill": skill,
                "label": label,
                "score": round(mean(values[-RECENT:]), 1),
                "change": change,
                "samples": len(values),
            }
        )
    return sorted(out, key=lambda item: item["score"])


def recommendation(summary: Sequence[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """The weakest measured skill and the drill for it."""
    if not summary:
        return None
    weakest = summary[0]
    tip, category = DRILLS[weakest["skill"]]
    return {
        "skill": weakest["skill"],
        "label": weakest["label"],
        "tip": tip,
        "category": category,
    }


def progress(scores: Sequence[float]) -> Dict[str, Optional[float]]:
    """First three sessions against the latest three, without overlap."""
    if not scores:
        return {"latest": None, "change": None}
    latest = mean(scores[-3:])
    change = round(latest - mean(scores[:3]), 1) if len(scores) >= 6 else None
    return {"latest": round(latest, 1), "change": change}
