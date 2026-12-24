"""A person's own speaking habits, worked out from their own answers.

Plain statistics on purpose. Every pattern is a comparison somebody could check
by hand, it states how many answers it rests on, and it is only shown when a
permutation test says that shuffling the labels would rarely produce it.
"""
from __future__ import annotations

import random
from collections import Counter, defaultdict
from statistics import median
from typing import Any, Dict, List, Mapping, Optional, Sequence

MIN_ANSWERS = 5
MIN_GROUP = 3
MAX_P = 0.10

# feature: (label, unit, whether more is better / worse / neither)
FEATURES = {
    "words": ("Answer length", "words", 0),
    "wpm": ("Speaking pace", "words a minute", 0),
    "pauses_per_min": ("Pauses", "a minute", -1),
    "hesitations_per_min": ("Long mid-sentence pauses", "a minute", -1),
    "filler_rate": ("Filler words", "a minute", -1),
    "hedging": ("Hedging", "per 100 words", -1),
    "specificity": ("Concrete details", "per 100 words", 1),
    "evidence": ("Supporting evidence", "of 100", 1),
    "reasoning": ("Reasoning", "of 100", 1),
    "structure": ("Structure", "of 100", 1),
    "relevance": ("Answering the question", "of 100", 1),
    "conciseness": ("Conciseness", "of 100", 1),
}

ADVICE = {
    "words": "Decide your last sentence before you start, and stop when you reach it.",
    "wpm": "Take one full breath before the first sentence, and again before the example.",
    "pauses_per_min": "Say the headline of your answer first, so the next sentence has somewhere to go.",
    "hesitations_per_min": "Practise the first two sentences for this kind of question until they come without thinking.",
    "filler_rate": "Let the gap be silent. A one-second pause sounds considered.",
    "hedging": "Drop \u2018I think\u2019 from statements about your own work.",
    "specificity": "Pick one project and one number before you start speaking.",
    "evidence": "Use claim, evidence, conclusion: say it, prove it once, then say what it means.",
    "reasoning": "After every decision, say \u2018because\u2019 and finish the sentence.",
    "structure": "Tell it in order: the situation, your task, what you did, what changed.",
    "relevance": "Repeat the key words of the question in your first sentence.",
    "conciseness": "Cut the background to one sentence.",
}


def features(result: Mapping[str, Any], duration_sec: float) -> Dict[str, Any]:
    """The numbers worth remembering from one scored answer."""
    metrics = result.get("metrics") or {}
    speech = metrics.get("speech") or {}
    lexical = (metrics.get("lexical") or {}).get("signals") or {}
    acoustic = (metrics.get("acoustic") or {}).get("signals") or {}
    skills = result.get("skills") or {}
    minutes = max(duration_sec, 1.0) / 60.0
    hesitations = speech.get("hesitations")
    out = {
        "words": (metrics.get("semantic") or {}).get("word_count"),
        "wpm": acoustic.get("speaking_rate_wpm"),
        "pauses_per_min": round(speech["pause_count"] / minutes, 2) if speech.get("pause_count") is not None else None,
        "hesitations_per_min": (
            round(sum(bool(h.get("mid_sentence")) for h in hesitations) / minutes, 2)
            if hesitations is not None else None
        ),
        "filler_rate": lexical.get("filler_rate_per_min"),
        "hedging": lexical.get("hedging_per_100_words"),
        "specificity": lexical.get("specificity_per_100_words"),
        **{k: skills.get(k) for k in ("evidence", "reasoning", "structure", "relevance", "conciseness")},
    }
    clean = {k: round(float(v), 2) for k, v in out.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    clean["phrases"] = [*(lexical.get("filler_examples") or []), *(lexical.get("hedge_examples") or [])][:8]
    return clean


def _permutation_p(a: Sequence[float], b: Sequence[float], rounds: int = 1000) -> float:
    """How often random labels give a gap in medians at least this large."""
    observed = abs(median(a) - median(b))
    pool, n = [*a, *b], len(a)
    rng = random.Random(0)
    hits = 0
    for _ in range(rounds):
        rng.shuffle(pool)
        hits += abs(median(pool[:n]) - median(pool[n:])) >= observed - 1e-9
    return (hits + 1) / (rounds + 1)


def _confidence(n: int, p: float) -> str:
    if n >= 20 and p <= 0.01:
        return "high"
    return "medium" if n >= 10 and p <= 0.05 else "low"


def _series(rows: Sequence[Mapping[str, Any]], name: str) -> List[float]:
    return [r["features"][name] for r in rows if isinstance(r["features"].get(name), (int, float))]


def baselines(rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for name, (label, unit, _) in FEATURES.items():
        values = sorted(_series(rows, name))
        if len(values) < MIN_ANSWERS:
            continue
        out.append({
            "feature": name, "label": label, "unit": unit, "typical": round(median(values), 1),
            "low": round(values[len(values) // 4], 1), "high": round(values[(3 * len(values)) // 4], 1),
            "samples": len(values),
        })
    return out


def contexts(rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Kinds of question where this person does something different from usual."""
    by_category = defaultdict(list)
    for row in rows:
        by_category[row.get("category") or "general"].append(row)
    found = []
    for category, group in by_category.items():
        others = [r for r in rows if (r.get("category") or "general") != category]
        for name, (label, unit, direction) in FEATURES.items():
            here, elsewhere = _series(group, name), _series(others, name)
            if len(here) < MIN_GROUP or len(elsewhere) < MIN_GROUP:
                continue
            a, b = median(here), median(elsewhere)
            # Too small to notice, however consistent.
            if abs(a - b) < max(0.15 * abs(b), 0.5):
                continue
            p = _permutation_p(here, elsewhere)
            if p > MAX_P:
                continue
            worse = (a < b) if direction > 0 else (a > b) if direction < 0 else None
            found.append({
                "category": category, "feature": name, "label": label, "unit": unit,
                "here": round(a, 1), "usual": round(b, 1), "samples": len(here), "compared_with": len(elsewhere),
                "worse": worse, "confidence": _confidence(len(here) + len(elsewhere), p),
            })
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(found, key=lambda f: (f["worse"] is not True, order[f["confidence"]], -f["samples"]))


def trends(rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Steady movement over the last 30 answers (Kendall's tau)."""
    from scipy.stats import kendalltau

    out = []
    for name, (label, unit, direction) in FEATURES.items():
        values = _series(rows[-30:], name)
        if len(values) < 8 or len(set(values)) < 3:
            continue
        tau, p = kendalltau(range(len(values)), values)
        if not p <= MAX_P:
            continue
        third = len(values) // 3
        before, after = median(values[:third]), median(values[-third:])
        if before == after:
            continue
        out.append({
            "feature": name, "label": label, "unit": unit, "before": round(before, 1), "after": round(after, 1),
            "samples": len(values), "confidence": _confidence(len(values), p),
            "improving": None if not direction else (after > before) == (direction > 0),
        })
    return out


def phrases(rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Fillers and hedges that turn up in at least a third of answers."""
    counts = Counter(p for r in rows for p in set(r["features"].get("phrases") or []))
    return [
        {"phrase": p, "answers": n, "of": len(rows)}
        for p, n in counts.most_common(6)
        if n >= 3 and n / len(rows) >= 1 / 3
    ]


def recommendations(found: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """At most three, each naming the pattern it comes from."""
    by_category = defaultdict(dict)
    for f in found:
        by_category[f["category"]][f["feature"]] = f
    out = []
    for category, items in by_category.items():
        longer = items.get("words")
        weaker = items.get("evidence") or items.get("specificity")
        if longer and longer["here"] > longer["usual"] and weaker and weaker["worse"]:
            out.append({
                "category": category, "features": ["words", weaker["feature"]],
                "text": f"answers get longer ({longer['here']:.0f} words against {longer['usual']:.0f}) "
                        f"while {weaker['label'].lower()} drops ({weaker['here']} against {weaker['usual']})",
                "advice": ADVICE["evidence"], "samples": min(longer["samples"], weaker["samples"]),
                "confidence": "low" if "low" in (longer["confidence"], weaker["confidence"]) else "medium",
            })
    used = {(o["category"], name) for o in out for name in o["features"]}
    for f in found:
        if f["worse"] and (f["category"], f["feature"]) not in used:
            out.append({
                "category": f["category"], "features": [f["feature"]],
                "text": f"{f['label'].lower()}: {f['here']} {f['unit']}, against {f['usual']} elsewhere",
                "advice": ADVICE[f["feature"]], "samples": f["samples"], "confidence": f["confidence"],
            })
    return out[:3]


def build(rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """``rows`` oldest first, each ``{"category", "features"}``."""
    enough = len(rows) >= MIN_ANSWERS
    found = contexts(rows) if enough else []
    return {
        "answers": len(rows), "needed": max(0, MIN_ANSWERS - len(rows)),
        "baselines": baselines(rows) if enough else [], "contexts": found[:8],
        "trends": trends(rows) if enough else [], "phrases": phrases(rows) if enough else [],
        "recommendations": recommendations(found),
    }


def hesitations(words: Optional[Sequence[Mapping[str, Any]]], threshold: float = 1.0) -> Optional[List[Dict[str, Any]]]:
    """Where somebody stopped, from word timings. ``None`` when there are none."""
    timed = [w for w in (words or []) if isinstance(w, dict) and w.get("start") is not None and w.get("end") is not None]
    if len(timed) < 2:
        return None
    out = []
    for i in range(1, len(timed)):
        gap = float(timed[i]["start"]) - float(timed[i - 1]["end"])
        if gap >= threshold:
            before = str(timed[i - 1].get("word") or "")
            out.append({
                "at": round(float(timed[i - 1]["end"]), 1), "seconds": round(gap, 1),
                "after": " ".join(str(w.get("word") or "") for w in timed[max(0, i - 5) : i]),
                "mid_sentence": not before.rstrip().endswith((".", "?", "!", ":", ";")),
            })
    return out[:30]
