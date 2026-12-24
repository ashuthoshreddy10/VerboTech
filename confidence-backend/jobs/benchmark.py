"""The human-rating benchmark.

    python -m jobs.benchmark import evals/benchmark_items.json   # add answers
    python -m jobs.benchmark score                               # add the AI's scores
    python -m jobs.benchmark report                              # compare with people

Between "score" and "report", people named in BENCHMARK_RATERS rate the answers
at /benchmark. A file is a list of {id, question, transcript, group, condition}.
Never import a real person's answer without their written permission, and take
out names first: the import refuses emails and phone numbers but cannot
recognise a name.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re

from db import BenchmarkItem, BenchmarkRating, init_db, session_scope
from ml.scoring.agreement import report
from ml.scoring.readiness import SCORE_VERSION

_CONTACT = re.compile(r"[\w.+-]+@[\w-]+\.\w+|(?:\+?\d[\s-]?){9,}")
# What the AI calls each thing people rate. Adaptability and recovery need an
# exercise, so there is no AI number for them on a single answer.
FROM_AI = {
    "relevance": "relevance", "reasoning": "reasoning", "evidence": "evidence",
    "structure": "structure", "specificity": "specificity", "communication": "clarity",
}


def import_items(path: str) -> int:
    with open(path, encoding="utf-8") as handle:
        items = json.load(handle)
    for item in items:
        if _CONTACT.search(f"{item['question']} {item['transcript']}"):
            raise SystemExit(f"{item['id']} contains an email address or phone number. Remove it first.")
    with session_scope() as db:
        for item in items:
            db.merge(BenchmarkItem(
                id=item["id"], dataset=item.get("dataset", "default"), question=item["question"],
                transcript=item["transcript"], language_group=item.get("group"), condition=item.get("condition"),
            ))
    return len(items)


async def score_items() -> int:
    from ml.llm.assessment import assess_answer

    with session_scope() as db:
        todo = [
            (i.id, i.question, i.transcript) for i in db.query(BenchmarkItem).all()
            if not i.ai_scores_json or i.score_version != SCORE_VERSION
        ]
    done = 0
    for item_id, question, transcript in todo:
        got = await assess_answer(question, transcript)
        if got is None:
            continue
        scores = {"relevance": got.relevance, **got.rubric}
        with session_scope() as db:
            row = db.query(BenchmarkItem).filter(BenchmarkItem.id == item_id).one()
            row.ai_scores_json, row.score_version = json.dumps(scores), SCORE_VERSION
        done += 1
    return done


def build_report() -> dict:
    with session_scope() as db:
        items = []
        for i in db.query(BenchmarkItem).filter(BenchmarkItem.score_version == SCORE_VERSION).all():
            ai = json.loads(i.ai_scores_json or "{}")
            items.append({"id": i.id, "group": i.language_group, "condition": i.condition,
                          "ai": {name: ai.get(key) for name, key in FROM_AI.items()}})
        ratings = [
            {"item": r.item_id, "rater": r.user_id, "scores": json.loads(r.scores_json)}
            for r in db.query(BenchmarkRating).all()
        ]
    return report(items, ratings, list(FROM_AI))


def show(result: dict) -> None:
    def cell(value) -> str:
        return "-" if value is None else f"{value:.2f}"

    print(f"{result['items']} answers, {result['raters']} raters\n")
    line = "{:<15}{:>5}{:>12}{:>10}{:>11}{:>9}{:>9}{:>12}"
    print(line.format("", "n", "people agree", "AI kappa", "rank corr.", "error", "bias", "language gap"))
    for name, c in result["criteria"].items():
        print(line.format(name, c["n"], cell(c["human_agreement"]), cell(c["kappa"]), cell(c["rank_correlation"]),
                          cell(c["mean_abs_error"]), cell(c["bias"]), cell(c["group_bias_gap"])))
    if not result["enough"]:
        print("\nToo few ratings to conclude anything: at least 50 answers and 2 raters are needed.")
    else:
        print("\nThe AI cannot be expected to agree with people more than they agree with each other. "
              "Compare the AI kappa with the 'people agree' column, not with 1.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("import").add_argument("path")
    sub.add_parser("score")
    sub.add_parser("report").add_argument("--json", action="store_true")
    args = parser.parse_args()
    init_db()
    if args.command == "import":
        print(f"{import_items(args.path)} answers imported.")
    elif args.command == "score":
        print(f"{asyncio.run(score_items())} answers scored.")
    else:
        result = build_report()
        print(json.dumps(result, indent=2)) if args.json else show(result)


if __name__ == "__main__":
    main()
