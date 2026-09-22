"""The interviewer's follow-up question, written from what was actually said.

A real interview is not a list of prompts read in order - the interviewer
picks up the vague claim, asks for the example you skipped, or pushes back on
the thing you glossed over. Practising against a static question bank never
rehearses that, which is the gap conversational mode fills.

Cost: exactly one extra call per conversational session, and only when the
user opted in. The input is bounded the same way the assessment is, and the
output budget is tiny because the reply is a single sentence.

Returns ``None`` whenever a follow-up cannot be written - no answer to probe,
no provider, or the call failed. The caller skips the follow-up round rather
than asking something generic, because a canned "can you tell me more?" is
worse practice than no follow-up at all.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Optional

from ml.llm.assessment import MAX_QUESTION_CHARS, MAX_TRANSCRIPT_CHARS, _truncate_middle
from ml.llm.base import LLMProvider
from ml.llm.factory import get_llm_provider
from ml.llm.service import FeedbackService

logger = logging.getLogger(__name__)

# The user is sitting on an interstitial waiting for this, so it gets a
# tighter budget than scoring does.
FOLLOWUP_TIMEOUT_SEC = float(os.getenv("FOLLOWUP_TIMEOUT_SEC", "12"))
# Three, matching the assessment: the provider returns an empty string for
# any failure, and transient 503s from it are common enough that two attempts
# left roughly a quarter of conversational sessions with no follow-up. A
# failed request returns no completion, so the retry costs latency, not spend.
FOLLOWUP_ATTEMPTS = int(os.getenv("FOLLOWUP_ATTEMPTS", "3"))
FOLLOWUP_RETRY_BACKOFF_SEC = float(os.getenv("FOLLOWUP_RETRY_BACKOFF_SEC", "0.6"))

# A compliant reply is ~25 tokens, and output is only billed as used, so the
# unused ceiling costs nothing. The headroom is for reasoning models that
# narrate before answering: at 80, and again at 200, the preamble consumed the
# budget and the question itself arrived cut off mid-word.
FOLLOWUP_MAX_TOKENS = int(os.getenv("FOLLOWUP_MAX_TOKENS", "300"))
MAX_FOLLOWUP_CHARS = 240

# A reply that talks *about* asking a question rather than asking one. An
# interviewer addresses the candidate as "you", so third-person or planning
# language means the model leaked its own reasoning into the answer. Rejecting
# it costs a retry, which is far better than showing the user the model's
# scratchpad as their next interview question.
_META_MARKERS = (
    "follow-up question",
    "followup question",
    "the candidate",
    "original question",
    "we need to",
    "i should ask",
    "i will ask",
    "as an interviewer",
    "my question is",
)

# Phrased as a description of the output rather than a list of instructions,
# and with an example. Told to "steer back to the original question", the
# model wrote *that sentence* instead of a question - reasoning models narrate
# rules they are given imperatively.
_SYSTEM_PROMPT = (
    "You are an interviewer. The candidate has just answered. You ask ONE "
    "follow-up question.\n\n"
    "Reply with JSON only:\n"
    '{"question": "<your follow-up question>"}\n\n'
    "Example:\n"
    '{"question": "What specifically made that migration harder than you '
    'expected?"}\n\n'
    "A good question:\n"
    "- builds on something they actually said, naming the specific claim, "
    "project or example\n"
    "- asks for a concrete example, a measurable result, or the reasoning "
    "behind a choice they mentioned\n"
    "- asks for the specific instance behind a vague or generic answer\n"
    "- returns to the original topic when their answer drifted elsewhere\n"
    "- never comments on delivery, accent or grammar\n\n"
    # No numeric word limit: asked for "under 30 words", the model numbered
    # its own words inline - "Can(1) you2 share3 a4..." - and shipped the
    # count to the user. MAX_FOLLOWUP_CHARS bounds the length instead.
    "Address the candidate directly as \"you\". Keep it to one sentence."
)


def _candidate(cleaned: str) -> str:
    """The most likely question in a reply, before normalisation.

    Tried in order of reliability: the JSON contract the model was asked for,
    then a quoted question, then the reply as a whole. The quoted case matters
    because reasoning models narrate their plan in prose and then put the
    actual question in quotes - 'We can ask: "..."' - so the useful part is
    the last quoted question, not the opening words.
    """
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            question = json.loads(match.group(0)).get("question")
            if isinstance(question, str) and question.strip():
                return question.strip()
        except (ValueError, AttributeError):
            logger.debug("Follow-up JSON did not parse: %r", match.group(0)[:160])

    quoted = re.findall(r'"([^"]{10,}?\?)', cleaned)
    if quoted:
        return quoted[-1].strip()

    return cleaned


def _clean(raw: str) -> Optional[str]:
    """Pull a single usable question out of a possibly chatty reply."""
    if not raw:
        return None

    text = _candidate(FeedbackService.strip_reasoning_tags(raw).strip()).strip()
    if not text:
        return None

    # Models like to introduce themselves before answering, and often stack
    # more than one throat-clear ("Sure! Here's a follow-up question: ...").
    for _ in range(3):
        stripped = re.sub(
            r"^\s*(sure|certainly|of course|here(?:'s| is)[^:!?]*|follow-?up question)\s*[:,!.-]+\s*",
            "",
            text,
            flags=re.IGNORECASE,
        )
        # A short label before a colon is a header the model added ("Eg:",
        # "Question:"), not part of the question. Capping it at three words
        # keeps a real clause - "You mentioned two things: which mattered
        # more?" - intact.
        stripped = re.sub(
            r"^\s*[^\s:.?!]+(?:[ \t][^\s:.?!]+){0,2}:\s*", "", stripped, count=1
        )
        # A leading bullet or "1." when told not to number.
        stripped = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", stripped)
        stripped = stripped.strip().strip('"').strip("'").strip()
        if stripped == text:
            break
        text = stripped

    if not text:
        return None

    # If several questions came back, the first one is the follow-up and the
    # rest are the model padding out its token budget.
    questions = re.findall(r"[^.?!]*\?", text)
    if questions:
        text = questions[0].strip()
    else:
        # No question mark at all: take the first sentence and let it stand,
        # since a declarative probe ("Tell me about...") is still usable.
        text = re.split(r"(?<=[.!])\s", text)[0].strip()

    # Again after extraction: a model that opens a quote often never closes it,
    # so the stray delimiter only becomes strippable once the tail is gone.
    text = text.strip().strip('"').strip("'").strip()

    if len(text) < 10:
        return None

    # A reply cut off by the token ceiling ends mid-word. Showing the user
    # "...where you faced competing demands, explain how you" as their next
    # interview question is worse than retrying for a complete one.
    if text[-1] not in "?.!":
        logger.warning("Discarding a truncated follow-up: %r", text[-80:])
        return None

    lowered = text.lower()
    if any(marker in lowered for marker in _META_MARKERS):
        logger.warning("Discarding a follow-up that describes itself: %r", text[:120])
        return None

    # Consecutive words carrying trailing digits are a model counting its own
    # words out loud, not prose. Requiring letters before the digits keeps
    # ordinary text like "Q4 2023" or "top 3 risks" intact.
    if re.search(r"\b[A-Za-z]{2,}\d+\s+[A-Za-z]{2,}\d+", text):
        logger.warning("Discarding a follow-up with inline word counts: %r", text[:120])
        return None

    return text[:MAX_FOLLOWUP_CHARS]


async def generate_follow_up(
    question_prompt: str,
    transcript: str,
    mode: str = "video",
    relevance: Optional[float] = None,
    provider: Optional[LLMProvider] = None,
) -> Optional[str]:
    """Write the interviewer's next question, or ``None`` if one cannot be."""
    question = _truncate_middle((question_prompt or "").strip(), MAX_QUESTION_CHARS)
    answer = _truncate_middle((transcript or "").strip(), MAX_TRANSCRIPT_CHARS)

    if not question or not answer:
        return None

    try:
        llm = provider or get_llm_provider()
    except Exception:
        logger.exception("No LLM provider available for a follow-up question")
        return None

    # The relevance judgement is already paid for by the scorer, so passing it
    # costs a handful of tokens and stops the interviewer chasing a tangent.
    # Phrased as an observation rather than an instruction: told to "steer
    # them back", the model narrated the instruction instead of following it
    # and replied "We need to ask a follow-up question that steers back to...".
    steer = ""
    if relevance is not None and relevance < 40:
        steer = "\n\n(Note: this answer went off topic.)"

    user_prompt = (
        f"Original question:\n{question}\n\n"
        f"Their answer (auto-transcribed):\n{answer}{steer}"
    )
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    for attempt in range(1, FOLLOWUP_ATTEMPTS + 1):
        try:
            raw = await llm.chat(
                messages=messages,
                # A little warmth, so retrying the same session does not
                # produce the identical question twice.
                temperature=0.5,
                max_tokens=FOLLOWUP_MAX_TOKENS,
            )
        except Exception:
            logger.exception("Follow-up call raised (attempt %d)", attempt)
            raw = ""

        question_text = _clean(raw or "")
        if question_text:
            logger.info("Follow-up written: %s", question_text[:80])
            return question_text

        # Without the raw reply a skipped round is undiagnosable: the cleaner
        # rejects for several different reasons and an empty string from the
        # provider looks identical to a reply it could not read.
        logger.warning(
            "Follow-up attempt %d produced nothing usable; raw reply: %r",
            attempt,
            (raw or "")[:300],
        )

        if attempt < FOLLOWUP_ATTEMPTS:
            await asyncio.sleep(FOLLOWUP_RETRY_BACKOFF_SEC * attempt)

    logger.warning(
        "No follow-up could be written after %d attempts; the round is skipped",
        FOLLOWUP_ATTEMPTS,
    )
    return None
