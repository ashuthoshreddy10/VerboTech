"""Streak reminder job.

Run hourly. Each pass nudges only the users whose local clock has just entered
the evening window and whose streak is actually at risk, so the hourly cadence
is what makes a single job serve every timezone.

    python -m jobs.send_reminders            # send
    python -m jobs.send_reminders --dry-run  # report what it would send

Schedule it with cron:

    0 * * * * cd /app && python -m jobs.send_reminders >> /var/log/verbotech-reminders.log 2>&1

with Windows Task Scheduler (hourly trigger), or with Celery Beat by adding
``workers.tasks.send_streak_reminders`` to ``beat_schedule``.
"""
from __future__ import annotations

import argparse
import logging
import sys

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover - optional dependency
    pass

from db import PushSubscription, UserStreak, init_db, session_scope  # noqa: E402
from logging_config import configure_logging  # noqa: E402
from monitoring import start_monitoring  # noqa: E402
from notifications import (  # noqa: E402
    build_reminder,
    push_is_configured,
    reminder_is_due,
    run_streak_reminders,
)
from streaks import local_date, streak_is_live  # noqa: E402

logger = logging.getLogger("verbotech.reminders")


def dry_run() -> int:
    """Report who would be notified without sending anything."""
    with session_scope() as db:
        subscriptions = db.query(PushSubscription).all()
        if not subscriptions:
            print("No push subscriptions registered.")
            return 0

        due_count = 0
        print(f"{len(subscriptions)} subscription(s):\n")
        for sub in subscriptions:
            streak_row = (
                db.query(UserStreak).filter(UserStreak.user_id == sub.user_id).first()
            )
            due, reason = reminder_is_due(sub, streak_row)
            offset = sub.tz_offset_minutes or 0
            today = local_date(offset)
            live = (
                streak_is_live(
                    today, streak_row.last_practice_date, streak_row.current_streak or 0
                )
                if streak_row
                else 0
            )
            marker = "SEND" if due else "skip"
            print(
                f"  [{marker}] user={sub.user_id[:12]}… tz={offset:+d}m "
                f"local={today} streak={live} reason={reason}"
            )
            if due:
                due_count += 1
                payload = build_reminder(live, None)
                print(f"           -> {payload['title']} | {payload['body']}")

        print(f"\n{due_count} notification(s) would be sent.")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Send streak reminder notifications.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="report what would be sent without sending it",
    )
    args = parser.parse_args()

    configure_logging()
    start_monitoring()
    init_db()

    if not push_is_configured():
        # Unset keys mean notifications are deliberately switched off, which is
        # a supported configuration - not a failure. Exiting non-zero here made
        # the hourly loop log an ERROR and print "reminder run failed" forever
        # on any deployment that simply does not want push.
        logger.warning(
            "Push notifications are disabled (VAPID_PUBLIC_KEY / "
            "VAPID_PRIVATE_KEY are unset). Nothing to do. Run "
            "`python -m jobs.generate_vapid_keys` to enable them."
        )
        return 0

    if args.dry_run:
        return dry_run()

    result = run_streak_reminders()
    stats = result.as_dict()
    logger.info("Reminder run: %s", stats)
    print(
        f"sent={stats['sent']} considered={stats['considered']} "
        f"expired={stats['expired']} failed={stats['failed']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
