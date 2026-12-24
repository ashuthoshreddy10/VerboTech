"""The score must reflect whether the question was actually answered.

Regression tests for a reported bug: a fluent recital of an unrelated
encyclopedia passage about volunteering scored 85/100. Two things were wrong.

The question was never sent to the scorer at all - the finish payload carried
only ``user_id``, ``is_onboarding`` and ``mode`` - so the pipeline had nothing
to compare the answer against. And the "semantic" component was nothing but a
word count, which any sufficiently long answer maxes out.

The LLM critique was meanwhile describing the same answer as having "drifted
from the prompt", so the system understood the problem and the number simply
did not reflect it.
"""
from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_relevance.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")

import workers.tasks as tasks  # noqa: E402
from db import init_db  # noqa: E402
from ml.llm.assessment import RUBRIC_SKILLS, AnswerAssessment, _extract, _truncate_middle  # noqa: E402

QUESTION = "What is your biggest weakness?"

OFF_TOPIC = (
    "In many countries the government helps to care for people. Governments give money "
    "to workers like doctors and nurses. Volunteers give this help. Anyone can do "
    "voluntary work. Many volunteers work with charities all around the world."
)
# Same answer with the concrete detail an interviewer asks for, so that it
# scores above the weak-relevance cap before capping is applied.
ON_TOPIC_SPECIFIC = (
    "My biggest weakness is taking on too much myself. On my last project in "
    "2023 I tried to own the whole backend instead of delegating, and it "
    "slowed the team down by about 3 weeks. Since then I hand work off and "
    "run weekly check-ins, which cut our review backlog by 40 percent."
)
ON_TOPIC = (
    "My biggest weakness is taking on too much myself. On my last project I tried to own "
    "the whole backend instead of delegating and it slowed the team down. Since then I "
    "hand work off and run weekly check-ins."
)


def _speech_audio(seconds: float = 6.0) -> str:
    """Audio the VAD will accept as speech, so scoring reaches the content stage."""
    import librosa

    y, _ = librosa.load(librosa.ex("libri1"), sr=16000)
    return y[: int(16000 * seconds)].astype(np.float32).tobytes().hex()


class TestVerdictParsing(unittest.TestCase):
    """The judge's reply has to survive a chatty model."""

    def test_plain_json(self):
        v = _extract('{"relevance": 82, "reason": "answers directly"}')
        self.assertEqual(v.relevance, 82.0)

    def test_json_wrapped_in_prose(self):
        v = _extract('Here is my assessment:\n{"relevance": 15, "reason": "off topic"}\nHope that helps.')
        self.assertEqual(v.relevance, 15.0)

    def test_reasoning_tags_are_stripped(self):
        v = _extract('<think>hmm, it rambles</think>{"relevance": 30, "reason": "vague"}')
        self.assertEqual(v.relevance, 30.0)

    def test_bare_number_fallback(self):
        """A model that ignores the JSON instruction is still usable."""
        v = _extract("I would score this 45 out of 100.")
        self.assertEqual(v.relevance, 45.0)

    def test_out_of_range_is_clamped(self):
        self.assertEqual(_extract('{"relevance": 250}').relevance, 100.0)
        self.assertEqual(_extract('{"relevance": -40}').relevance, 0.0)

    def test_unparseable_reply_returns_none(self):
        self.assertIsNone(_extract("I'm afraid I can't help with that."))

    def test_empty_reply_returns_none(self):
        self.assertIsNone(_extract(""))


class TestTransientFailureHandling(unittest.IsolatedAsyncioTestCase):
    """A flaky provider must not quietly turn an off-topic answer into a pass.

    Regression: a single HTTP 503 "Service temporarily overloaded" from the
    LLM dropped the relevance signal, and an answer to a completely different
    question scored 96.2 in a live session.
    """

    class _Flaky:
        """Empty replies - what the provider returns for any failure - then works."""

        def __init__(self, fail_times: int):
            self.fail_times = fail_times
            self.calls = 0

        async def chat(self, messages, temperature=None, max_tokens=None, **kwargs):
            self.calls += 1
            if self.calls <= self.fail_times:
                return ""
            return '{"relevance": 12, "reason": "unrelated", "critique": "Answer the question asked."}'

    class _Dead:
        async def chat(self, *args, **kwargs):
            return ""

    class _Raising:
        async def chat(self, *args, **kwargs):
            raise RuntimeError("connection reset")

    async def test_recovers_from_a_transient_failure(self):
        from ml.llm.assessment import assess_answer

        flaky = self._Flaky(fail_times=2)
        verdict = await assess_answer(QUESTION, OFF_TOPIC, provider=flaky)

        self.assertIsNotNone(verdict, "a recoverable blip must not lose the signal")
        self.assertEqual(verdict.relevance, 12.0)
        self.assertEqual(flaky.calls, 3)

    async def test_gives_up_after_the_attempt_budget(self):
        from ml.llm.assessment import ASSESSMENT_ATTEMPTS, assess_answer

        dead = self._Dead()
        with patch.object(dead, "chat", wraps=dead.chat) as spy:
            verdict = await assess_answer(QUESTION, OFF_TOPIC, provider=dead)
        self.assertIsNone(verdict)
        self.assertEqual(spy.call_count, ASSESSMENT_ATTEMPTS)

    async def test_an_exception_is_retried_not_propagated(self):
        """Scoring must never fail because relevance judging threw."""
        from ml.llm.assessment import assess_answer

        verdict = await assess_answer(QUESTION, OFF_TOPIC, provider=self._Raising())
        self.assertIsNone(verdict)

    async def test_no_question_short_circuits_without_calling_the_llm(self):
        from ml.llm.assessment import assess_answer

        flaky = self._Flaky(fail_times=0)
        self.assertIsNone(await assess_answer("", OFF_TOPIC, provider=flaky))
        self.assertIsNone(await assess_answer(QUESTION, "", provider=flaky))
        self.assertEqual(flaky.calls, 0, "no question or no answer means nothing to judge")


class TestSingleCallEconomy(unittest.IsolatedAsyncioTestCase):
    """Relevance and critique must cost one request, not two.

    They take identical inputs and differ only in what they return, so asking
    separately doubled the per-session LLM spend for nothing.
    """

    class _Counting:
        def __init__(self):
            self.calls = 0

        async def chat(self, messages, temperature=None, max_tokens=None, **kwargs):
            self.calls += 1
            return (
                '{"relevance": 20, "reason": "off topic", '
                '"critique": "Address the question directly."}'
            )

    async def test_one_call_returns_both_outputs(self):
        from ml.llm.assessment import assess_answer

        llm = self._Counting()
        result = await assess_answer(QUESTION, OFF_TOPIC, provider=llm)

        self.assertEqual(llm.calls, 1, "relevance and critique must share one request")
        self.assertEqual(result.relevance, 20.0)
        self.assertTrue(result.critique, "the critique must come back from the same call")

    async def test_long_transcripts_are_truncated_to_bound_cost(self):
        """Input tokens dominate the bill on a request this shape."""
        from ml.llm.assessment import MAX_TRANSCRIPT_CHARS, assess_answer

        llm = self._Counting()
        huge = "word " * 20000
        captured = {}

        async def _capture(messages, **kwargs):
            captured["len"] = len(messages[-1]["content"])
            return '{"relevance": 50, "reason": "x", "critique": "y"}'

        llm.chat = _capture
        await assess_answer(QUESTION, huge, provider=llm)

        self.assertLess(
            captured["len"],
            MAX_TRANSCRIPT_CHARS + 1000,
            "an unbounded transcript would send thousands of billed tokens",
        )

    def test_truncation_keeps_the_opening_and_the_close(self):
        text = "START" + ("x" * 5000) + "END"
        out = _truncate_middle(text, 400)
        self.assertTrue(out.startswith("START"))
        self.assertTrue(out.endswith("END"))
        self.assertLessEqual(len(out), 420)


class TestRelevanceAffectsScore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.audio = _speech_audio()

    def _score(self, transcript: str, question: str, relevance, user: str):
        """Run the scorer with the ASR and the LLM assessment both stubbed."""
        assessment = (
            AnswerAssessment(
                relevance=relevance, reason="stub", critique="stub critique",
                # Everything except relevance is good, as in a well-told answer
                # to some other question.
                rubric={name: 90.0 for name in RUBRIC_SKILLS},
            )
            if relevance is not None
            else None
        )
        transcript_payload = {
            "text": transcript,
            "status": "success",
            "provider": "stub",
            "words": None,
        }
        with patch.object(tasks, "_transcribe", return_value=transcript_payload), patch.object(
            tasks, "_assess_answer", return_value=assessment
        ):
            return tasks.process_multimodal_session(
                self.audio,
                "[]",
                user_id=user,
                mode="voice",
                question_prompt=question,
            )

    def test_off_topic_answer_is_capped(self):
        """The reported bug: this used to score 85."""
        result = self._score(OFF_TOPIC, QUESTION, 5.0, "rel-off")
        self.assertTrue(result["valid"])
        self.assertLessEqual(
            result["communication_score"],
            30,
            "a fluent answer to a different question must not score well",
        )
        self.assertEqual(result["score_capped_by"], "off_topic")

    def test_on_topic_answer_scores_well(self):
        result = self._score(ON_TOPIC, QUESTION, 95.0, "rel-on")
        self.assertGreater(result["communication_score"], 85)
        self.assertIsNone(result["score_capped_by"])

    def test_on_topic_beats_off_topic_on_identical_audio(self):
        """Same delivery, same length - only the content differs."""
        off = self._score(OFF_TOPIC, QUESTION, 5.0, "rel-cmp-off")
        on = self._score(ON_TOPIC, QUESTION, 95.0, "rel-cmp-on")
        self.assertGreater(
            on["communication_score"] - off["communication_score"],
            25,
            "relevance must move the score materially, not marginally",
        )

    def test_vague_answer_is_capped_lower_but_not_as_hard(self):
        """The cap is a ceiling, so the answer has to reach it to be capped.

        ``ON_TOPIC`` alone now lands at exactly 75 on delivery and lexical
        signals, which is the weak-relevance cap itself - the score is right
        but the capping path never runs, leaving the test asserting nothing.
        ``ON_TOPIC_SPECIFIC`` carries concrete detail so the uncapped score
        clears 75 and the cap genuinely binds.
        """
        result = self._score(ON_TOPIC_SPECIFIC, QUESTION, 55.0, "rel-vague")
        self.assertEqual(result["score_capped_by"], "partially_off_topic")
        self.assertLessEqual(result["communication_score"], 75)

    def test_the_ceiling_rises_without_jumps(self):
        ceilings = [tasks.relevance_ceiling(r) for r in range(0, 101)]
        self.assertEqual((ceilings[0], ceilings[100]), (20.0, 100.0))
        steps = [b - a for a, b in zip(ceilings, ceilings[1:])]
        self.assertTrue(all(0 <= step < 1.5 for step in steps))

    def test_the_range_admits_how_much_the_judge_can_move_a_capped_score(self):
        self.assertEqual(tasks.answer_range(80, 6, 95, capped=False), [74, 86])
        low, high = tasks.answer_range(29.4, 6, 10, capped=True)
        self.assertEqual((low, high), (20, 43))
        # The same answer, judged 10 and then 40: the two ranges now meet.
        self.assertLessEqual(tasks.answer_range(57.6, 6, 40, capped=True)[0], high)

    def test_unavailable_judge_never_penalises_the_user(self):
        """An LLM outage must not look like a bad answer.

        Relevance is dropped from the weighting rather than scored zero, so the
        result reflects the modalities that could actually be measured.
        """
        result = self._score(ON_TOPIC, QUESTION, None, "rel-nojudge")
        self.assertEqual(result["modalities"]["relevance"], "unavailable")
        self.assertIsNone(result["score_capped_by"])
        self.assertGreater(result["communication_score"], 80)

    def test_no_question_supplied_drops_the_modality(self):
        """Older clients that send no question still score as before."""
        result = self._score(OFF_TOPIC, "", None, "rel-noq")
        self.assertEqual(result["modalities"]["relevance"], "unavailable")
        self.assertFalse(result["evidence"]["question_asked"])
        self.assertIsNone(result["score_capped_by"])

    def test_word_count_alone_cannot_max_the_content_score(self):
        """The original bug in one assertion: length is not quality.

        The old formula was ``50 + word_count * 2.5`` capped at 95, so ~18
        words of anything scored full marks for meaning.
        """
        long_waffle = " ".join(["padding"] * 200)
        result = self._score(long_waffle, QUESTION, 5.0, "rel-waffle")
        self.assertLessEqual(result["metrics"]["semantic"]["semantic_score"], 80)
        self.assertLessEqual(result["communication_score"], 60)


if __name__ == "__main__":
    unittest.main()
