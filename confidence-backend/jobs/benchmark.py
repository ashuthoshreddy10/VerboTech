"""The human-rating benchmark.

    python -m jobs.benchmark import evals/benchmark_items.json   # add answers
    python -m jobs.benchmark score                               # add the AI's scores
    python -m jobs.benchmark assign --per-answer 2               # share them out
    python -m jobs.benchmark status                              # how far people are
    python -m jobs.benchmark export ratings.csv                  # or .json
    python -m jobs.benchmark report                              # compare with people

Raters are people invited with ``python -m jobs.pilot invite ADDRESS --role
rater`` who have signed in once, plus any account ids in BENCHMARK_RATERS. They
rate at /benchmark. A file is a list of {id, question, transcript, group,
condition}. Never import a real person's answer without their written
permission, and take out names first: the import refuses emails and phone
numbers but cannot recognise a name.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
from collections import Counter

from dotenv import load_dotenv

load_dotenv()

from db import (  # noqa: E402
    BenchmarkAssignment, BenchmarkItem, BenchmarkRating, PilotMember, init_db, session_scope,
)
from ml.scoring.agreement import MIN_ITEMS, MIN_RATERS, disagreements, report  # noqa: E402
from ml.scoring.readiness import SCORE_VERSION  # noqa: E402

from routes.benchmark import RUBRIC  # noqa: E402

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


def current_raters(db) -> list:
    from routes.benchmark import raters

    invited = db.query(PilotMember.user_id).filter(
        PilotMember.role == "rater", PilotMember.revoked_at.is_(None), PilotMember.user_id.isnot(None)
    ).all()
    return sorted(raters() | {u for (u,) in invited})


def assign(per_answer: int) -> int:
    """Top every answer up to ``per_answer`` raters, least loaded first.

    Never takes an answer away from someone, so it can be run again when
    answers or raters are added.
    """
    with session_scope() as db:
        people = current_raters(db)
        if len(people) < per_answer:
            raise SystemExit(f"{per_answer} raters are needed for each answer and {len(people)} have signed in.")
        have = {(a.item_id, a.user_id) for a in db.query(BenchmarkAssignment).all()}
        load = Counter({p: 0 for p in people})
        load.update(u for _, u in have if u in load)
        added = 0
        for (item,) in db.query(BenchmarkItem.id).order_by(BenchmarkItem.id).all():
            missing = per_answer - sum((item, p) in have for p in people)
            free = sorted((p for p in people if (item, p) not in have), key=lambda p: (load[p], p))
            for person in free[:max(0, missing)]:
                db.add(BenchmarkAssignment(item_id=item, user_id=person))
                load[person] += 1
                added += 1
        return added


def _names(db) -> dict:
    """Raters as R1, R2, ... Exports and reports never name an account."""
    everyone = {u for (u,) in db.query(BenchmarkRating.user_id).distinct()}
    everyone |= {u for (u,) in db.query(BenchmarkAssignment.user_id).distinct()}
    return {u: f"R{n}" for n, u in enumerate(sorted(everyone), 1)}


def status() -> dict:
    with session_scope() as db:
        names = _names(db)
        given = Counter(names[u] for (u,) in db.query(BenchmarkAssignment.user_id).all())
        done = Counter(names[u] for (u,) in db.query(BenchmarkRating.user_id).all())
        each = Counter(i for (i,) in db.query(BenchmarkRating.item_id).all())
        return {
            "answers": db.query(BenchmarkItem.id).count(),
            "rated_twice": sum(n >= MIN_RATERS for n in each.values()), "needed": MIN_ITEMS,
            "raters": {n: {"assigned": given[n], "done": done[n]} for n in names.values()},
        }


def export(path: str) -> int:
    """Every rating as it was given, one row per rater and answer."""
    with session_scope() as db:
        names = _names(db)
        items = {i.id: i for i in db.query(BenchmarkItem).all()}
        rows = []
        for r in db.query(BenchmarkRating).order_by(BenchmarkRating.item_id, BenchmarkRating.id).all():
            item = items.get(r.item_id)
            ai = json.loads(item.ai_scores_json or "{}") if item else {}
            row = {"item": r.item_id, "dataset": item and item.dataset, "group": item and item.language_group,
                   "condition": item and item.condition, "rater": names[r.user_id], "note": r.note or ""}
            scores = json.loads(r.scores_json)
            for name in RUBRIC:
                row[name] = scores.get(name)
            # The AI's number is 0 to 100; people rate 0 to 4.
            for name, key in FROM_AI.items():
                row[f"ai_{name}"] = ai.get(key)
            row["ai_score_version"] = item and item.score_version
            rows.append(row)
    if path.lower().endswith(".json"):
        plain = [{"item": r["item"], "rater": r["rater"],
                  "scores": {n: r[n] for n in RUBRIC if r[n] is not None}} for r in rows]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"ratings": rows, "disagreements": disagreements(plain)}, handle, indent=2, ensure_ascii=False)
    else:
        with open(path, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["item", "rater"])
            writer.writeheader()
            writer.writerows({k: _cell(v) for k, v in row.items()} for row in rows)
    return len(rows)


def _cell(value):
    """A spreadsheet runs a cell that starts like a formula. Notes are typed by people."""
    return "'" + value if isinstance(value, str) and value[:1] in "=+-@\t\r" else value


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
        names = _names(db)
    ratings = [{**r, "rater": names[r["rater"]]} for r in ratings]
    return {**report(items, ratings, list(FROM_AI)), "disagreements": disagreements(ratings)}


def show(result: dict) -> None:
    def cell(value) -> str:
        return "-" if value is None else f"{value:.2f}"

    print(f"{result['items']} answers scored by the AI, {result['raters']} raters\n")
    line = "{:<15}{:>5}{:>14}{:>10}{:>12}{:>8}{:>8}{:>14}"
    print(line.format("", "n", "people agree", "AI kappa", "rank corr.", "error", "bias", "language gap"))
    for name, c in result["criteria"].items():
        print(line.format(name, c["n"], *(cell(c.get(k)) for k in (
            "human_agreement", "kappa", "rank_correlation", "mean_abs_error", "bias", "group_bias_gap"))))
    if not result["enough"]:
        print(f"\nNot enough ratings yet, so no agreement is given for the rows with dashes. Each needs "
              f"{MIN_ITEMS} answers rated by at least {MIN_RATERS} people.")
    else:
        print("\nThe AI cannot be expected to agree with people more than they agree with each other. "
              "Compare the AI kappa with the 'people agree' column, not with 1.")
    if result["disagreements"]:
        print(f"\n{len(result['disagreements'])} disagreements of two levels or more. The widest:")
        for d in result["disagreements"][:10]:
            print(f"  {d['item']:<28}{d['criterion']:<15}" + ", ".join(f"{k} {v}" for k, v in d["levels"].items()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("import").add_argument("path")
    sub.add_parser("score")
    sub.add_parser("assign").add_argument("--per-answer", type=int, default=MIN_RATERS)
    sub.add_parser("status")
    sub.add_parser("export").add_argument("path")
    sub.add_parser("report").add_argument("--json", action="store_true")
    args = parser.parse_args()
    init_db()
    if args.command == "import":
        print(f"{import_items(args.path)} answers imported.")
    elif args.command == "score":
        print(f"{asyncio.run(score_items())} answers scored.")
    elif args.command == "assign":
        print(f"{assign(args.per_answer)} assignments added.")
    elif args.command == "status":
        print(json.dumps(status(), indent=2))
    elif args.command == "export":
        print(f"{export(args.path)} ratings written to {args.path}.")
    else:
        result = build_report()
        print(json.dumps(result, indent=2)) if args.json else show(result)


if __name__ == "__main__":
    main()
