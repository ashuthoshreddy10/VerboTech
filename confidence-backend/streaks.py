"""Daily practice streaks and the daily challenge.

The habit loop is the reason someone opens the app tomorrow, so the rules are
kept here in one place, free of FastAPI and SQLAlchemy session plumbing, and
unit-tested directly.

Two decisions worth stating up front:

**Only a scored session counts.** Starting a session and immediately ending it
produces no speech evidence and no score, and must not extend a streak -
otherwise the streak measures app-opening, not practice, and stops meaning
anything to the person holding it.

**The day boundary is the user's, not the server's.** A streak that breaks at
midnight UTC is wrong for most of the world. The client sends its UTC offset
and the server derives the local date from it, clamped to the real range of
world timezones so the value cannot be used to manufacture a streak.
"""
from __future__ import annotations

import datetime
import hashlib
import logging
from dataclasses import dataclass
from typing import List, Optional, Sequence

logger = logging.getLogger(__name__)

# Real UTC offsets run from -12:00 (Baker Island) to +14:00 (Kiritimati).
MIN_UTC_OFFSET_MINUTES = -12 * 60
MAX_UTC_OFFSET_MINUTES = 14 * 60


def clamp_utc_offset(offset_minutes: Optional[int]) -> int:
    """Constrain a client-supplied UTC offset to values that actually exist."""
    if offset_minutes is None:
        return 0
    try:
        value = int(offset_minutes)
    except (TypeError, ValueError):
        return 0
    return max(MIN_UTC_OFFSET_MINUTES, min(MAX_UTC_OFFSET_MINUTES, value))


def local_date(offset_minutes: Optional[int], now: Optional[datetime.datetime] = None) -> datetime.date:
    """The calendar date it currently is for a client at this UTC offset."""
    reference = now or datetime.datetime.now(datetime.timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=datetime.timezone.utc)
    shifted = reference + datetime.timedelta(minutes=clamp_utc_offset(offset_minutes))
    return shifted.date()


@dataclass(frozen=True)
class StreakUpdate:
    """The outcome of recording one practice day."""

    current_streak: int
    longest_streak: int
    last_practice_date: datetime.date
    total_sessions: int
    extended: bool  # the streak grew today
    already_practiced_today: bool
    reset_from: Optional[int] = None  # previous streak length, when broken


def apply_practice(
    *,
    today: datetime.date,
    current_streak: int,
    longest_streak: int,
    last_practice_date: Optional[datetime.date],
    total_sessions: int,
) -> StreakUpdate:
    """Fold one completed, scored session into a user's streak state.

    * same day  -> nothing changes except the session count
    * yesterday -> the streak extends
    * anything else (including a first session) -> the streak restarts at 1
    """
    total = max(0, total_sessions) + 1

    if last_practice_date == today:
        return StreakUpdate(
            current_streak=current_streak,
            longest_streak=max(longest_streak, current_streak),
            last_practice_date=today,
            total_sessions=total,
            extended=False,
            already_practiced_today=True,
        )

    if last_practice_date is not None and last_practice_date == today - datetime.timedelta(days=1):
        new_streak = max(1, current_streak) + 1
        return StreakUpdate(
            current_streak=new_streak,
            longest_streak=max(longest_streak, new_streak),
            last_practice_date=today,
            total_sessions=total,
            extended=True,
            already_practiced_today=False,
        )

    broke_from = current_streak if (last_practice_date is not None and current_streak > 1) else None
    return StreakUpdate(
        current_streak=1,
        longest_streak=max(longest_streak, 1),
        last_practice_date=today,
        total_sessions=total,
        extended=True,
        already_practiced_today=False,
        reset_from=broke_from,
    )


def streak_is_live(
    today: datetime.date, last_practice_date: Optional[datetime.date], current_streak: int
) -> int:
    """The streak as it should be *displayed* right now.

    Stored state is only updated when someone practises, so a streak from three
    days ago is stale by the time it is read back. A streak survives today
    (not yet practised, still can) and yesterday; older than that it is zero.
    """
    if last_practice_date is None or current_streak <= 0:
        return 0
    gap = (today - last_practice_date).days
    if gap <= 1:
        return current_streak
    return 0


def daily_question_id(
    user_id: str,
    day: datetime.date,
    pool: Sequence[str],
    recent_ids: Optional[Sequence[str]] = None,
) -> Optional[str]:
    """Pick a stable daily challenge for one user.

    Deterministic in (user, day): the same person asking twice in a day gets
    the same prompt, so the challenge cannot be rerolled by refreshing, but two
    people get different ones. Questions the user answered recently are
    excluded unless that would leave nothing to choose from.
    """
    if not pool:
        return None

    recent = set(recent_ids or ())
    candidates: List[str] = [qid for qid in pool if qid not in recent] or list(pool)
    candidates.sort()  # stable ordering regardless of DB row order

    digest = hashlib.sha256(f"{user_id}:{day.isoformat()}".encode("utf-8")).digest()
    index = int.from_bytes(digest[:8], "big") % len(candidates)
    return candidates[index]
