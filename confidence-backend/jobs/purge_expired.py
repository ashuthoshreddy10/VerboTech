"""Erase transcripts and detailed reports past their retention period.

    python -m jobs.purge_expired

Scores and per-skill averages stay, so progress charts keep working.
"""
from __future__ import annotations

import datetime
import logging
import os

from db import SessionData, session_scope

logger = logging.getLogger(__name__)


def purge(days: int, now: datetime.datetime | None = None) -> int:
    if days <= 0:
        return 0
    cutoff = (now or datetime.datetime.now(datetime.timezone.utc)) - datetime.timedelta(days=days)
    with session_scope() as db:
        return (
            db.query(SessionData)
            .filter(SessionData.timestamp < cutoff, SessionData.report_json.isnot(None))
            .update({"transcript": None, "report_json": None}, synchronize_session=False)
        )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    logger.info("Purged %d expired reports", purge(int(os.getenv("TRANSCRIPT_RETENTION_DAYS", "365"))))
