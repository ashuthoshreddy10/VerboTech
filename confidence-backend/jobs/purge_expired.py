"""Erase transcripts and detailed reports past their retention period.

    python -m jobs.purge_expired

Scores and per-skill averages stay, so progress charts keep working. So do the
numbers in behaviour_snapshots.
"""
from __future__ import annotations

import datetime
import logging
import os

from db import (
    AnswerArena, Claim, ClaimLink, ReasoningGraph, SessionData, TrainingRun, UsageEvent, UserPreference,
    session_scope,
)
from usage import KEEP_DAYS

logger = logging.getLogger(__name__)


def _purge(db, cutoff: datetime.datetime, *who) -> int:
    """Erase words older than ``cutoff``. ``who`` filters a model by owner."""

    def owned(model):
        return db.query(model).filter(*(rule(model) for rule in who))

    old = [r.id for r in owned(Claim).filter(Claim.created_at < cutoff).with_entities(Claim.id).all()]
    for start in range(0, len(old), 500):
        ids = old[start : start + 500]
        db.query(ClaimLink).filter(ClaimLink.earlier_id.in_(ids) | ClaimLink.later_id.in_(ids)).delete(
            synchronize_session=False
        )
        db.query(Claim).filter(Claim.id.in_(ids)).delete(synchronize_session=False)
    for model in (ReasoningGraph, AnswerArena, TrainingRun):
        owned(model).filter(model.created_at < cutoff).delete(synchronize_session=False)
    return (
        owned(SessionData)
        .filter(SessionData.timestamp < cutoff, SessionData.report_json.isnot(None))
        .update({"transcript": None, "report_json": None}, synchronize_session=False)
    )


def purge(days: int, now: datetime.datetime | None = None) -> int:
    """Apply the server's limit to everyone, and any shorter one a person chose."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    with session_scope() as db:
        count = _purge(db, now - datetime.timedelta(days=days)) if days > 0 else 0
        for row in db.query(UserPreference).filter(UserPreference.retention_days.isnot(None)).all():
            count += _purge(
                db, now - datetime.timedelta(days=row.retention_days),
                lambda model, uid=row.user_id: model.user_id == uid,
            )
        db.query(UsageEvent).filter(UsageEvent.created_at < now - datetime.timedelta(days=KEEP_DAYS)).delete(
            synchronize_session=False
        )
        return count


def purge_as_configured() -> int:
    return purge(int(os.getenv("TRANSCRIPT_RETENTION_DAYS", "365")))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    logger.info("Purged %d expired reports", purge_as_configured())
