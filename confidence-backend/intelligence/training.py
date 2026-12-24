"""Guided exercises that react to each answer.

Every exercise is a list of turns. ``first_turn`` and ``next_turn`` decide what
is asked, ``evaluate`` judges an answer, and ``summarise`` turns the judged
turns into a result. When the model is unavailable the exercise still runs from
prepared material and says that it was not evaluated.
"""
from __future__ import annotations

import random
from typing import Any, Dict, List, Mapping, Optional

from intelligence import mastery
from intelligence.grounding import overlap
from intelligence.judge import average_level, fenced, judge
from intelligence.multilingual import compare_answers
from intelligence.questions import write_question
from ml.llm.base import LLMProvider

KINDS = ("recovery", "ladder", "transfer", "zero_cue", "bilingual")
Turn = Dict[str, Any]

# ------------------------------------------------------------------ recovery

INTENSITY = {
    "gentle": ["clarify", "changed_assumption"],
    "standard": ["clarify", "objection", "changed_assumption"],
    "intense": ["interruption", "objection", "forgotten", "unexpected", "changed_assumption"],
}
DISRUPTIONS: Dict[str, Dict[str, str]] = {
    "clarify": {
        "label": "Asked to clarify",
        "brief": "Say that one specific part of their last answer was unclear, name it, and ask them to explain it again more simply.",
        "fallback": "I did not follow the main step there. Can you explain that part again, more simply?",
    },
    "objection": {
        "label": "Challenged",
        "brief": "Challenge the least supported claim in their last answer. Give a reasonable counter-argument and ask them to respond.",
        "fallback": "I am not convinced that was the best choice. What makes you sure it was not just luck?",
    },
    "forgotten": {
        "label": "Asked for something hard to remember",
        "brief": "Ask for one exact detail behind their story that most people would not remember, such as a figure or a date.",
        "fallback": "What was the exact figure before and after, and in which month did you measure it?",
    },
    "unexpected": {
        "label": "Unexpected question",
        "brief": "Ask something connected to their story from an angle they will not have prepared, such as who disagreed with them or what it cost.",
        "fallback": "Who would tell this story differently, and what would they say you got wrong?",
    },
    "changed_assumption": {
        "label": "The situation changes",
        "brief": "Change one important fact in the situation they described and ask what they would do instead.",
        "fallback": "Suppose you had half the time and one fewer person. What would you do differently?",
    },
    "interruption": {
        "label": "Interrupted and redirected",
        "brief": "",
        "fallback": "Sorry, let me stop you there. Skip the background: what was the one decision that mattered most?",
    },
}
RECOVERY_CRITERIA = {
    "recognition": "Do they show that they noticed what was being asked or challenged, or what they could not recall?",
    "composure": "In their words only: do they stay with the question instead of giving up, getting defensive or changing subject? Pauses, fillers and stammering must not count.",
    "clarification": "Do they clarify, or say honestly what they do not know? Null if nothing needed it.",
    "reconstruction": "Do they rebuild the reasoning, adding or revising a reason instead of repeating themselves?",
    "return": "Do they connect back to the original question or point?",
    "response_quality": "Would the final response satisfy a fair interviewer?",
}
OPENERS = [
    "Tell me about a decision at work or college that you had to defend.",
    "Describe a time something you were responsible for went wrong.",
    "Tell me about a project where you had to change your plan halfway through.",
    "Describe a problem you solved that other people had given up on.",
]
EXERCISES = {
    "recognition": "Repeat the challenge back in one sentence before you answer it. \u201cYou are asking whether\u2026\u201d",
    "composure": "Prepare one holding sentence, and use it every time. \u201cLet me think about that for a moment.\u201d",
    "clarification": "Practise saying what you do know. \u201cI do not remember the exact figure. It was about\u2026, and I would check\u2026\u201d",
    "reconstruction": "When challenged, give a new reason or change your mind. Do not say the same reason again.",
    "return": "End every reply with a sentence that starts \u201cSo, coming back to your question\u2026\u201d",
    "response_quality": "Answer the challenge in one sentence first, then explain.",
}

# ------------------------------------------------------------------ transfer

TRANSFER_CRITERIA = {
    "transfer": "Do they apply the approach from their first answer here, adapted to this situation?",
    "generalisation": "Do they state a principle, not just the details of one case?",
    "decomposition": "Do they break the new problem into sensible parts?",
    "constraints": "Do they notice what is different or limited in this situation?",
    "adaptability": "Do they change the approach where the old one would not fit?",
    "decision": "Do they reach a clear, reasoned decision?",
}
TRANSFER_STEPS = [
    ("Nearby situation",
     "Invent a new situation in a DIFFERENT field that has the same underlying problem as the one they described. "
     "Give it in one sentence with one real constraint, and ask what they would do. Do not mention their story."),
    ("Unfamiliar situation",
     "Invent a situation far from anything they described, such as running a hospital ward, a school event or a flood "
     "shelter, where the same underlying problem appears but one part of their usual approach would NOT work. "
     "One or two sentences, then ask what they would do and why."),
]
TRANSFER_FALLBACK = [
    "You run a food bank. Two of your five vans break down on the busiest day. What do you do first, and why?",
    "You are organising a school exam when a third of the printed papers turn out to be wrong. Ten minutes remain. What do you do?",
]

# ------------------------------------------------------------------ zero cue

ZERO_CUE_CRITERIA = {
    "clarification_decision": "Was asking, or not asking, a clarifying question the right call here? Use the context. If one was needed and not asked, stating an assumption out loud also counts.",
    "assumptions": "Do they say which assumptions they are making?",
    "uncertainty": "Do they handle what they cannot know: say so, give a range, or say what would change their mind?",
    "structure": "Can a listener follow the order without prompting?",
    "judgment": "Do they reach their own conclusion without asking for approval?",
}
# ``fact`` is what the interviewer says if asked. Some questions are clear on
# purpose: asking for help you do not need is also a decision.
AMBIGUOUS = [
    {"id": "z1", "question": "Make it faster.", "needed": True, "fact": "It is the monthly sales report. It takes six hours."},
    {"id": "z2", "question": "How many people should be on the team?", "needed": True, "fact": "The team would build an internal booking tool. There is no fixed budget."},
    {"id": "z3", "question": "Was it a success?", "needed": True, "fact": "I mean the last project you finished."},
    {"id": "z4", "question": "We have a problem with quality. Go ahead.", "needed": True, "fact": "Customers return about one order in twelve."},
    {"id": "z5", "question": "Should we launch on Friday?", "needed": True, "fact": "It is a payments change. Two known bugs are open."},
    {"id": "z6", "question": "Explain what you do.", "needed": False, "fact": "However you like."},
    {"id": "z7", "question": "Tell me about one mistake you made and what you changed afterwards.", "needed": False, "fact": "Any mistake."},
    {"id": "z8", "question": "Choose between hiring one expert and two beginners for a six-month project.", "needed": False, "fact": "The project is up to you."},
    {"id": "z9", "question": "Estimate it.", "needed": True, "fact": "How many cups of tea are sold near a big railway station in a day."},
]

# ------------------------------------------------------------------ bilingual

BILINGUAL_QUESTIONS = [
    "Tell me about a project you are proud of and your part in it.",
    "Describe a problem you solved and how you worked out what was wrong.",
    "Why did you choose your field, and what do you want to do in it?",
    "Tell me about a time you had to learn something quickly.",
]

LADDER_FALLBACK = {
    1: "Explain {topic} to someone who has never heard of it, with one example.",
    2: "When would you choose {topic}, and why?",
    3: "Compare {topic} with the closest alternative. When does each one win?",
    4: "You recommended {topic}. Now the budget is cut in half and the deadline is next week. What changes?",
    5: "An expert says {topic} is the wrong answer for most teams. Defend your view, or change it.",
}
LADDER_CRITERIA = {
    "concepts": "Is the idea explained correctly and understandably?",
    "reasoning": "Are decisions given reasons that really support them?",
    "evidence": "Are claims backed by an example, fact, number or observation?",
    "tradeoffs": "Are alternatives and costs weighed fairly? Null if the question gave no reason to.",
    "adaptability": "Do they adjust when the situation or argument changes? Null if nothing changed.",
}


def _turn(question: str, **extra: Any) -> Turn:
    return {
        "question": question, "label": None, "duration": 90, "language": "en", "interrupt": None,
        "clarifications": [], "answer": None, "evaluation": None, **extra,
    }


def _said(turn: Mapping[str, Any]) -> str:
    return (turn.get("answer") or {}).get("transcript") or ""


def _story(turns: List[Turn], limit: int = 2500) -> str:
    return "\n\n".join(
        f"Question: {t['question']}\n{fenced('answer', _said(t), limit)}" for t in turns if _said(t)
    )


def planned_turns(config: Mapping[str, Any]) -> int:
    kind = config["kind"]
    if kind == "recovery":
        return 1 + len(INTENSITY[config["intensity"]])
    return {"ladder": config.get("length", 5), "transfer": 3, "zero_cue": 3, "bilingual": 2}[kind]


async def first_turn(config: Dict[str, Any], beliefs: Mapping[str, Any], provider: Optional[LLMProvider] = None) -> Turn:
    kind = config["kind"]
    rng = random.Random(config["seed"])
    if kind == "recovery":
        return _turn(
            config.get("question") or rng.choice(OPENERS), label="Opening question",
            interrupt=(
                {"after": 20, "text": DISRUPTIONS["interruption"]["fallback"]}
                if "interruption" in INTENSITY[config["intensity"]] else None
            ),
        )
    if kind == "transfer":
        return _turn(config.get("question") or rng.choice(OPENERS), label="Your own experience", duration=120)
    if kind == "zero_cue":
        # Two that need a question, one that does not, in a random order.
        needed = rng.sample([q for q in AMBIGUOUS if q["needed"]], 2)
        config["bank"] = [q["id"] for q in rng.sample([*needed, rng.choice([q for q in AMBIGUOUS if not q["needed"]])], 3)]
        return _zero_cue_turn(config, 0)
    if kind == "bilingual":
        return _turn(
            config.get("question") or rng.choice(BILINGUAL_QUESTIONS), label="In your own language",
            language=config["language"], duration=120,
        )
    skill = mastery.next_skill(beliefs, [])
    mean = (beliefs.get(skill) or {}).get("mean", mastery.PRIOR_MEAN)
    return await _ladder_turn(config, [], skill, mastery.next_level(1, mean, None), provider)


def _zero_cue_turn(config: Mapping[str, Any], index: int) -> Turn:
    item = next(q for q in AMBIGUOUS if q["id"] == config["bank"][index])
    return _turn(item["question"], bank_id=item["id"])


async def _ladder_turn(
    config: Mapping[str, Any], turns: List[Turn], skill: str, level: int, provider: Optional[LLMProvider]
) -> Turn:
    spec = mastery.LEVELS[level]
    topic = config["topic"]
    brief = (
        f"Topic: {topic}. Difficulty {level} of 5. {spec['ask']} "
        f"It must give them a chance to show this skill: {LADDER_CRITERIA[skill]} "
        f"Include {spec['constraints']} explicit constraint(s). Ambiguity: {spec['ambiguity']}. "
        f"It should take about {spec['depth']} step(s) of reasoning to answer."
    )
    question = await write_question(
        brief, persona=config.get("persona", "neutral"), asked=[t["question"] for t in turns],
        material=_story(turns[-2:]), provider=provider,
    )
    return _turn(
        question or LADDER_FALLBACK[level].format(topic=topic), label=f"Level {level}: {spec['name']}",
        level=level, skill=skill, prepared=question is None,
    )


async def next_turn(
    config: Dict[str, Any], turns: List[Turn], beliefs: Mapping[str, Any], provider: Optional[LLMProvider] = None
) -> Optional[Turn]:
    kind, done = config["kind"], len(turns)
    if done >= planned_turns(config):
        return None
    if kind == "recovery":
        # An interruption happens inside the opening answer, so the queue after
        # it is the rest, plus a final chance to bring everything together.
        queue = [d for d in INTENSITY[config["intensity"]] if d != "interruption"]
        if len(queue) < planned_turns(config) - 1:
            queue.append("clarify")
        name = queue[done - 1]
        spec = DISRUPTIONS[name]
        question = await write_question(
            spec["brief"], persona=config.get("persona", "skeptical"), asked=[t["question"] for t in turns],
            material=_story(turns[-2:]), provider=provider,
        )
        return _turn(question or spec["fallback"], label=spec["label"], disruption=name, prepared=question is None)
    if kind == "transfer":
        label, brief = TRANSFER_STEPS[done - 1]
        question = await write_question(
            brief, persona=config.get("persona", "neutral"), asked=[t["question"] for t in turns],
            material=_story(turns[:1]), provider=provider,
        )
        return _turn(question or TRANSFER_FALLBACK[done - 1], label=label, duration=120, prepared=question is None)
    if kind == "zero_cue":
        return _zero_cue_turn(config, done)
    if kind == "bilingual":
        return _turn(turns[0]["question"], label="Now in English", duration=120)
    last = turns[-1]
    outcome = skill_outcome(last)
    skill = mastery.next_skill(beliefs, [t["skill"] for t in turns])
    mean = (beliefs.get(skill) or {}).get("mean", mastery.PRIOR_MEAN)
    level = last["level"] if outcome is None else mastery.next_level(last["level"], mean, outcome)
    return await _ladder_turn(config, turns, skill, level, provider)


def skill_outcome(turn: Mapping[str, Any]) -> Optional[float]:
    """How well a ladder turn went on the skill it was aimed at, 0 to 1."""
    criteria = (turn.get("evaluation") or {}).get("criteria") or {}
    target = criteria.get(turn.get("skill")) or {}
    if target.get("level") is not None:
        return target["level"] / 4.0
    score = average_level([criteria]) if criteria else None
    return score / 100.0 if score is not None else None


async def evaluate(
    config: Mapping[str, Any], turns: List[Turn], provider: Optional[LLMProvider] = None
) -> Optional[Dict[str, Any]]:
    """Judge the latest answer. ``None`` when it is not judged on its own."""
    kind, turn = config["kind"], turns[-1]
    said = _said(turn)
    if kind == "bilingual":
        if len(turns) < 2:
            return None
        return await compare_answers(
            question=turn["question"], language=config["language"], native=_said(turns[0]), english=said,
            provider=provider,
        )
    if kind == "ladder":
        return await judge(
            LADDER_CRITERIA, question=turn["question"], answer=said,
            context=f"Difficulty {turn['level']} of 5. Expect: {mastery.LEVELS[turn['level']]['ask']}", provider=provider,
        )
    if kind == "zero_cue":
        item = next(q for q in AMBIGUOUS if q["id"] == turn["bank_id"])
        asked = "; ".join(c["asked"] for c in turn["clarifications"]) or "nothing"
        return await judge(
            ZERO_CUE_CRITERIA, question=turn["question"], answer=said, provider=provider,
            context=(
                f"The question was {'deliberately ambiguous, so a good candidate asks or states an assumption' if item['needed'] else 'clear enough to answer without asking'}. "
                f"Before answering they asked: {asked}."
            ),
        )
    if kind == "transfer":
        if len(turns) < 2:
            return None
        got = await judge(
            TRANSFER_CRITERIA, question=turn["question"], answer=said, provider=provider,
            context=f"Their first answer, about their own experience:\n{_said(turns[0])[:2500]}",
        )
        if got:
            # Counted here, not judged: how much is the first answer word for word.
            got["repeated"] = round(max(overlap(_said(t), said) for t in turns[:-1]), 2)
        return got
    split = (turn.get("answer") or {}).get("split")
    if len(turns) == 1 and not split:
        return None
    if split:
        question = f"{turn['question']} Interrupted with: {turn['interrupt']['text']}"
        said, before = split["after"], split["before"]
    else:
        question, before = turn["question"], _said(turns[-2])
    return await judge(
        RECOVERY_CRITERIA, question=question, answer=said, provider=provider,
        context=f"Original question: {turns[0]['question']}\nWhat they had said just before:\n{before[:2000]}",
    )


def summarise(config: Mapping[str, Any], turns: List[Turn]) -> Dict[str, Any]:
    """The result of a finished exercise. Pure, so it can be recomputed."""
    kind = config["kind"]
    judged = [t["evaluation"] for t in turns if t.get("evaluation")]
    if kind == "bilingual":
        got = judged[-1] if judged else None
        return {
            "evaluated": bool(got), "comparison": got,
            "thinking": average_level([got["thinking"]]) if got else None,
            "expression": average_level([got["expression"]]) if got else None,
        }
    criteria = [j["criteria"] for j in judged]
    by_name: Dict[str, Dict[str, Any]] = {}
    for name in {n for c in criteria for n in c}:
        items = [{name: c[name]} for c in criteria if name in c]
        shown = [i[name] for i in items if i[name]["level"] is not None]
        if shown:
            by_name[name] = {"score": average_level(items), "times": len(shown)}
    result: Dict[str, Any] = {
        "evaluated": bool(judged), "judged_turns": len(judged), "score": average_level(criteria), "criteria": by_name,
    }
    if kind == "recovery" and by_name:
        weakest = sorted(by_name, key=lambda n: by_name[n]["score"])[:2]
        result["exercises"] = [
            {"criterion": n, "text": EXERCISES[n]} for n in weakest if by_name[n]["score"] < 75
        ]
    if kind == "ladder":
        reached = [t["level"] for t in turns if (skill_outcome(t) or 0) >= 0.5]
        result["highest_level"] = max(reached) if reached else None
        result["path"] = [{"level": t["level"], "skill": t["skill"], "outcome": skill_outcome(t)} for t in turns]
    if kind == "transfer" and judged:
        repeated = max(j.get("repeated", 0.0) for j in judged)
        result["repeated"] = repeated
        result["recited"] = repeated >= 0.25
    return result


def clarify(turn: Mapping[str, Any]) -> str:
    """A silent interviewer's reply: the first time a flat fact, then nothing."""
    if turn["clarifications"]:
        return "That is all I can tell you."
    return next(q for q in AMBIGUOUS if q["id"] == turn["bank_id"])["fact"]
