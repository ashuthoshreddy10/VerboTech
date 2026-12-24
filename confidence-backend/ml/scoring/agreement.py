"""How well do raters agree with each other, and does the AI agree with them?"""
from __future__ import annotations

from collections import defaultdict
from statistics import mean
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from scipy.stats import spearmanr

LEVELS = 5
# Below this many answers, each rated by two or more people, an agreement figure
# is mostly noise, so none is given. A gap this wide between raters is a disagreement.
MIN_ITEMS, MIN_RATERS, MIN_GROUP = 50, 2, 15
DISAGREE = 2


def weighted_kappa(a: Sequence[int], b: Sequence[int], levels: int = LEVELS) -> Optional[float]:
    """Quadratic weighted kappa: agreement beyond chance on an ordered scale."""
    if len(a) < 2 or len(a) != len(b):
        return None
    observed = np.zeros((levels, levels))
    for x, y in zip(a, b):
        observed[int(x), int(y)] += 1
    weights = np.array([[(i - j) ** 2 for j in range(levels)] for i in range(levels)], dtype=float)
    chance = np.outer(observed.sum(1), observed.sum(0)) / observed.sum()
    expected = (weights * chance).sum()
    return float(1 - (weights * observed).sum() / expected) if expected else None


def rater_reliability(ratings: Mapping[str, Mapping[str, int]]) -> Optional[float]:
    """Mean pairwise kappa. ``ratings`` maps item to {rater: level}."""
    pairs: Dict[Tuple[str, str], List[Tuple[int, int]]] = defaultdict(list)
    for by_rater in ratings.values():
        names = sorted(by_rater)
        for i, first in enumerate(names):
            for second in names[i + 1 :]:
                pairs[(first, second)].append((by_rater[first], by_rater[second]))
    kappas = [k for p in pairs.values() if len(p) >= 5 and (k := weighted_kappa(*zip(*p))) is not None]
    return mean(kappas) if kappas else None


def calibration_error(ai: Sequence[float], human: Sequence[float], bins: int = 5) -> Optional[float]:
    """Average gap between AI and human score within bands of the AI score."""
    if not ai:
        return None
    x, y = np.asarray(ai, float), np.asarray(human, float)
    band = np.minimum((x / 100 * bins).astype(int), bins - 1)
    return float(sum(
        (band == b).mean() * abs(x[band == b].mean() - y[band == b].mean()) for b in range(bins) if (band == b).any()
    ))


def compare(ai: Mapping[str, float], human: Mapping[str, float]) -> Dict[str, Any]:
    """Both 0-100, by item."""
    keys = [k for k in human if k in ai]
    x, y = [ai[k] for k in keys], [human[k] for k in keys]
    varied = len(keys) > 2 and len(set(x)) > 1 and len(set(y)) > 1
    to_level = lambda v: int(round(v / 25))  # noqa: E731
    return {
        "n": len(keys),
        "rank_correlation": float(spearmanr(x, y)[0]) if varied else None,
        "kappa": weighted_kappa([to_level(v) for v in x], [to_level(v) for v in y]) if keys else None,
        "mean_abs_error": mean(abs(a - b) for a, b in zip(x, y)) if keys else None,
        "bias": mean(a - b for a, b in zip(x, y)) if keys else None,
        "calibration_error": calibration_error(x, y),
    }


def report(items: Sequence[Mapping[str, Any]], ratings: Sequence[Mapping[str, Any]], criteria: Sequence[str]) -> Dict[str, Any]:
    """``items``: id, ai {criterion: 0-100}, group, condition. ``ratings``: item, rater, scores.

    Only answers rated by at least two people count. A criterion without enough
    of them reports how many it has and nothing else.
    """
    out: Dict[str, Any] = {"items": len(items), "raters": len({r["rater"] for r in ratings}), "criteria": {}}
    for name in criteria:
        human: Dict[str, Dict[str, int]] = defaultdict(dict)
        for r in ratings:
            if name in r["scores"]:
                human[r["item"]][r["rater"]] = r["scores"][name]
        human = {item: v for item, v in human.items() if len(v) >= MIN_RATERS}
        average = {item: mean(v.values()) * 25.0 for item, v in human.items()}
        ai = {i["id"]: i["ai"][name] for i in items if (i.get("ai") or {}).get(name) is not None}
        n = len(set(ai) & set(average))
        if n < MIN_ITEMS:
            out["criteria"][name] = {"n": n, "enough": False}
            continue
        entry = {"enough": True, "human_agreement": rater_reliability(human), **compare(ai, average)}
        for field in ("group", "condition"):
            split = {}
            for value in sorted({i.get(field) or "" for i in items} - {""}):
                ids = {i["id"] for i in items if i.get(field) == value}
                part = compare({k: v for k, v in ai.items() if k in ids}, average)
                if part["n"] >= MIN_GROUP:
                    split[value] = part
            entry[f"by_{field}"] = split
            biases = [p["bias"] for p in split.values()]
            # The gap in bias, not in score: groups may differ in skill, but the
            # AI should be equally right about each of them.
            entry[f"{field}_bias_gap"] = max(biases) - min(biases) if len(biases) > 1 else None
        out["criteria"][name] = entry
    out["enough"] = bool(out["criteria"]) and all(c["enough"] for c in out["criteria"].values())
    return out


def disagreements(ratings: Sequence[Mapping[str, Any]], gap: int = DISAGREE) -> List[Dict[str, Any]]:
    """Where people differ by ``gap`` levels or more, widest first.

    Listed so somebody can look at the answer or the rubric. The ratings
    themselves stay as they were given.
    """
    by: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(dict)
    for r in ratings:
        for name, level in r["scores"].items():
            by[(r["item"], name)][r["rater"]] = level
    out = [
        {"item": item, "criterion": name, "levels": dict(sorted(v.items())), "gap": max(v.values()) - min(v.values())}
        for (item, name), v in by.items() if len(v) >= 2
    ]
    return sorted((d for d in out if d["gap"] >= gap), key=lambda d: (-d["gap"], d["item"], d["criterion"]))
