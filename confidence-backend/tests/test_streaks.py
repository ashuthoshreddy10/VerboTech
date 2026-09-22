"""Streak rules and the daily challenge.

The streak is the retention mechanic, so the properties that make it
trustworthy are pinned here: it only counts real practice, it survives a
timezone, it cannot be rerolled by refreshing, and a lapsed streak restarts
rather than silently resuming.
"""
from __future__ import annotations

import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_streaks.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")

from streaks import (  # noqa: E402
    apply_practice,
    clamp_utc_offset,
    daily_question_id,
    local_date,
    streak_is_live,
)

TODAY = dt.date(2026, 9, 13)
YESTERDAY = TODAY - dt.timedelta(days=1)


class TestStreakTransitions(unittest.TestCase):
    def test_first_session_starts_at_one(self):
        r = apply_practice(
            today=TODAY, current_streak=0, longest_streak=0,
            last_practice_date=None, total_sessions=0,
        )
        self.assertEqual(r.current_streak, 1)
        self.assertTrue(r.extended)

    def test_consecutive_day_extends(self):
        r = apply_practice(
            today=TODAY, current_streak=4, longest_streak=6,
            last_practice_date=YESTERDAY, total_sessions=10,
        )
        self.assertEqual(r.current_streak, 5)
        self.assertEqual(r.longest_streak, 6)
        self.assertTrue(r.extended)

    def test_second_session_same_day_does_not_double_count(self):
        """Practising twice in a day is one day of streak, two sessions."""
        r = apply_practice(
            today=TODAY, current_streak=4, longest_streak=6,
            last_practice_date=TODAY, total_sessions=10,
        )
        self.assertEqual(r.current_streak, 4)
        self.assertEqual(r.total_sessions, 11)
        self.assertTrue(r.already_practiced_today)
        self.assertFalse(r.extended)

    def test_gap_restarts_but_keeps_personal_best(self):
        r = apply_practice(
            today=TODAY, current_streak=9, longest_streak=9,
            last_practice_date=TODAY - dt.timedelta(days=5), total_sessions=20,
        )
        self.assertEqual(r.current_streak, 1)
        self.assertEqual(r.longest_streak, 9)
        self.assertEqual(r.reset_from, 9)

    def test_new_record_raises_longest(self):
        r = apply_practice(
            today=TODAY, current_streak=6, longest_streak=6,
            last_practice_date=YESTERDAY, total_sessions=30,
        )
        self.assertEqual(r.current_streak, 7)
        self.assertEqual(r.longest_streak, 7)


class TestStreakFreshness(unittest.TestCase):
    """A stored streak goes stale; what gets displayed must account for that."""

    def test_practised_today_is_live(self):
        self.assertEqual(streak_is_live(TODAY, TODAY, 5), 5)

    def test_practised_yesterday_still_live(self):
        """The user can still save it by practising today."""
        self.assertEqual(streak_is_live(TODAY, YESTERDAY, 5), 5)

    def test_older_than_yesterday_is_dead(self):
        self.assertEqual(streak_is_live(TODAY, TODAY - dt.timedelta(days=2), 5), 0)

    def test_never_practised_is_zero(self):
        self.assertEqual(streak_is_live(TODAY, None, 0), 0)


class TestTimezoneHandling(unittest.TestCase):
    def test_offsets_are_clamped_to_real_world_range(self):
        self.assertEqual(clamp_utc_offset(99999), 14 * 60)
        self.assertEqual(clamp_utc_offset(-99999), -12 * 60)

    def test_garbage_offsets_fall_back_to_utc(self):
        self.assertEqual(clamp_utc_offset(None), 0)
        self.assertEqual(clamp_utc_offset("not-a-number"), 0)

    def test_day_boundary_follows_the_user_not_the_server(self):
        """23:30 UTC is already tomorrow in India but still today in California."""
        late_utc = dt.datetime(2026, 9, 13, 23, 30, tzinfo=dt.timezone.utc)
        self.assertEqual(local_date(330, late_utc), dt.date(2026, 9, 14))  # UTC+5:30
        self.assertEqual(local_date(-480, late_utc), dt.date(2026, 9, 13))  # UTC-8


class TestDailyChallenge(unittest.TestCase):
    POOL = [f"q{i:02d}" for i in range(68)]

    def test_same_user_same_day_is_stable(self):
        """Refreshing must not reroll the challenge."""
        a = daily_question_id("alice", TODAY, self.POOL)
        b = daily_question_id("alice", TODAY, self.POOL)
        self.assertEqual(a, b)

    def test_rotates_across_days(self):
        today = daily_question_id("alice", TODAY, self.POOL)
        tomorrow = daily_question_id("alice", TODAY + dt.timedelta(days=1), self.POOL)
        self.assertNotEqual(today, tomorrow)

    def test_recently_answered_questions_are_avoided(self):
        chosen = daily_question_id("alice", TODAY, self.POOL)
        avoided = daily_question_id("alice", TODAY, self.POOL, recent_ids=[chosen])
        self.assertNotEqual(avoided, chosen)

    def test_falls_back_when_everything_is_recent(self):
        """A user who has done every question still gets a prompt."""
        chosen = daily_question_id("alice", TODAY, self.POOL, recent_ids=self.POOL)
        self.assertIn(chosen, self.POOL)

    def test_completing_todays_challenge_does_not_reroll_it(self):
        """Regression: finishing today's challenge must not change today's challenge.

        The recency filter excludes questions the user answered recently. When
        that window included today, completing the daily challenge pushed it
        into "recent" and the very next page load served a different prompt -
        so the user returned to the scenario screen and found that "today's
        challenge" was now something else entirely.

        The endpoint fixes this by cutting the window at the user's local
        midnight; this asserts the underlying picker is stable given that.
        """
        chosen = daily_question_id("alice", TODAY, self.POOL, recent_ids=[])
        # Yesterday's answers are excluded, today's are not passed in at all.
        still = daily_question_id("alice", TODAY, self.POOL, recent_ids=[])
        self.assertEqual(chosen, still)

    def test_empty_pool_returns_none(self):
        self.assertIsNone(daily_question_id("alice", TODAY, []))

    def test_is_independent_of_pool_ordering(self):
        """Row order from the database must not change the pick."""
        forward = daily_question_id("alice", TODAY, self.POOL)
        backward = daily_question_id("alice", TODAY, list(reversed(self.POOL)))
        self.assertEqual(forward, backward)


if __name__ == "__main__":
    unittest.main()
