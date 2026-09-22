"""Lexical signals: fillers, hedging, concrete detail, answer structure.

The measurement decisions worth protecting are the conservative ones. ASR
normalises disfluencies to different degrees, so a transcript with no "um" in
it may mean a fluent speaker or a tidy decoder - which is why a clean
transcript earns nothing here. And ambiguous words like "like" are not
counted at all, because calling an ordinary word a verbal tic produces a
confident false positive on a perfectly good answer.

    python -m unittest tests.test_lexical
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_lexical.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")

from ml.text.lexical import (  # noqa: E402
    MIN_WORDS,
    _mattr,
    analyse_lexical,
    lexical_score,
)

BEHAVIOURAL = "Tell me about a time you led a project."
FACTUAL = "What are your salary expectations?"

STRONG = (
    "Last year I led the migration of our billing service. My job was to keep "
    "revenue reporting accurate while we moved providers. I rebuilt the "
    "reconciliation job, I wrote a backfill script, and I ran a two week "
    "shadow period before the cutover. As a result we reduced failed payments "
    "by 40 percent and shipped three days ahead of the deadline."
)

WEAK = (
    "So um I guess I sort of helped with a project thing, you know, it was "
    "kind of a big deal maybe. Um we did some work on it and I think we "
    "probably improved things a bit. We were sort of involved in it and um "
    "you know it went okay I suppose, more or less."
)


def filler_free(words=60):
    return " ".join(["the team shipped the feature on schedule"] * (words // 7))


class TestTooLittleText(unittest.TestCase):
    def test_a_very_short_answer_is_not_measured(self):
        self.assertIsNone(analyse_lexical("Yes, I did that.", BEHAVIOURAL))

    def test_empty_text_is_not_measured(self):
        self.assertIsNone(analyse_lexical("", BEHAVIOURAL))
        self.assertIsNone(analyse_lexical("   ", BEHAVIOURAL))

    def test_the_threshold_is_about_measurability_not_quality(self):
        """Under the floor no rate per 100 words would mean anything."""
        self.assertIsNone(analyse_lexical(" ".join(["word"] * (MIN_WORDS - 1))))
        self.assertIsNotNone(analyse_lexical(" ".join(["word"] * (MIN_WORDS + 5))))

    def test_an_unmeasured_answer_scores_none(self):
        self.assertIsNone(lexical_score(None)["score"])


class TestFillersAreOnlyEverAPenalty(unittest.TestCase):
    """A clean transcript may be a tidy decoder rather than a fluent speaker."""

    def test_no_detected_fillers_earns_no_bonus(self):
        clean = analyse_lexical(filler_free(), FACTUAL, speech_duration_sec=30.0)
        self.assertEqual(clean["filler_count"], 0)
        self.assertNotIn("fillers", lexical_score(clean)["adjustments"])

    def test_a_zero_count_says_it_may_be_the_decoder(self):
        clean = analyse_lexical(filler_free(), FACTUAL, speech_duration_sec=30.0)
        self.assertEqual(clean["filler_detection"], "none_found_may_be_asr_normalised")

    def test_detected_fillers_do_cost(self):
        signals = analyse_lexical(WEAK, BEHAVIOURAL, speech_duration_sec=20.0)
        self.assertGreater(signals["filler_count"], 0)
        self.assertEqual(signals["filler_detection"], "detected")
        self.assertLess(lexical_score(signals)["adjustments"]["fillers"], 0)

    def test_um_and_uh_variants_are_caught(self):
        text = "Um so uh I umm worked on it er and uhh then we shipped it " + filler_free()
        signals = analyse_lexical(text, FACTUAL, speech_duration_sec=30.0)
        self.assertGreaterEqual(signals["filler_count"], 5)

    def test_multi_word_tics_are_caught(self):
        text = "You know we shipped it and I mean it went well " + filler_free()
        signals = analyse_lexical(text, FACTUAL, speech_duration_sec=30.0)
        self.assertGreaterEqual(signals["filler_count"], 2)


class TestAmbiguousWordsAreNotCounted(unittest.TestCase):
    """Calling an ordinary word a tic is a false positive on a good answer."""

    def test_like_as_a_verb_is_not_a_filler(self):
        text = "I like the approach we took and I actually like the outcome " + filler_free()
        signals = analyse_lexical(text, FACTUAL, speech_duration_sec=30.0)
        self.assertEqual(signals["filler_count"], 0)

    def test_actually_and_basically_are_not_counted(self):
        text = "The fix actually worked and basically solved the issue " + filler_free()
        signals = analyse_lexical(text, FACTUAL, speech_duration_sec=30.0)
        self.assertEqual(signals["filler_count"], 0)


class TestHedging(unittest.TestCase):
    def test_hedges_are_found_and_cost(self):
        signals = analyse_lexical(WEAK, BEHAVIOURAL, speech_duration_sec=20.0)
        self.assertGreater(signals["hedge_count"], 3)
        self.assertLess(lexical_score(signals)["adjustments"]["hedging"], 0)

    def test_a_direct_answer_is_not_penalised(self):
        signals = analyse_lexical(STRONG, BEHAVIOURAL, speech_duration_sec=45.0)
        self.assertNotIn("hedging", lexical_score(signals)["adjustments"])


class TestConcreteDetail(unittest.TestCase):
    def test_numbers_and_dates_count_as_specificity(self):
        signals = analyse_lexical(STRONG, BEHAVIOURAL, speech_duration_sec=45.0)
        self.assertGreater(signals["numbers"], 0)
        self.assertGreater(lexical_score(signals)["adjustments"]["specificity"], 0)

    def test_a_vague_answer_loses_marks_for_having_none(self):
        signals = analyse_lexical(WEAK, BEHAVIOURAL, speech_duration_sec=20.0)
        self.assertLess(lexical_score(signals)["adjustments"]["specificity"], 0)

    def test_proper_nouns_are_skipped_when_the_decoder_drops_case(self):
        """Counting zero would read as vagueness rather than a missing signal."""
        lowercase = STRONG.lower()
        signals = analyse_lexical(lowercase, BEHAVIOURAL, speech_duration_sec=45.0)
        self.assertFalse(signals["case_preserved"])
        self.assertIsNone(signals["proper_nouns"])


class TestVocabularyDiversity(unittest.TestCase):
    def test_short_texts_are_flagged_as_not_length_corrected(self):
        result = _mattr(["a", "b", "c"])
        self.assertFalse(result["length_corrected"])

    def test_long_texts_use_the_moving_average(self):
        result = _mattr([f"w{i % 40}" for i in range(200)])
        self.assertTrue(result["length_corrected"])

    def test_length_does_not_mechanically_lower_the_measure(self):
        """A plain type-token ratio falls with length; this must not.

        Otherwise every long answer would be marked down for being long.
        """
        vocabulary = [f"w{i}" for i in range(40)]
        short = _mattr((vocabulary * 2)[:60])
        long = _mattr(vocabulary * 10)

        self.assertAlmostEqual(short["value"], long["value"], delta=0.15)


class TestAnswerStructure(unittest.TestCase):
    def test_star_is_only_assessed_for_behavioural_prompts(self):
        """Asking a salary question for its Result would be nonsense."""
        factual = analyse_lexical(STRONG, FACTUAL, speech_duration_sec=45.0)
        self.assertFalse(factual["behavioural_question"])
        self.assertIsNone(factual["star"])
        self.assertNotIn("structure", lexical_score(factual)["adjustments"])

    def test_a_complete_answer_is_recognised(self):
        signals = analyse_lexical(STRONG, BEHAVIOURAL, speech_duration_sec=45.0)
        self.assertTrue(signals["behavioural_question"])
        self.assertEqual(signals["star"]["missing"], [])

    def test_a_missing_result_is_named(self):
        no_result = (
            "Last year I led the migration of our billing service. My job was "
            "to keep reporting accurate. I rebuilt the reconciliation job and "
            "I wrote a backfill script over several weeks with the team."
        )
        signals = analyse_lexical(no_result, BEHAVIOURAL, speech_duration_sec=30.0)
        self.assertIn("result", signals["star"]["missing"])
        self.assertLess(lexical_score(signals)["adjustments"]["structure"], 0)

    def test_speaking_only_in_we_is_flagged_on_behavioural_answers(self):
        collective = (
            "Last year we were asked to migrate the billing service. We needed "
            "to keep reporting accurate so we rebuilt the reconciliation job "
            "and we ran a shadow period. As a result we reduced failures."
        )
        signals = analyse_lexical(collective, BEHAVIOURAL, speech_duration_sec=30.0)
        self.assertLess(signals["first_person_share"], 0.35)
        self.assertLess(lexical_score(signals)["adjustments"]["ownership"], 0)


class TestOverallScore(unittest.TestCase):
    def test_a_strong_answer_outscores_a_weak_one(self):
        strong = lexical_score(analyse_lexical(STRONG, BEHAVIOURAL, speech_duration_sec=45.0))
        weak = lexical_score(analyse_lexical(WEAK, BEHAVIOURAL, speech_duration_sec=20.0))

        self.assertGreater(strong["score"] - weak["score"], 25)

    def test_the_score_stays_in_range_and_shows_its_working(self):
        for text, prompt, secs in ((STRONG, BEHAVIOURAL, 45.0), (WEAK, BEHAVIOURAL, 20.0)):
            scored = lexical_score(analyse_lexical(text, prompt, speech_duration_sec=secs))
            self.assertTrue(0.0 <= scored["score"] <= 100.0)
            self.assertIsInstance(scored["adjustments"], dict)


if __name__ == "__main__":
    unittest.main()
