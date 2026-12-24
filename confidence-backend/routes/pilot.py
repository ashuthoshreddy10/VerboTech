"""Running a small invited trial: invitations, feedback, and whether it works.

Admins see counts, timings, technical errors, and the feedback people chose to
send. They never see a transcript, a recording, a question or a score.
"""
from __future__ import annotations

import datetime
import os
import re
from collections import Counter, defaultdict
from statistics import median
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

import access
import usage
from auth import AuthenticatedUser, get_current_user, get_signed_in_user
from db import PilotFeedback, PilotMember, SessionData, TrainingRun, UsageEvent, UserConsent, as_utc, get_db
from rate_limit import limiter

router = APIRouter(prefix="/api/pilot", tags=["pilot"])

_EMAIL = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+")
MAX_MEMBERS = int(os.getenv("PILOT_MAX_MEMBERS", "50"))


def admin(user: AuthenticatedUser = Depends(get_current_user), db: Session = Depends(get_db)) -> AuthenticatedUser:
    if access.check(db, user).role != "admin":
        raise HTTPException(404, "Not found.")
    return user


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


# Answers people who are signed in but not invited, so the site can explain.
@router.get("/access")
@limiter.limit("60/minute")
def my_access(
    request: Request, user: AuthenticatedUser = Depends(get_signed_in_user), db: Session = Depends(get_db)
) -> Dict[str, Any]:
    from routes.benchmark import is_rater

    got = access.check(db, user)
    return {
        "allowed": got.allowed, "reason": got.reason, "message": access.MESSAGES.get(got.reason or "", ""),
        "admin": got.allowed and got.role == "admin", "rater": got.allowed and is_rater(user, got),
        "invite_only": access.invite_only(),
    }


class FeedbackBody(BaseModel):
    kind: Literal["problem", "idea", "score", "other"]
    message: str = Field(max_length=2000)
    rating: Optional[int] = Field(default=None, ge=1, le=5)
    page: str = Field(default="", max_length=100)

    @field_validator("message")
    @classmethod
    def said_something(cls, value: str) -> str:
        if len(value.strip()) < 3:
            raise ValueError("Write a few words first.")
        return value.strip()


@router.post("/feedback", status_code=201)
@limiter.limit("10/minute")
def send_feedback(
    request: Request, body: FeedbackBody,
    user: AuthenticatedUser = Depends(get_current_user), db: Session = Depends(get_db),
) -> Dict[str, str]:
    db.add(PilotFeedback(user_id=user.uid, kind=body.kind, message=body.message, rating=body.rating, page=body.page))
    db.commit()
    return {"status": "recorded"}


class Invitation(BaseModel):
    # In the body, never the address: addresses end up in logs.
    email: str = Field(max_length=254)
    role: Literal["participant", "rater", "admin"] = "participant"

    @field_validator("email")
    @classmethod
    def looks_right(cls, value: str) -> str:
        value = access.clean_email(value)
        if not _EMAIL.fullmatch(value):
            raise ValueError("That is not an email address.")
        return value


def invite(db: Session, email: str, role: str, invited_by: str) -> PilotMember:
    """Add someone, change their role, or let them back in."""
    row = db.query(PilotMember).filter(PilotMember.email == email).first()
    if row is None or row.revoked_at is not None:
        active = db.query(func.count(PilotMember.email)).filter(PilotMember.revoked_at.is_(None)).scalar()
        if active >= MAX_MEMBERS:
            raise HTTPException(409, f"The trial is limited to {MAX_MEMBERS} people. Remove someone first.")
    if row is None:
        row = PilotMember(email=email, invited_by=invited_by)
        db.add(row)
    row.role, row.revoked_at = role, None
    db.commit()
    return row


def revoke(db: Session, email: str) -> bool:
    row = db.query(PilotMember).filter(PilotMember.email == email, PilotMember.revoked_at.is_(None)).first()
    if row is None:
        return False
    row.revoked_at = _now()
    db.commit()
    return True


@router.get("/members")
@limiter.limit("60/minute")
def members(request: Request, _: AuthenticatedUser = Depends(admin), db: Session = Depends(get_db)) -> Dict[str, Any]:
    last = dict(
        db.query(UsageEvent.user_id, func.max(UsageEvent.created_at))
        .filter(UsageEvent.user_id.isnot(None)).group_by(UsageEvent.user_id).all()
    )
    consented = {c.user_id for c in db.query(UserConsent.user_id).all()}

    def when(value) -> Optional[str]:
        return as_utc(value).isoformat() if value else None

    return {
        "limit": MAX_MEMBERS,
        "members": [
            {
                "email": m.email, "role": m.role, "invited_at": when(m.created_at), "joined_at": when(m.joined_at),
                "last_active": when(last.get(m.user_id)) if m.user_id else None,
                "consented": m.user_id in consented,
                "status": "removed" if m.revoked_at else "joined" if m.joined_at else "invited",
            }
            for m in db.query(PilotMember).order_by(PilotMember.created_at).all()
        ],
    }


@router.post("/members", status_code=201)
@limiter.limit("60/minute")
def add_member(
    request: Request, body: Invitation, who: AuthenticatedUser = Depends(admin), db: Session = Depends(get_db)
) -> Dict[str, str]:
    row = db.query(PilotMember).filter(PilotMember.email == body.email).first()
    if row is not None and row.user_id == who.uid and body.role != "admin":
        raise HTTPException(409, "You cannot remove your own admin role.")
    invite(db, body.email, body.role, who.uid)
    return {"status": "invited"}


@router.post("/members/remove")
@limiter.limit("60/minute")
def remove_member(
    request: Request, body: Invitation, who: AuthenticatedUser = Depends(admin), db: Session = Depends(get_db)
) -> Dict[str, str]:
    row = db.query(PilotMember).filter(PilotMember.email == body.email).first()
    if row is not None and row.user_id == who.uid:
        raise HTTPException(409, "You cannot remove yourself.")
    if not revoke(db, body.email):
        raise HTTPException(404, "That person is not in the trial.")
    return {"status": "removed"}


def _share(values: List[float], part: float) -> Optional[float]:
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(len(ordered) * part))], 1) if ordered else None


@router.get("/health")
@limiter.limit("60/minute")
def health(request: Request, _: AuthenticatedUser = Depends(admin), db: Session = Depends(get_db)) -> Dict[str, Any]:
    """The last seven days, as counts."""
    import main
    from workers.celery_app import broker_is_reachable

    since = _now() - datetime.timedelta(days=7)
    events = db.query(UsageEvent).filter(UsageEvent.created_at >= since).all()
    answers = [e for e in events if e.kind == "answer"]
    outcomes = Counter(e.outcome for e in answers)
    scored = [e for e in answers if e.outcome in usage.SCORED]
    times = [e.seconds for e in scored if e.seconds is not None]
    days: Dict[str, int] = defaultdict(int)
    for e in answers:
        days[as_utc(e.created_at).date().isoformat()] += 1
    crashes = Counter((e.detail or "Unknown", e.outcome) for e in events if e.kind == "browser_error")
    people = db.query(PilotMember).filter(PilotMember.revoked_at.is_(None)).all()
    runs = dict(
        db.query(TrainingRun.status, func.count(TrainingRun.id))
        .filter(TrainingRun.created_at >= since).group_by(TrainingRun.status).all()
    )
    ratings = [r for (r,) in db.query(PilotFeedback.rating).filter(PilotFeedback.rating.isnot(None)).all()]
    return {
        "days": 7,
        "people": {
            "invited": len(people), "joined": sum(p.joined_at is not None for p in people),
            "active": len({e.user_id for e in answers if e.user_id}), "limit": MAX_MEMBERS,
        },
        "answers": {
            "attempted": len(answers), "scored": len(scored),
            "without_judge": outcomes.get("delivery_only", 0),
            "not_scored": {k: v for k, v in outcomes.most_common() if k not in usage.SCORED},
            "median_seconds": _share(times, 0.5), "slowest_tenth_seconds": _share(times, 0.9),
            "by_day": dict(sorted(days.items())),
        },
        "exercises": {"started": sum(runs.values()), "finished": runs.get("done", 0)},
        "browser_errors": [{"message": m, "page": p, "count": n} for (m, p), n in crashes.most_common(10)],
        "feedback": {"count": db.query(func.count(PilotFeedback.id)).scalar(),
                     "median_rating": median(ratings) if ratings else None, "ratings": len(ratings)},
        "server": {
            "ai": main._llm_state, "queue": "connected" if broker_is_reachable(0.3) else "not used",
            "stored_answers": db.query(func.count(SessionData.id)).scalar(),
        },
    }


@router.get("/feedback")
@limiter.limit("60/minute")
def read_feedback(request: Request, _: AuthenticatedUser = Depends(admin), db: Session = Depends(get_db)) -> List[Dict[str, Any]]:
    rows = db.query(PilotFeedback).order_by(PilotFeedback.created_at.desc()).limit(200).all()
    return [
        {"id": r.id, "kind": r.kind, "message": r.message, "rating": r.rating, "page": r.page,
         "at": as_utc(r.created_at).isoformat()}
        for r in rows
    ]
