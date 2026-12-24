"""What happened, counted. Never what anybody said.

Enough to see whether a pilot is healthy: how many answers were scored, how long
it took, what failed. No transcript, question or score is ever recorded here.
"""
from __future__ import annotations

import logging
from typing import Optional

from db import UsageEvent, session_scope

logger = logging.getLogger(__name__)

KEEP_DAYS = 90


def record(
    kind: str, outcome: str, *, user_id: Optional[str] = None,
    seconds: Optional[float] = None, detail: Optional[str] = None,
) -> None:
    """Counting must never break the thing being counted."""
    try:
        with session_scope() as db:
            db.add(UsageEvent(
                kind=kind, outcome=outcome[:60], user_id=user_id, seconds=seconds, detail=(detail or "")[:200] or None,
            ))
    except Exception:
        logger.exception("Could not record a usage event")


# "delivery_only" was scored, but the AI judge was unreachable, so nothing
# checked whether the question was answered.
SCORED = ("scored", "delivery_only")


def answer_outcome(result: dict) -> str:
    if not result.get("valid"):
        return str(result.get("status") or "unknown")
    return "delivery_only" if result.get("score_kind") == "delivery_only" else "scored"
