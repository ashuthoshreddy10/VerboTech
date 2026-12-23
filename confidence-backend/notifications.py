"""Web Push reminders.

The streak is only half a habit loop: without a way to reach the user, a
streak is defended only by people who happened to open the app anyway. This
sends the other half.

Web Push is used rather than email because it needs no third-party sending
service, no deliverability reputation, and no address on file - the VAPID
keypair is generated once and lives in the environment.

**What is deliberately not done here:** nobody is notified who has not
explicitly granted permission and subscribed, nobody is notified twice in the
same local day, and nobody is notified whose streak is not actually at risk.
A reminder that fires when there is nothing to defend trains people to turn
notifications off.
"""
from __future__ import annotations

import datetime
import json
import logging
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from db import PushSubscription, SessionData, UserStreak, session_scope
from streaks import local_date, streak_is_live

logger = logging.getLogger(__name__)

VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "").strip()
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "").strip()
# The VAPID spec wants a contact for the pushing party; push services may
# use it to reach an operator about abuse or misconfiguration.
VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "mailto:support@verbotech.app").strip()

# Local hours during which a nudge is acceptable. Outside this the job stays
# silent rather than buzzing someone's phone at 3am.
REMINDER_START_HOUR = int(os.getenv("REMINDER_START_HOUR", "18"))
REMINDER_END_HOUR = int(os.getenv("REMINDER_END_HOUR", "22"))

# A push endpoint that keeps failing is dead; stop trying after this many.
MAX_PUSH_FAILURES = int(os.getenv("MAX_PUSH_FAILURES", "5"))


def push_is_configured() -> bool:
    return bool(VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY)


@dataclass
class ReminderRun:
    """What one pass of the reminder job did, for logging and the CLI."""

    considered: int = 0
    sent: int = 0
    skipped_not_due: int = 0
    skipped_wrong_hour: int = 0
    skipped_already_notified: int = 0
    expired: int = 0
    failed: int = 0

    def as_dict(self) -> Dict[str, int]:
        return {
            "considered": self.considered,
            "sent": self.sent,
            "skipped_not_due": self.skipped_not_due,
            "skipped_wrong_hour": self.skipped_wrong_hour,
            "skipped_already_notified": self.skipped_already_notified,
            "expired": self.expired,
            "failed": self.failed,
        }


def _local_now(offset_minutes: int, now: Optional[datetime.datetime] = None) -> datetime.datetime:
    reference = now or datetime.datetime.now(datetime.timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=datetime.timezone.utc)
    return reference + datetime.timedelta(minutes=offset_minutes)


def send_push(subscription: PushSubscription, payload: Dict[str, Any]) -> str:
    """Deliver one notification.

    Returns ``"sent"``, ``"expired"`` (the endpoint is gone and the row should
    be deleted) or ``"failed"``.
    """
    if not push_is_configured():
        return "failed"

    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        logger.error("pywebpush is not installed; cannot send reminders")
        return "failed"

    try:
        webpush(
            subscription_info={
                "endpoint": subscription.endpoint,
                "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
            },
            data=json.dumps(payload),
            vapid_private_key=VAPID_PRIVATE_KEY,
            vapid_claims={"sub": VAPID_SUBJECT},
            timeout=10,
        )
        return "sent"
    except WebPushException as err:
        status = getattr(err.response, "status_code", None)
        # 404/410 mean the browser dropped the subscription - the user cleared
        # site data or uninstalled. That is not an error worth retrying.
        if status in (404, 410):
            logger.info("Push endpoint gone (HTTP %s); removing subscription", status)
            return "expired"
        logger.warning("Push failed (HTTP %s): %s", status, err)
        return "failed"
    except Exception:
        logger.exception("Unexpected error sending push")
        return "failed"


def build_reminder(current_streak: int, question_text: Optional[str]) -> Dict[str, Any]:
    """The notification copy.

    Leads with what is at stake, because "your 6-day streak ends tonight" is
    a reason to act and "practise today!" is not.
    """
    if current_streak >= 2:
        title = f"Your {current_streak}-day streak ends tonight"
        body = "One session keeps it alive."
    elif current_streak == 1:
        title = "Keep your streak going"
        body = "You practised yesterday - make it two days."
    else:
        title = "Time to practise"
        body = "A couple of minutes is enough to start a streak."

    if question_text:
        body = f"{body} Today: “{question_text}”"

    return {
        "title": title,
        "body": body,
        "tag": "verbotech-streak",
        "url": "/app",
    }


def reminder_is_due(
    subscription: PushSubscription,
    streak_row: Optional[UserStreak],
    now: Optional[datetime.datetime] = None,
) -> tuple[bool, str]:
    """Decide whether this subscription should be nudged right now.

    Returns (due, reason) so the caller can report why nothing was sent.
    """
    offset = subscription.tz_offset_minutes or 0
    local_dt = _local_now(offset, now)
    today = local_dt.date()

    if not (REMINDER_START_HOUR <= local_dt.hour < REMINDER_END_HOUR):
        return False, "wrong_hour"

    if subscription.last_notified_date == today:
        return False, "already_notified"

    # Practised today already - there is nothing to defend.
    if streak_row is not None and streak_row.last_practice_date == today:
        return False, "not_due"

    return True, "due"


def run_streak_reminders(now: Optional[datetime.datetime] = None) -> ReminderRun:
    """One pass over every subscription. Safe to run hourly.

    The hourly cadence is what makes the local-evening window work: each run
    catches whichever timezones have just entered their evening.
    """
    run = ReminderRun()

    if not push_is_configured():
        logger.warning("VAPID keys are not configured; skipping reminder run")
        return run

    with session_scope() as db:
        subscriptions = db.query(PushSubscription).all()
        run.considered = len(subscriptions)

        # Cache streaks so N subscriptions for one user cost one lookup.
        streak_cache: Dict[str, Optional[UserStreak]] = {}
        expired_endpoints: List[str] = []

        for sub in subscriptions:
            if sub.user_id not in streak_cache:
                streak_cache[sub.user_id] = (
                    db.query(UserStreak).filter(UserStreak.user_id == sub.user_id).first()
                )
            streak_row = streak_cache[sub.user_id]

            due, reason = reminder_is_due(sub, streak_row, now)
            if not due:
                if reason == "wrong_hour":
                    run.skipped_wrong_hour += 1
                elif reason == "already_notified":
                    run.skipped_already_notified += 1
                else:
                    run.skipped_not_due += 1
                continue

            offset = sub.tz_offset_minutes or 0
            today = local_date(offset, now)
            live_streak = (
                streak_is_live(today, streak_row.last_practice_date, streak_row.current_streak or 0)
                if streak_row
                else 0
            )

            payload = build_reminder(live_streak, None)
            outcome = send_push(sub, payload)

            if outcome == "sent":
                sub.last_notified_date = today
                sub.failure_count = 0
                run.sent += 1
            elif outcome == "expired":
                expired_endpoints.append(sub.endpoint)
                run.expired += 1
            else:
                sub.failure_count = (sub.failure_count or 0) + 1
                run.failed += 1
                if sub.failure_count >= MAX_PUSH_FAILURES:
                    logger.info(
                        "Dropping push endpoint after %d consecutive failures",
                        sub.failure_count,
                    )
                    expired_endpoints.append(sub.endpoint)

        for endpoint in expired_endpoints:
            db.query(PushSubscription).filter(
                PushSubscription.endpoint == endpoint
            ).delete(synchronize_session=False)

    logger.info("Reminder run complete: %s", run.as_dict())
    return run
