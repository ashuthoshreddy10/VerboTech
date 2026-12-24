"""The consumer-facing summary of a scored session.

Phases 1-3 produce a lot of signal - blendshape behaviour, prosody, lexical
findings - and until now none of it reached the user. This assembles those
measurements into a short, quantified summary: what went well, what to work
on, and the number behind each claim.

It deviates from the schema sketched in ``docs/expression-analysis.md`` in one
way, deliberately. That sketch nested every signal again under `facial` /
`vocal` / `lexical` keys, which would have duplicated the whole `metrics`
block in every payload and created two places for the same number to drift.
What was actually missing was the *interpretation* layer - a version, a
summary, and an explicit statement of what was not measured - so that is what
this adds, and it points at `metrics` rather than copying it.

Every line is derived deterministically from the measurements. There is no
model call here: the coaching critique already costs one, and a summary that
can be recomputed from the signals is one that can be tested.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

SCHEMA_VERSION = "expression.v1"

# A component at or above this is worth telling someone about; at or below
# the lower bound it is worth working on. The band between them is ordinary
# and goes unmentioned, because a report that lists everything says nothing.
STRENGTH_AT = 90.0
FOCUS_AT = 65.0

# What this module measures, and what it refuses to. Shipped in the payload
# so an integrator cannot read an absent field as an unimplemented feature
# and "fix" it - the reasons are in docs/expression-analysis.md.
NOT_MEASURED = {
    "micro_expressions": "out_of_scope_sampling_rate",
    "personality_traits": "out_of_scope_by_design",
    "discrete_emotion": "out_of_scope_by_design",
    "deception": "out_of_scope_by_design",
}

_COMPONENT_LABELS = {
    ("acoustic", "pitch"): ("Varied, engaging pitch", "Flat, monotone delivery"),
    ("acoustic", "pace"): ("Well-paced", "Pace worth adjusting"),
    ("acoustic", "dynamics"): ("Good vocal dynamics", "Delivery flat in volume"),
    ("visual", "gaze"): ("Steady eye contact", "Often looking away"),
    ("visual", "expressiveness"): ("Animated expression", "Expression stays still"),
    ("visual", "steadiness"): ("Composed and steady", "Restless head movement"),
}

_LEXICAL_LABELS = {
    "fillers": ("", "Filler words"),
    "hedging": ("", "Hedging language"),
    "specificity": ("Concrete, specific detail", "Answer stays general"),
    "vocabulary": ("Varied vocabulary", "Repetitive vocabulary"),
    "ownership": ("", "Credits the team over yourself"),
    "structure": ("", "Answer structure incomplete"),
}

_CONTENT_CHECKS = {"specificity", "ownership", "structure"}


def _evidence(metrics: Dict[str, Any], key: str) -> Optional[str]:
    """A quantified phrase for a finding, or ``None`` if the number is absent.

    Naming the measurement is what makes a finding actionable: "monotone for
    41 s" can be worked on, "low expressiveness" cannot.
    """
    acoustic = (metrics.get("acoustic") or {}).get("signals") or {}
    visual = (metrics.get("visual") or {}).get("signals") or {}
    lexical = (metrics.get("lexical") or {}).get("signals") or {}

    if key == "pitch":
        v = acoustic.get("pitch_variability_st")
        mono = acoustic.get("monotone_seconds")
        if v is None:
            return None
        if mono:
            return f"{v} semitones of pitch movement, flat for {mono}s"
        return f"{v} semitones of pitch movement"
    if key == "pace":
        wpm = acoustic.get("speaking_rate_wpm")
        return f"{wpm:.0f} words per minute" if wpm else None
    if key == "dynamics":
        d = acoustic.get("loudness_variability_db")
        return f"{d} dB of variation in level" if d is not None else None
    if key == "gaze":
        g = visual.get("gaze_on_camera_pct")
        return f"on camera {g}% of the time" if g is not None else None
    if key == "expressiveness":
        v = visual.get("expression_variability")
        return f"expression variability {v}" if v is not None else None
    if key == "steadiness":
        m = visual.get("head_motion_deg_per_frame")
        return f"{m}deg of head movement per frame" if m is not None else None
    if key == "fillers":
        rate = lexical.get("filler_rate_per_min")
        examples = [e for e in (lexical.get("filler_examples") or []) if e]
        if not lexical.get("filler_count"):
            return None
        shown = ", ".join(f'"{e}"' for e in examples[:3])
        return f"{rate}/min" + (f" - {shown}" if shown else "")
    if key == "hedging":
        n = lexical.get("hedge_count")
        examples = lexical.get("hedge_examples") or []
        if not n:
            return None
        shown = ", ".join(f'"{e}"' for e in examples[:3])
        return f"{n} hedges" + (f" - {shown}" if shown else "")
    if key == "specificity":
        s = lexical.get("specificity_per_100_words")
        return f"{s} concrete references per 100 words" if s is not None else None
    if key == "vocabulary":
        d = (lexical.get("vocabulary_diversity") or {}).get("value")
        return f"vocabulary diversity {d}" if d is not None else None
    if key == "ownership":
        share = lexical.get("first_person_share")
        return f'"I" in {share:.0%} of personal references' if share is not None else None
    if key == "structure":
        star = lexical.get("star") or {}
        missing = star.get("missing") or []
        return f"missing: {', '.join(missing)}" if missing else None
    return None


def build_profile(
    metrics: Dict[str, Any],
    modalities: Dict[str, str],
    session_id: str = "",
    score_capped_by: Optional[str] = None,
    content_judged: bool = False,
) -> Dict[str, Any]:
    """Assemble the summary that the report screen reads.

    With ``content_judged`` the keyword checks on content stay silent. They look
    for set phrases, so they fault learner English for structure it has and
    praise detail that is not there, next to a judge who read the answer.
    """
    strengths: List[Dict[str, Any]] = []
    focus: List[Dict[str, Any]] = []

    for (modality, component), (good, bad) in _COMPONENT_LABELS.items():
        if modalities.get({"acoustic": "acoustic", "visual": "vision"}[modality]) != "available":
            continue
        value = ((metrics.get(modality) or {}).get("components") or {}).get(component)
        if value is None:
            continue
        entry = {
            "signal": component,
            "modality": modality,
            "value": value,
            "evidence": _evidence(metrics, component),
        }
        if value >= STRENGTH_AT:
            strengths.append({**entry, "label": good})
        elif value <= FOCUS_AT:
            focus.append({**entry, "label": bad})

    if modalities.get("lexical") == "available":
        adjustments = (metrics.get("lexical") or {}).get("adjustments") or {}
        for key, delta in adjustments.items():
            if content_judged and key in _CONTENT_CHECKS:
                continue
            good, bad = _LEXICAL_LABELS.get(key, ("", key))
            entry = {
                "signal": key,
                "modality": "lexical",
                "value": delta,
                "evidence": _evidence(metrics, key),
            }
            if delta > 0 and good:
                strengths.append({**entry, "label": good})
            elif delta < 0 and bad:
                focus.append({**entry, "label": bad})

    # Worst first, so the report leads with what is worth changing.
    focus.sort(key=lambda e: e["value"])
    strengths.sort(key=lambda e: -e["value"])

    return {
        "schema_version": SCHEMA_VERSION,
        "session_id": session_id,
        "headline": _headline(strengths, focus, score_capped_by),
        "strengths": strengths[:3],
        "focus_areas": focus[:3],
        "measured": [name for name, state in modalities.items() if state == "available"],
        "not_measured": {
            **NOT_MEASURED,
            **{
                name: "not_measured_this_session"
                for name, state in modalities.items()
                if state != "available"
            },
        },
    }


def _headline(
    strengths: List[Dict[str, Any]],
    focus: List[Dict[str, Any]],
    score_capped_by: Optional[str],
) -> str:
    """One sentence, leading with whatever matters most.

    Relevance outranks delivery: answering a different question well is the
    single most important thing to tell someone, and saying "great pacing"
    first would bury it.
    """
    if score_capped_by == "off_topic":
        return "This answered a different question - the delivery was assessed, the content did not address the prompt."
    if score_capped_by == "partially_off_topic":
        return "This only partly addressed the question; being specific about your own experience will raise the score."

    if strengths and focus:
        return f"{strengths[0]['label']}, but {focus[0]['label'].lower()}."
    if focus:
        return f"Main thing to work on: {focus[0]['label'].lower()}."
    if strengths:
        return f"{strengths[0]['label']}, with nothing standing out to fix."
    return "Delivered steadily, with nothing standing out either way."
