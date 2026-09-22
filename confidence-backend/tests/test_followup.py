"""Conversational mode: the interviewer's follow-up question.

The value of this feature is entirely in the question being *specific* to what
was said, so the tests pin the two ways that fails in practice: a chatty model
that wraps the question in preamble, and a provider outage that would
otherwise leave the user staring at a dead interstitial.

A follow-up that cannot be written is skipped, never replaced with a canned
"can you tell me more?" - a generic probe is worse practice than none.

    python -m unittest tests.test_followup
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_followup.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")

from ml.llm.followup import (  # noqa: E402
    FOLLOWUP_ATTEMPTS,
    MAX_FOLLOWUP_CHARS,
    _clean,
    generate_follow_up,
)

QUESTION = "Tell me about a time you led a project."
ANSWER = (
    "I led the migration of our billing service last year. It was a big change for "
    "the team and we shipped it on time, which I was proud of."
)
GOOD_REPLY = "What was the hardest trade-off you had to make during that billing migration?"


class TestQuestionCleaning(unittest.TestCase):
    """The reply has to survive a model that ignores 'question only'."""

    def test_the_json_contract_is_read(self):
        self.assertEqual(_clean(f'{{"question": "{GOOD_REPLY}"}}'), GOOD_REPLY)

    def test_json_wrapped_in_prose_is_read(self):
        raw = f'Here you go:\n{{"question": "{GOOD_REPLY}"}}\nHope that helps.'
        self.assertEqual(_clean(raw), GOOD_REPLY)

    def test_a_reasoning_model_narrating_in_prose_is_survivable(self):
        """Observed live: the model wrote its plan, then quoted the question.

        It reasons in plain prose rather than <think> tags, so the opening
        words are its scratchpad and the question is the last quoted part.
        """
        raw = (
            'We need to ask a follow-up that builds on their answer. They said: '
            '"I would cut any scope that is not essential for launch." '
            'We can ask: "Which scope did you cut, and what did that cost you?"'
        )
        self.assertEqual(
            _clean(raw), "Which scope did you cut, and what did that cost you?"
        )

    def test_plain_question_passes_through(self):
        self.assertEqual(_clean(GOOD_REPLY), GOOD_REPLY)

    def test_preamble_is_stripped(self):
        self.assertEqual(_clean(f"Sure! Here's a follow-up question: {GOOD_REPLY}"), GOOD_REPLY)

    def test_reasoning_tags_are_stripped(self):
        self.assertEqual(_clean(f"<think>they were vague</think>{GOOD_REPLY}"), GOOD_REPLY)

    def test_surrounding_quotes_are_stripped(self):
        self.assertEqual(_clean(f'"{GOOD_REPLY}"'), GOOD_REPLY)

    def test_numbering_and_bullets_are_stripped(self):
        self.assertEqual(_clean(f"1. {GOOD_REPLY}"), GOOD_REPLY)
        self.assertEqual(_clean(f"- {GOOD_REPLY}"), GOOD_REPLY)

    def test_only_the_first_question_is_used(self):
        """A model padding out its budget must not produce a two-part question."""
        cleaned = _clean(f"{GOOD_REPLY} And how did the team respond to that?")
        self.assertEqual(cleaned, GOOD_REPLY)

    def test_a_declarative_probe_is_still_usable(self):
        cleaned = _clean("Tell me about the trade-offs you made there.")
        self.assertEqual(cleaned, "Tell me about the trade-offs you made there.")

    def test_a_short_label_before_a_colon_is_dropped(self):
        """Observed live: the model answered with 'Eg: "<question>'.

        It opened a quote it never closed, so the stray delimiter only became
        strippable after the question was extracted.
        """
        raw = 'Eg: "What specific challenges did you encounter during the migration?'
        self.assertEqual(
            _clean(raw),
            "What specific challenges did you encounter during the migration?",
        )

    def test_other_self_added_headers_are_dropped(self):
        self.assertEqual(_clean(f"Question: {GOOD_REPLY}"), GOOD_REPLY)
        self.assertEqual(_clean(f"Follow-up: {GOOD_REPLY}"), GOOD_REPLY)

    def test_a_real_clause_before_a_colon_survives(self):
        """The header rule must not eat a question that genuinely has a colon."""
        real = "You mentioned two things: which one mattered more?"
        self.assertEqual(_clean(real), real)

    def test_a_truncated_reply_is_rejected(self):
        """Observed live: the token ceiling cut the question mid-word.

        The model spent its budget reasoning first, and the fragment that
        arrived would otherwise have been shown as the interview question.
        """
        truncated = (
            '{"question": "Can you share a specific situation where you faced '
            "competing demands, explain how you"
        )
        self.assertIsNone(_clean(truncated))

    def test_an_overlong_reply_is_bounded(self):
        cleaned = _clean("Why " + ("x" * 5000) + "?")
        self.assertLessEqual(len(cleaned), MAX_FOLLOWUP_CHARS)

    def test_the_question_is_recovered_from_a_narrated_reply(self):
        """Observed live on an off-topic answer: the model narrated its brief.

        Its scratchpad leaked into the reply, but the question it settled on
        was still there in quotes. Recovering that beats discarding the reply:
        re-putting the original question is the right move after an answer
        that ignored it.
        """
        leaked = (
            'We need to ask a follow-up question that steers back to original '
            'question: "What are you most proud of in your career so far?'
        )
        self.assertEqual(
            _clean(leaked), "What are you most proud of in your career so far?"
        )

    def test_reasoning_with_no_recoverable_question_is_rejected(self):
        """Nothing quotable in it, so there is nothing to show the user."""
        self.assertIsNone(
            _clean("We need to ask a follow-up question about their project.")
        )

    def test_inline_word_counting_is_rejected(self):
        """Observed live: told to stay 'under 30 words', it numbered them.

        The count reached the interview screen as part of the question.
        """
        counted = (
            "Can(1) you2 share3 a4 specific5 work6 situation7 where8 you9 "
            "needed10 to11 persuade12 colleagues13?"
        )
        self.assertIsNone(_clean(counted))

    def test_ordinary_numbers_in_a_question_survive(self):
        """The word-count guard must not reject a question about numbers."""
        real = "You cut 3 features in Q4 2023 - which one did you miss most?"
        self.assertEqual(_clean(real), real)

    def test_third_person_planning_language_is_rejected(self):
        self.assertIsNone(_clean("I should ask the candidate about their role?"))
        self.assertIsNone(_clean("As an interviewer, what would you probe here?"))

    def test_empty_and_stub_replies_are_rejected(self):
        self.assertIsNone(_clean(""))
        self.assertIsNone(_clean("   "))
        self.assertIsNone(_clean("Ok?"))
        self.assertIsNone(_clean("<think>unfinished"))


class TestFollowUpGeneration(unittest.IsolatedAsyncioTestCase):
    class _Counting:
        """Records what was asked, so prompt content can be asserted."""

        def __init__(self, reply: str = GOOD_REPLY):
            self.calls = 0
            self.reply = reply
            self.last_messages = None

        async def chat(self, messages, temperature=None, max_tokens=None, **kwargs):
            self.calls += 1
            self.last_messages = messages
            return self.reply

    class _Flaky:
        def __init__(self, fail_times: int):
            self.fail_times = fail_times
            self.calls = 0

        async def chat(self, *args, **kwargs):
            self.calls += 1
            if self.calls <= self.fail_times:
                return ""
            return GOOD_REPLY

    class _Raising:
        async def chat(self, *args, **kwargs):
            raise RuntimeError("connection reset")

    async def test_happy_path_costs_exactly_one_call(self):
        llm = self._Counting()
        question = await generate_follow_up(QUESTION, ANSWER, provider=llm)

        self.assertEqual(question, GOOD_REPLY)
        self.assertEqual(llm.calls, 1, "a follow-up must not cost more than one request")

    async def test_the_answer_is_given_to_the_model(self):
        """A follow-up that ignores the answer is the whole feature failing."""
        llm = self._Counting()
        await generate_follow_up(QUESTION, ANSWER, provider=llm)

        prompt = llm.last_messages[-1]["content"]
        self.assertIn(QUESTION, prompt)
        self.assertIn("billing service", prompt)

    async def test_an_off_topic_answer_is_flagged_to_the_model(self):
        llm = self._Counting()
        await generate_follow_up(QUESTION, ANSWER, relevance=5.0, provider=llm)

        prompt = llm.last_messages[-1]["content"]
        self.assertIn("went off topic", prompt)

    async def test_a_relevant_answer_is_not_flagged(self):
        llm = self._Counting()
        await generate_follow_up(QUESTION, ANSWER, relevance=90.0, provider=llm)

        prompt = llm.last_messages[-1]["content"]
        self.assertNotIn("went off topic", prompt)

    async def test_nothing_to_probe_short_circuits_without_calling_the_llm(self):
        llm = self._Counting()
        self.assertIsNone(await generate_follow_up("", ANSWER, provider=llm))
        self.assertIsNone(await generate_follow_up(QUESTION, "", provider=llm))
        self.assertEqual(llm.calls, 0, "an empty session must not cost a request")

    async def test_recovers_from_a_transient_failure(self):
        flaky = self._Flaky(fail_times=1)
        question = await generate_follow_up(QUESTION, ANSWER, provider=flaky)

        self.assertEqual(question, GOOD_REPLY)
        self.assertEqual(flaky.calls, 2)

    async def test_gives_up_after_the_attempt_budget(self):
        dead = self._Flaky(fail_times=99)
        question = await generate_follow_up(QUESTION, ANSWER, provider=dead)

        self.assertIsNone(question, "a generic fallback question is worse than none")
        self.assertEqual(dead.calls, FOLLOWUP_ATTEMPTS)

    async def test_an_exception_is_not_propagated(self):
        """A dead provider ends the interview; it must not break the session."""
        self.assertIsNone(await generate_follow_up(QUESTION, ANSWER, provider=self._Raising()))


if __name__ == "__main__":
    unittest.main()
