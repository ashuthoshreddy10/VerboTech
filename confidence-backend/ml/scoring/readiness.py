"""Scoring version 2: separate dimensions, content first, uncertainty shown.

Version 1 added everything into one weighted mean in which delivery carried
about 69% of a video answer, word count carried 9%, and structure, specificity,
impact and clarity carried nothing. It is still computed and stored beside the
new score, so progress across the change can be followed.

THE WEIGHTS BELOW ARE EDITORIAL. They say what the product considers important
and have not been fitted to, or validated against, human interviewers. That is
what ``jobs/benchmark.py`` is for, and until it has been run every score carries
``validated: false``. See docs/scoring.md before changing a number here, and
raise SCORE_VERSION when you do.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

SCORE_VERSION = 2
VALIDATED = False

DIMENSIONS: Dict[str, Dict[str, Any]] = {
    "answer": {
        "label": "Answer intelligence",
        "parts": {
            "relevance": 0.22, "reasoning": 0.20, "evidence": 0.16, "specificity": 0.12,
            "impact": 0.12, "structure": 0.08,
            # Only for questions with a checkable answer; otherwise left out
            # and the rest renormalised.
            "correctness": 0.10,
        },
    },
    "communication": {
        "label": "Communication quality",
        "parts": {"clarity": 0.35, "explanation": 0.25, "organization": 0.20, "conciseness": 0.20},
    },
    "delivery": {
        "label": "Delivery quality",
        "parts": {"pace": 0.35, "pauses": 0.25, "fillers": 0.20, "vocal_variety": 0.20},
    },
}
# How the per-answer number is put together. Adaptive thinking and recovery are
# not here because one answer cannot show them; they come from training runs.
OVERALL = {"answer": 0.60, "communication": 0.25, "delivery": 0.15}

# Said out loud in the payload, so an absent field is not taken for a bug.
NOT_SCORED = {
    "articulation": "The only cheap proxy is speech-recognition confidence, which marks down accents.",
    "visual": "Eye contact and expression are shown but not scored: they vary with culture, disability and camera position.",
    "answer_length": "Longer is not better.",
}

# Half-width of the range shown around a score. The first number is the spread
# of the same answers judged under small transcript changes, measured by
# evals/run_live.py; the rest widen it when less was measured.
JUDGE_SPREAD = 6.0
MISSING_DIMENSION_SPREAD = 5.0


def _filler_score(rate: Optional[float]) -> Optional[float]:
    """Full marks up to 3 a minute, which is ordinary speech; never below 40."""
    if rate is None:
        return None
    return max(40.0, min(100.0, 100.0 - max(0.0, rate - 3.0) * 5.0))


def delivery_parts(metrics: Mapping[str, Any], fluency: Optional[float]) -> Dict[str, Optional[float]]:
    acoustic = (metrics.get("acoustic") or {}).get("components") or {}
    lexical = (metrics.get("lexical") or {}).get("signals") or {}
    variety = [acoustic[k] for k in ("pitch", "dynamics") if isinstance(acoustic.get(k), (int, float))]
    return {
        "pace": acoustic.get("pace"),
        "pauses": fluency,
        "fillers": _filler_score(lexical.get("filler_rate_per_min")),
        "vocal_variety": sum(variety) / len(variety) if variety else None,
    }


def _dimension(name: str, values: Mapping[str, Any]) -> Dict[str, Any]:
    spec = DIMENSIONS[name]
    parts = [
        {"name": part, "score": round(float(values[part]), 1), "weight": weight}
        for part, weight in spec["parts"].items()
        if isinstance(values.get(part), (int, float))
    ]
    total = sum(p["weight"] for p in parts)
    return {
        "name": name,
        "label": spec["label"],
        "score": round(sum(p["score"] * p["weight"] for p in parts) / total, 1) if total else None,
        "parts": [{**p, "weight": round(p["weight"] / total, 3)} for p in parts],
        "missing": [part for part in spec["parts"] if not isinstance(values.get(part), (int, float))],
    }


def score_answer(
    metrics: Mapping[str, Any],
    rubric: Mapping[str, float],
    relevance: Optional[float],
    fluency: Optional[float],
) -> Dict[str, Any]:
    """The three dimensions one answer can show, and one number with a range."""
    dimensions = [
        _dimension("answer", {**rubric, "relevance": relevance}),
        _dimension("communication", rubric),
        _dimension("delivery", delivery_parts(metrics, fluency)),
    ]
    # Without a relevance judgement nothing in the content can be trusted.
    if relevance is None:
        for dimension in dimensions[:2]:
            dimension.update(score=None, parts=[], missing=list(DIMENSIONS[dimension["name"]]["parts"]))
    present = [d for d in dimensions if d["score"] is not None]
    total = sum(OVERALL[d["name"]] for d in present)
    overall = sum(d["score"] * OVERALL[d["name"]] for d in present) / total if total else None
    return {
        "version": SCORE_VERSION,
        "validated": VALIDATED,
        "overall": overall,
        "spread": JUDGE_SPREAD + MISSING_DIMENSION_SPREAD * (len(dimensions) - len(present)),
        "dimensions": dimensions,
        "not_scored": NOT_SCORED,
    }


def score_range(score: float, spread: float) -> List[int]:
    return [int(max(0, round(score - spread))), int(min(100, round(score + spread)))]
