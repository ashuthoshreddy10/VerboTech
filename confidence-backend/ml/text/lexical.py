"""What the words themselves show: fillers, hedging, specificity, structure.

The transcript and its word timings are already produced for relevance
judging, so everything here is free - no model call, no extra latency. It is
the cheapest signal in the pipeline and among the most directly coachable,
because every finding points at a specific phrase the speaker can change.

Three measurement decisions shape the module.

**Absence of evidence is not evidence of absence.** ASR systems normalise
disfluencies to varying degrees, and Whisper in particular often drops them.
A transcript with no "um" in it may mean a fluent speaker or a tidy decoder,
and there is no way to tell from here. Fillers therefore only ever *penalise*
when found; a clean transcript earns nothing, and the report says detection
may be limited rather than congratulating the user.

**Only unambiguous markers are counted.** "Um" and "you know" are never
anything else. "Like", "actually" and "basically" are ordinary words as often
as they are tics, and separating the two needs part-of-speech tagging that
would misfire without it. Counting them would produce confident false
positives on perfectly good answers, so they are left out.

**Vocabulary diversity is length-corrected.** A plain type-token ratio falls
as a text gets longer for purely mechanical reasons, so scoring it directly
would penalise every long answer. A moving-average ratio over a fixed window
is comparable across lengths.

Nothing here infers a trait or a state of mind - see
``docs/expression-analysis.md``.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

# Never a real word, so these cannot produce a false positive.
FILLER_PATTERN = re.compile(
    r"\b(u+m+|u+h+|e+r+m*|a+h+|m+h+m+|h+m+|e+h)\b", re.IGNORECASE
)

# Phrase-level verbal tics. Safe because the phrase is unambiguous even
# though its individual words are not.
TIC_PHRASES = [
    "you know",
    "i mean",
    "you see",
    "or whatever",
    "and stuff",
    "and everything",
]

# Hedges weaken a claim. In an interview they turn an accomplishment into a
# suggestion, which is why they are worth surfacing separately from fillers.
HEDGE_PHRASES = [
    "sort of",
    "kind of",
    "i think",
    "i guess",
    "i suppose",
    "i believe",
    "maybe",
    "perhaps",
    "probably",
    "possibly",
    "a little bit",
    "a bit",
    "somewhat",
    "i'm not sure",
    "im not sure",
    "not really sure",
    "or something",
    "more or less",
    "hopefully",
]

# Concrete detail: the difference between "I improved things" and "I cut
# build time by 40%". Interviewers consistently rate the second higher, and
# unlike most content judgements it is cheap to detect.
NUMBER_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:%|percent|k\b|m\b)?", re.IGNORECASE)
TIME_REFERENCE = re.compile(
    r"\b(last|past|next)\s+(year|month|week|quarter|summer|term)\b"
    r"|\b(19|20)\d{2}\b"
    r"|\b\d+\s+(years?|months?|weeks?|days?|hours?)\b",
    re.IGNORECASE,
)

FIRST_PERSON = re.compile(r"\b(i|i'm|im|i've|ive|i'd|i'll|my|me|mine|myself)\b", re.IGNORECASE)
COLLECTIVE = re.compile(r"\b(we|we're|were're|we've|weve|our|ours|us|ourselves)\b", re.IGNORECASE)

# A behavioural prompt expects a specific past example, so STAR structure is
# only meaningful for these. Asking "where is your Result?" of "what are your
# salary expectations?" would be nonsense.
BEHAVIOURAL_PROMPT = re.compile(
    r"tell me about a time"
    r"|describe a (time|situation|challenge|project|conflict)"
    r"|give (me )?an example"
    r"|walk me through a time"
    r"|have you ever"
    r"|tell me about a (situation|challenge|conflict|project)"
    r"|a time (when|you)",
    re.IGNORECASE,
)

STAR_CUES = {
    "situation": re.compile(
        r"\b(last|past)\s+(year|month|quarter)\b"
        r"|\bwhen i (was|joined|started)\b"
        r"|\bat (my|the) (previous|last|time)\b"
        r"|\bwe were\b|\bthe team was\b|\bat the time\b",
        re.IGNORECASE,
    ),
    "task": re.compile(
        r"\b(responsible for|my (job|role|task)|i had to|i needed to"
        r"|the goal was|asked me to|tasked with|we needed to)\b",
        re.IGNORECASE,
    ),
    "action": re.compile(
        r"\bi\s+(\w+ed|led|built|made|ran|took|set|wrote|spoke|chose|got|went"
        r"|gave|began|drove|held|kept|met|put|sent|told|won|brought|rebuilt)\b",
        re.IGNORECASE,
    ),
    "result": re.compile(
        r"\b(as a result|in the end|ended up|resulted in|the outcome"
        r"|we (increased|reduced|improved|grew|saved|shipped|delivered|cut)"
        r"|which (meant|led to)|so we (were able|could))\b",
        re.IGNORECASE,
    ),
}

MATTR_WINDOW = 50

# Below this there is not enough text for any of these rates to mean
# anything; a ten-word answer has no measurable vocabulary diversity.
MIN_WORDS = 25


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def _count_phrases(text: str, phrases: Sequence[str]) -> Dict[str, int]:
    found: Dict[str, int] = {}
    for phrase in phrases:
        n = len(re.findall(r"\b" + re.escape(phrase) + r"\b", text))
        if n:
            found[phrase] = n
    return found


def _mattr(tokens: List[str], window: int = MATTR_WINDOW) -> Dict[str, Any]:
    """Moving-average type-token ratio.

    Plain TTR shrinks as a text grows regardless of how varied it is, so
    comparing a 300-word answer with a 60-word one on raw TTR would penalise
    the longer answer for being longer.
    """
    if not tokens:
        return {"value": None, "length_corrected": False}
    if len(tokens) < window:
        return {
            "value": round(len(set(tokens)) / len(tokens), 3),
            "length_corrected": False,
        }
    ratios = [
        len(set(tokens[i : i + window])) / window
        for i in range(len(tokens) - window + 1)
    ]
    return {"value": round(sum(ratios) / len(ratios), 3), "length_corrected": True}


def analyse_lexical(
    transcript: str,
    question_prompt: str = "",
    speech_duration_sec: float = 0.0,
) -> Optional[Dict[str, Any]]:
    """Lexical signals for one answer, or ``None`` if there is too little text."""
    text = (transcript or "").strip()
    if not text:
        return None

    lowered = _normalise(text)
    tokens = re.findall(r"[a-z']+", lowered)
    word_count = len(tokens)
    if word_count < MIN_WORDS:
        return None

    minutes = (speech_duration_sec / 60.0) if speech_duration_sec > 0 else None

    # --- Fillers and tics -------------------------------------------------
    filler_hits = FILLER_PATTERN.findall(lowered)
    tic_hits = _count_phrases(lowered, TIC_PHRASES)
    filler_total = len(filler_hits) + sum(tic_hits.values())

    # --- Hedging ----------------------------------------------------------
    hedge_hits = _count_phrases(lowered, HEDGE_PHRASES)
    hedge_total = sum(hedge_hits.values())

    # --- Concrete detail --------------------------------------------------
    numbers = len(NUMBER_PATTERN.findall(lowered))
    time_refs = len(TIME_REFERENCE.findall(lowered))
    # Proper nouns are only readable when the decoder preserves case; some
    # CTC models emit lowercase throughout, and counting zero then would
    # read as vagueness rather than a missing signal.
    case_preserved = bool(re.search(r"[a-z]", text)) and bool(re.search(r"[A-Z]", text))
    proper_nouns = (
        len(re.findall(r"(?<!^)(?<![.!?]\s)\b[A-Z][a-z]{2,}\b", text))
        if case_preserved
        else None
    )
    specific_total = numbers + time_refs + (proper_nouns or 0)

    # --- Ownership --------------------------------------------------------
    first_person = len(FIRST_PERSON.findall(lowered))
    collective = len(COLLECTIVE.findall(lowered))
    ownership = (
        round(first_person / (first_person + collective), 3)
        if (first_person + collective)
        else None
    )

    # --- Structure --------------------------------------------------------
    behavioural = bool(question_prompt and BEHAVIOURAL_PROMPT.search(question_prompt))
    star: Optional[Dict[str, Any]] = None
    if behavioural:
        present = [name for name, cue in STAR_CUES.items() if cue.search(lowered)]
        star = {
            "present": present,
            "missing": [n for n in STAR_CUES if n not in present],
            "complete": len(present) == len(STAR_CUES),
        }

    return {
        "word_count": word_count,
        "filler_count": filler_total,
        "filler_rate_per_min": (
            round(filler_total / minutes, 1) if minutes and minutes > 0 else None
        ),
        "filler_examples": sorted(set(h.lower() for h in filler_hits))[:5]
        + sorted(tic_hits)[:3],
        # Says what a zero actually means. A tidy decoder and a fluent
        # speaker look identical from here.
        "filler_detection": (
            "none_found_may_be_asr_normalised" if filler_total == 0 else "detected"
        ),
        "hedge_count": hedge_total,
        "hedging_per_100_words": round(hedge_total / word_count * 100.0, 2),
        "hedge_examples": sorted(hedge_hits, key=hedge_hits.get, reverse=True)[:4],
        "numbers": numbers,
        "time_references": time_refs,
        "proper_nouns": proper_nouns,
        "specificity_per_100_words": round(specific_total / word_count * 100.0, 2),
        "case_preserved": case_preserved,
        "vocabulary_diversity": _mattr(tokens),
        "first_person_share": ownership,
        "behavioural_question": behavioural,
        "star": star,
    }


def lexical_score(signals: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Fold the lexical signals into 0-100, keeping each adjustment visible.

    Built as a neutral base plus signed adjustments rather than a weighted
    mean, because most of these signals are one-directional: hedging can only
    count against an answer, and a transcript with no detected fillers earns
    nothing, since it may simply have been normalised by the decoder.

    As elsewhere in this module set, the cut points are reasoned from the
    ranges the measurements occupy rather than fitted to rated sessions.
    """
    if not signals:
        return {"score": None, "signals": None}

    base = 75.0
    adj: Dict[str, float] = {}

    # Fillers: penalty only. Conversational speech carries a few; the concern
    # is the rate at which they start costing the listener.
    rate = signals.get("filler_rate_per_min")
    if signals["filler_count"] and rate is not None:
        if rate > 15:
            adj["fillers"] = -18.0
        elif rate > 8:
            adj["fillers"] = -11.0
        elif rate > 4:
            adj["fillers"] = -5.0

    # Hedging: turns an accomplishment into a suggestion.
    hedging = signals["hedging_per_100_words"]
    if hedging > 4.0:
        adj["hedging"] = -12.0
    elif hedging > 2.0:
        adj["hedging"] = -6.0

    # Concrete detail is the one signal rewarded outright, because unlike the
    # others its presence is unambiguous evidence rather than its absence.
    specificity = signals["specificity_per_100_words"]
    if specificity >= 3.0:
        adj["specificity"] = 14.0
    elif specificity >= 1.0:
        adj["specificity"] = 7.0
    else:
        adj["specificity"] = -8.0

    diversity = signals["vocabulary_diversity"]["value"]
    if diversity is not None:
        if diversity < 0.55:
            adj["vocabulary"] = -5.0
        elif diversity > 0.72:
            adj["vocabulary"] = 4.0

    # Ownership and structure only apply to behavioural prompts, where the
    # interviewer is asking what *you* did.
    if signals["behavioural_question"]:
        share = signals.get("first_person_share")
        if share is not None and share < 0.35:
            adj["ownership"] = -8.0

        star = signals.get("star") or {}
        missing = len(star.get("missing", []))
        if missing:
            adj["structure"] = -min(missing * 4.0, 12.0)

    score = base + sum(adj.values())
    return {
        "score": max(0.0, min(100.0, score)),
        "adjustments": {k: round(v, 1) for k, v in adj.items()},
        "signals": signals,
    }
