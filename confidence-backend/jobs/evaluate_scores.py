"""Do VerboTech's scores agree with human coaches? Do they for everyone?

    python -m jobs.evaluate_scores ratings.csv

The CSV needs ``ai_score`` and ``coach_score`` columns (0-100) and may have a
``group`` column - accent, gender, microphone - to compare. Average several
coaches per answer before running this: one person's opinion is not a truth.
"""
from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from typing import Dict, List, Sequence, Tuple

import numpy as np
from scipy.stats import spearmanr

MIN_OVERALL = 100
MIN_GROUP = 20
TARGET_CORRELATION = 0.6
MAX_GROUP_GAP = 5.0


def summarise(pairs: Sequence[Tuple[float, float]]) -> Dict[str, float]:
    ai, coach = (np.array(col, dtype=float) for col in zip(*pairs))
    varied = len(pairs) > 2 and ai.std() > 0 and coach.std() > 0
    return {
        "n": len(pairs),
        "rank_correlation": float(spearmanr(ai, coach)[0]) if varied else float("nan"),
        "mean_abs_error": float(np.abs(ai - coach).mean()),
        "bias": float((ai - coach).mean()),  # positive: the AI is more generous
    }


def evaluate(rows: Sequence[Dict[str, str]]) -> Dict[str, object]:
    groups: Dict[str, List[Tuple[float, float]]] = defaultdict(list)
    pairs = []
    for row in rows:
        pair = (float(row["ai_score"]), float(row["coach_score"]))
        pairs.append(pair)
        if (row.get("group") or "").strip():
            groups[row["group"].strip()].append(pair)
    by_group = {name: summarise(p) for name, p in sorted(groups.items())}
    biases = [g["bias"] for g in by_group.values() if g["n"] >= MIN_GROUP]
    return {
        "overall": summarise(pairs),
        "groups": by_group,
        # The gap in *bias*, not in score: groups may genuinely differ in
        # skill, but the AI should be equally right about each of them.
        "bias_gap": max(biases) - min(biases) if len(biases) > 1 else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv")
    with open(parser.parse_args().csv, newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise SystemExit("No ratings in that file.")
    report = evaluate(rows)
    line = "{:<22}{:>6}{:>14}{:>12}{:>9}"
    print(line.format("", "n", "rank corr.", "avg error", "bias"))
    for name, s in [("ALL", report["overall"]), *report["groups"].items()]:
        print(line.format(name[:21], s["n"], f"{s['rank_correlation']:.2f}",
                          f"{s['mean_abs_error']:.1f}", f"{s['bias']:+.1f}"))
    overall, gap = report["overall"], report["bias_gap"]
    if overall["n"] < MIN_OVERALL:
        print(f"\nOnly {overall['n']} ratings: collect at least {MIN_OVERALL} before drawing conclusions.")
    elif not overall["rank_correlation"] >= TARGET_CORRELATION:
        print(f"\nBelow the {TARGET_CORRELATION} target: do not advertise the score as accurate.")
    else:
        print("\nScores rank answers much as the coaches do.")
    if gap is None:
        print(f"Fairness not assessed: needs two groups of {MIN_GROUP}+ ratings.")
    elif gap > MAX_GROUP_GAP:
        print(f"Unfair: the AI favours one group by {gap:.1f} points. Fix before launch.")
    else:
        print(f"Largest bias gap between groups: {gap:.1f} points.")


if __name__ == "__main__":
    main()
