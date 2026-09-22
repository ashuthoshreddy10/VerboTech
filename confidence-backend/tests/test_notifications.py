"""Reminder scheduling rules.

A reminder that fires at the wrong time, twice, or when there is nothing to
defend trains people to turn notifications off permanently - and the browser
never asks again after that. These pin the conditions under which one is sent.
"""
from __future__ import annotations

import datetime as dt
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_notifications.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")

import notifications  # noqa: E402
from notifications import build_reminder, reminder_is_due  # noqa: E402

TODAY = dt.date(2026, 9, 13)
YESTERDAY = TODAY - dt.timedelta(days=1)


class _Sub:
    """Stand-in for a PushSubscription row."""

    def __init__(self, tz_offset_minutes=0, last_notified_date=None):
        self.tz_offset_minutes = tz_offset_minutes
        self.last_notified_date = last_notified_date
        self.user_id = "u1"
        self.endpoint = "https://push.example/abc"
        self.failure_count = 0


class _Streak:
    def __init__(self, last_practice_date=None, current_streak=0):
        self.last_practice_date = last_practice_date
        self.current_streak = current_streak
        self.longest_streak = current_streak


def _utc(hour, minute=0):
    return dt.datetime(2026, 9, 13, hour, minute, tzinfo=dt.timezone.utc)


class TestReminderTiming(unittest.TestCase):
    def test_sent_during_the_local_evening(self):
        sub = _Sub(tz_offset_minutes=0)
        due, reason = reminder_is_due(sub, _Streak(YESTERDAY, 3), _utc(19))
        self.assertTrue(due, reason)

    def test_not_sent_in_the_middle_of_the_night(self):
        sub = _Sub(tz_offset_minutes=0)
        due, reason = reminder_is_due(sub, _Streak(YESTERDAY, 3), _utc(3))
        self.assertFalse(due)
        self.assertEqual(reason, "wrong_hour")

    def test_not_sent_in_the_morning(self):
        """Too early to know whether they will practise today."""
        sub = _Sub(tz_offset_minutes=0)
        due, reason = reminder_is_due(sub, _Streak(YESTERDAY, 3), _utc(9))
        self.assertFalse(due)
        self.assertEqual(reason, "wrong_hour")

    def test_window_follows_the_users_timezone(self):
        """13:00 UTC is evening in Delhi (+5:30) but mid-morning in New York."""
        streak = _Streak(YESTERDAY, 3)
        delhi = _Sub(tz_offset_minutes=330)
        new_york = _Sub(tz_offset_minutes=-240)

        self.assertTrue(reminder_is_due(delhi, streak, _utc(13))[0])
        self.assertFalse(reminder_is_due(new_york, streak, _utc(13))[0])


class TestReminderSuppression(unittest.TestCase):
    def test_not_sent_if_already_practised_today(self):
        """Nothing is at risk, so there is nothing to say."""
        sub = _Sub(tz_offset_minutes=0)
        due, reason = reminder_is_due(sub, _Streak(TODAY, 4), _utc(19))
        self.assertFalse(due)
        self.assertEqual(reason, "not_due")

    def test_not_sent_twice_in_one_day(self):
        sub = _Sub(tz_offset_minutes=0, last_notified_date=TODAY)
        due, reason = reminder_is_due(sub, _Streak(YESTERDAY, 3), _utc(20))
        self.assertFalse(due)
        self.assertEqual(reason, "already_notified")

    def test_yesterdays_notification_does_not_suppress_today(self):
        sub = _Sub(tz_offset_minutes=0, last_notified_date=YESTERDAY)
        due, _ = reminder_is_due(sub, _Streak(YESTERDAY, 3), _utc(19))
        self.assertTrue(due)

    def test_user_with_no_streak_yet_is_still_reminded(self):
        """Someone who has never practised is exactly who a nudge is for."""
        sub = _Sub(tz_offset_minutes=0)
        due, _ = reminder_is_due(sub, None, _utc(19))
        self.assertTrue(due)


class TestReminderCopy(unittest.TestCase):
    def test_multi_day_streak_leads_with_what_is_at_stake(self):
        payload = build_reminder(6, None)
        self.assertIn("6-day streak", payload["title"])

    def test_single_day_streak_invites_a_second(self):
        payload = build_reminder(1, None)
        self.assertIn("two days", payload["body"])

    def test_no_streak_is_not_framed_as_a_loss(self):
        payload = build_reminder(0, None)
        self.assertNotIn("streak ends", payload["title"].lower())

    def test_question_is_included_when_supplied(self):
        payload = build_reminder(3, "Tell me about yourself.")
        self.assertIn("Tell me about yourself.", payload["body"])

    def test_notifications_collapse_rather_than_stack(self):
        """A stable tag means a second reminder replaces the first."""
        self.assertEqual(build_reminder(2, None)["tag"], "verbotech-streak")


class TestPushConfiguration(unittest.TestCase):
    def test_unconfigured_server_sends_nothing(self):
        with patch.object(notifications, "VAPID_PUBLIC_KEY", ""), patch.object(
            notifications, "VAPID_PRIVATE_KEY", ""
        ):
            self.assertFalse(notifications.push_is_configured())
            run = notifications.run_streak_reminders()
            self.assertEqual(run.sent, 0)

    def test_send_push_reports_failure_when_unconfigured(self):
        with patch.object(notifications, "VAPID_PRIVATE_KEY", ""), patch.object(
            notifications, "VAPID_PUBLIC_KEY", ""
        ):
            self.assertEqual(notifications.send_push(_Sub(), {"title": "x"}), "failed")


if __name__ == "__main__":
    unittest.main()
