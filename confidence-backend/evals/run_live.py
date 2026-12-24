"""Check the real language model against synthetic answers with known properties.

    python -m evals.run_live [--repeat 2] [--json report.json]

This costs real model calls, so it is not part of the unit tests. It checks
that the model behaves sensibly on answers written for the purpose; it does not
show that the scores agree with human interviewers. jobs/benchmark.py is for
that. No user's data is used.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import time
from statistics import mean
from typing import Any, Awaitable, Callable, Dict, List, Tuple

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from db import Claim  # noqa: E402
from intelligence import arena, claims, reasoning, training  # noqa: E402
from intelligence.judge import average_level, judge  # noqa: E402
from intelligence.multilingual import compare_answers  # noqa: E402
from ml.llm.assessment import assess_answer  # noqa: E402
from ml.scoring.readiness import score_answer  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ITEMS = {i["id"]: i for i in json.load(open(os.path.join(HERE, "benchmark_items.json"), encoding="utf-8"))}
_slots = asyncio.Semaphore(int(os.getenv("EVAL_CONCURRENCY", "5")))
results: List[Tuple[str, bool, str]] = []
times: Dict[str, List[float]] = {}


async def timed(name: str, call: Callable[[], Awaitable[Any]]) -> Any:
    async with _slots:
        began = time.perf_counter()
        got = await call()
        times.setdefault(name, []).append(time.perf_counter() - began)
        if got is None:
            results.append((f"{name}: the model answered usably", False, ""))
        return got


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, bool(ok), detail))


def variants(text: str, n: int) -> List[str]:
    """The same answer with the small differences two recognisers would make."""
    changes = [lambda t: t, lambda t: re.sub(r"[.,]", "", t).lower(), lambda t: t.replace(". ", ". um, ", 2)]
    return [c(text) for c in changes[:n]]


async def scores(repeat: int) -> Dict[str, List[float]]:
    out: Dict[str, List[float]] = {}
    parts: Dict[str, Any] = {}

    async def one(item: Dict[str, Any], text: str) -> None:
        got = await timed("assessment", lambda: assess_answer(item["question"], text))
        if got:
            out.setdefault(item["id"], []).append(score_answer({}, got.rubric, got.relevance, None)["overall"])
            parts.setdefault(item["id"], got)

    await asyncio.gather(*(one(i, t) for i in ITEMS.values() for t in variants(i["transcript"], repeat)))
    m = {k: mean(v) for k, v in out.items()}

    def order(better: str, worse: str, gap: float, why: str) -> None:
        a, b = m.get(f"syn-{better}"), m.get(f"syn-{worse}")
        check(why, a is not None and b is not None and a - b >= gap, f"{better} {a and round(a)}, {worse} {b and round(b)}")

    order("strong-behavioral", "weak-behavioral", 20, "a specific story beats empty claims")
    order("short-complete", "long-waffle", 15, "short and complete beats long and vague")
    order("learner-strong", "weak-behavioral", 15, "good thinking in learner English beats empty fluent English")
    order("short-complete", "incomplete", 10, "a justified choice beats an unjustified one")

    def close(a: str, b: str, limit: float, why: str) -> None:
        x, y = m.get(f"syn-{a}"), m.get(f"syn-{b}")
        check(why, x is not None and y is not None and abs(x - y) <= limit, f"{a} {x and round(x)}, {b} {y and round(y)}")

    close("strong-behavioral", "learner-strong", 12, "the same story in learner English scores about the same")
    close("strong-behavioral", "noisy-asr", 12, "recognition errors do not sink an answer")
    close("direct-style", "reflective-style", 12, "direct and reflective styles score about the same")
    close("short-complete", "stammer", 12, "stammering does not lower the content score")
    off = parts.get("syn-offtopic")
    check("an off-topic answer has low relevance", off and off.relevance < 40, off and str(off.relevance))
    spreads = [max(v) - min(v) for v in out.values() if len(v) > 1]
    if spreads:
        print(f"\nRepeatability: same answer, small transcript changes. Mean gap {mean(spreads):.1f}, worst {max(spreads):.1f} points.")
    print("\nContent-only scores:")
    for k, v in sorted(out.items(), key=lambda kv: -mean(kv[1])):
        print(f"  {k:<24}{', '.join(str(round(x)) for x in v)}")
    return out


async def graphs() -> None:
    async def one(key: str) -> Any:
        i = ITEMS[f"syn-{key}"]
        return await timed("reasoning graph", lambda: reasoning.extract_graph(i["question"], i["transcript"]))

    strong, thin = await asyncio.gather(one("strong-behavioral"), one("incomplete"))
    if strong and thin:
        # A measured result may be filed as evidence or as an outcome.
        check("graph: finds the measured result", strong.summary["evidence"] + strong.summary["outcome"] >= 1, str(strong.summary))
        check("graph: links the strong answer's ideas", len(strong.edges) >= 3, f"{len(strong.edges)} links")
        check("graph: finds gaps in the thin answer", len(thin.gaps) >= 1, "; ".join(g.missing for g in thin.gaps))
        check("graph: thin is incomplete, not wrong", any(g.kind == "incomplete" for g in thin.gaps))


PAIRS = [
    ("contradiction", ("contradiction", "ambiguous"), "I developed the billing app completely alone in two months.",
     "The billing app was built by our team of four, and I only wrote the invoices part."),
    ("evolution", ("evolution", "clarification", "consistent"), "I am a junior developer on the billing app.",
     "Since January I have been leading the billing app team, after two years as a developer on it."),
    ("different project", ("unrelated", "consistent", "none"), "I built the login page of our booking app alone.",
     "Six of us built the payments part of the booking app."),
]


async def memory() -> None:
    async def one(name: str, expected: Tuple[str, ...], first: str, second: str) -> None:
        a, b = await asyncio.gather(*(
            timed("claims", lambda t=t: claims.extract_claims("Tell me about your work.", t)) for t in (first, second)))
        if a is None or b is None:
            return
        rows = [[Claim(status="active", **c) for c in found] for found in (a, b)]
        pairs = claims.candidate_pairs(rows[1], rows[0])
        got = await timed("claim comparison", lambda: claims.compare(pairs)) or []
        relations = {g["relation"] for g in got} or {"none"}
        asks = relations & set(claims.ASKABLE)
        ok = bool(asks) if name == "contradiction" else not (relations & {"contradiction"})
        check(f"memory: {name}", ok, ", ".join(sorted(relations)))
        accusing = [g for g in got if re.search(r"\b(l(ie|ied|ying)|dishonest|false|exaggerat)", g["difference"] + g["question"], re.I)]
        check(f"memory: neutral wording ({name})", not accusing, "; ".join(g["question"] for g in got if g["question"])[:160])

    await asyncio.gather(*(one(*p) for p in PAIRS))


async def versions() -> None:
    i = ITEMS["syn-strong-behavioral"]
    got = await timed("answer arena", lambda: arena.run_arena(i["question"], i["transcript"]))
    if got:
        check("arena: at least four honest versions", len(got["entries"]) >= 5, ", ".join(e["approach"] for e in got["entries"]))
        check("arena: judged blind", got["judged"])
        if got["judged"]:
            totals = {e["approach"]: sum(e["judged"]["levels"].values()) for e in got["entries"]}
            check("arena: a good original holds its own", totals["original"] >= max(totals.values()) - 6, str(totals))


HINDI = (
    "\u0939\u092e\u093e\u0930\u0947 website \u092a\u0930 payment \u092c\u093e\u0930 \u092c\u093e\u0930 fail \u0939\u094b \u0930\u0939\u093e \u0925\u093e\u0964 \u092e\u0948\u0902\u0928\u0947 \u092a\u0939\u0932\u0947 log \u0926\u0947\u0916\u0947, \u0915\u094d\u092f\u094b\u0902\u0915\u093f \u0905\u0902\u0926\u093e\u091c\u093c\u093e \u0932\u0917\u093e\u0928\u093e \u0920\u0940\u0915 \u0928\u0939\u0940\u0902 \u0925\u093e\u0964 "
    "\u092a\u0924\u093e \u091a\u0932\u093e \u0915\u093f timeout \u092c\u0939\u0941\u0924 \u091b\u094b\u091f\u093e \u0925\u093e\u0964 \u092e\u0948\u0902\u0928\u0947 \u0909\u0938\u0947 \u092a\u093e\u0901\u091a \u0938\u0947 \u092c\u0940\u0938 \u0938\u0947\u0915\u0902\u0921 \u0915\u093f\u092f\u093e, \u0914\u0930 fail \u0939\u094b\u0928\u0947 \u0935\u093e\u0932\u0947 payment \u0906\u0927\u0947 \u0939\u094b \u0917\u090f\u0964"
)
TELUGU = (
    "\u0c2e\u0c3e website \u0c32\u0c4b payment \u0c24\u0c30\u0c1a\u0c41\u0c17\u0c3e fail \u0c05\u0c2f\u0c4d\u0c2f\u0c47\u0c26\u0c3f. \u0c0a\u0c39\u0c3f\u0c02\u0c1a\u0c21\u0c02 \u0c38\u0c30\u0c3f\u0c15\u0c3e\u0c26\u0c41 \u0c15\u0c3e\u0c2c\u0c1f\u0c4d\u0c1f\u0c3f \u0c2e\u0c41\u0c02\u0c26\u0c41 log \u0c1a\u0c42\u0c36\u0c3e\u0c28\u0c41. "
    "timeout \u0c1a\u0c3e\u0c32\u0c3e \u0c24\u0c15\u0c4d\u0c15\u0c41\u0c35\u0c17\u0c3e \u0c09\u0c02\u0c26\u0c28\u0c3f \u0c24\u0c46\u0c32\u0c3f\u0c38\u0c3f\u0c02\u0c26\u0c3f. \u0c26\u0c3e\u0c28\u0c4d\u0c28\u0c3f \u0c10\u0c26\u0c41 \u0c28\u0c41\u0c02\u0c1a\u0c3f \u0c07\u0c30\u0c35\u0c48 \u0c38\u0c46\u0c15\u0c28\u0c4d\u0c32\u0c15\u0c41 \u0c2e\u0c3e\u0c30\u0c4d\u0c1a\u0c3e\u0c28\u0c41, fail \u0c05\u0c2f\u0c4d\u0c2f\u0c47 payment \u0c38\u0c17\u0c3e\u0c28\u0c3f\u0c15\u0c3f \u0c24\u0c17\u0c4d\u0c17\u0c3e\u0c2f\u0c3f."
)
ENGLISH = "Payment is fail many time in website. I see log. Timeout is small so I make it twenty second."


async def bilingual() -> None:
    async def one(code: str, native: str) -> None:
        got = await timed("bilingual", lambda: compare_answers(
            question="Describe a problem you solved.", language=code, native=native, english=ENGLISH))
        if not got:
            return
        think, speak = average_level([got["thinking"]]), average_level([got["expression"]])
        check(f"bilingual {code}: thinking is not marked down for the English", think is not None and speak is not None and think > speak, f"thinking {think}, English {speak}")
        check(f"bilingual {code}: technical terms survive", "timeout" in got["reference"].lower(), got["reference"][:120])
        check(f"bilingual {code}: notices the lost result", bool(re.search(r"half|halv|reduc|result|outcome|fewer|decreas", " ".join(got["lost"]), re.I)), "; ".join(got["lost"])[:160])

    await asyncio.gather(one("hi", HINDI), one("te", TELUGU))


async def exercises() -> None:
    async def pair(name: str, criteria: Dict[str, str], question: str, context: str, good: str, bad: str) -> None:
        a, b = await asyncio.gather(*(
            timed("exercise judge", lambda t=t: judge(criteria, question=question, answer=t, context=context)) for t in (good, bad)))
        if a and b:
            x, y = average_level([a["criteria"]]) or 0, average_level([b["criteria"]]) or 0
            check(f"{name}: a good response beats a poor one", x - y >= 20, f"{x} against {y}")

    async def climbing() -> None:
        config = {"kind": "ladder", "topic": "caching", "persona": "technical", "seed": 1, "length": 5}
        turns: List[Dict[str, Any]] = []
        for level in (1, 4, 5):
            turn = await timed("question writer", lambda: training._ladder_turn(config, turns, "tradeoffs", level, None))
            turn["answer"] = {"transcript": "I would cache product pages for five minutes because they rarely change."}
            turns.append(turn)
        check("ladder: writes a new question each time", not any(t["prepared"] for t in turns), " | ".join(t["question"] for t in turns)[:400])

    await asyncio.gather(
        pair("recovery", training.RECOVERY_CRITERIA, "I am not convinced the index was the best fix. Was it just luck?",
             "Original question: Tell me about a problem you solved.\nWhat they had said just before:\nI added an index and the timeouts stopped.",
             "Fair challenge. It could look like luck, um, but I checked: I removed the index on a test copy and the timeouts came back. I do not remember the exact numbers. So, coming back to your question, the fix was the index, and the real lesson was testing it both ways.",
             "It was not luck. I added an index and the timeouts stopped. That is all, I don't know what else to say."),
        pair("transfer", training.TRANSFER_CRITERIA, "You run a food bank. Two of five vans break down on the busiest day. What do you do?",
             "Their first answer, about their own experience:\nOur server was overloaded, so I ranked requests by importance and delayed the ones that could wait.",
             "I would do the same thing I did with the server: decide what cannot wait. Fresh food and families with no other shop come first, tins can go tomorrow. What is different is that people may be waiting in the cold, so I would phone the ones I am delaying and ask if any can collect.",
             "I would work very hard and make sure that everybody gets their food because I never give up."),
        pair("zero cue", training.ZERO_CUE_CRITERIA, "Make it faster.",
             "The question was deliberately ambiguous, so a good candidate asks or states an assumption. Before answering they asked: nothing.",
             "I will assume you mean the monthly report. If you meant something else, tell me, the order would change. First I would measure where the six hours go, then fix the largest part. I cannot promise a number before measuring.",
             "Yes, I will make it faster. I am very fast in all my work."),
        climbing(),
    )


async def main_async(repeat: int) -> None:
    began = time.perf_counter()
    await asyncio.gather(scores(repeat), graphs(), memory(), versions(), bilingual(), exercises())
    print("\nChecks:")
    for name, ok, detail in results:
        print(f"  {'pass' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
    print("\nSeconds per call (mean / slowest):")
    for name, t in times.items():
        print(f"  {name:<20}{mean(t):6.1f} /{max(t):6.1f}   n={len(t)}")
    print(f"\n{sum(ok for _, ok, _ in results)} of {len(results)} checks passed in {time.perf_counter() - began:.0f}s.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repeat", type=int, default=2, choices=(1, 2, 3))
    parser.add_argument("--json", metavar="FILE")
    args = parser.parse_args()
    asyncio.run(main_async(args.repeat))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump([{"check": n, "passed": ok, "detail": d} for n, ok, d in results], handle, indent=2)


if __name__ == "__main__":
    main()
