"""Consent, data export and erasure."""
from __future__ import annotations

import datetime
import json
import logging
import os
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth import AuthenticatedUser, get_current_user, get_signed_in_user
from db import (
    AnswerArena,
    BehaviourSnapshot,
    BenchmarkAssignment,
    BenchmarkRating,
    Claim,
    ClaimLink,
    Cohort,
    CohortMember,
    FeedbackEvent,
    InterviewPlan,
    PilotFeedback,
    PilotMember,
    PushSubscription,
    ReasoningGraph,
    SessionData,
    SessionFeedback,
    SkillMastery,
    TrainingRun,
    UsageEvent,
    UserBaseline,
    UserConsent,
    UserPreference,
    UserStreak,
    as_utc,
    get_db,
    session_scope,
)
from rate_limit import limiter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/account", tags=["account"])

# Bump when the privacy notice changes materially; users are asked again.
CONSENT_VERSION = "2026-12-24.2"
REQUIRE_CONSENT = os.getenv("REQUIRE_CONSENT", "false").lower() == "true"

# Every table holding rows about a person. A new one must be added here, or
# export and deletion silently become incomplete (test_market_features checks).
USER_TABLES = (
    SessionData,
    SessionFeedback,
    UserBaseline,
    UserStreak,
    PushSubscription,
    InterviewPlan,
    CohortMember,
    UserConsent,
    UserPreference,
    ReasoningGraph,
    Claim,
    ClaimLink,
    AnswerArena,
    SkillMastery,
    TrainingRun,
    BehaviourSnapshot,
    FeedbackEvent,
    BenchmarkRating,
    BenchmarkAssignment,
    PilotMember,
    PilotFeedback,
    UsageEvent,
)


class ConsentBody(BaseModel):
    version: str = Field(max_length=32)
    is_adult: bool


def has_consent(user_id: str) -> bool:
    with session_scope() as db:
        row = db.query(UserConsent).filter(UserConsent.user_id == user_id).first()
        return bool(row and row.version == CONSENT_VERSION)


@router.get("/consent")
@limiter.limit("60/minute")
def consent_status(
    request: Request,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    row: Optional[UserConsent] = (
        db.query(UserConsent).filter(UserConsent.user_id == user.uid).first()
    )
    return {
        "current_version": CONSENT_VERSION,
        "accepted": bool(row and row.version == CONSENT_VERSION),
    }


@router.post("/consent", status_code=201)
@limiter.limit("10/minute")
def give_consent(
    request: Request,
    body: ConsentBody,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    if body.version != CONSENT_VERSION:
        raise HTTPException(409, "The privacy notice has changed. Reload and review it.")
    if not body.is_adult:
        # Minors need verifiable parental consent, which does not exist yet.
        raise HTTPException(403, "VerboTech is currently only for people aged 18 or over.")
    db.merge(
        UserConsent(
            user_id=user.uid,
            version=body.version,
            accepted_at=datetime.datetime.now(datetime.timezone.utc),
        )
    )
    db.commit()
    return {"status": "accepted"}


def _row_dict(row: Any) -> Dict[str, Any]:
    out = {}
    for column in row.__table__.columns:
        value = getattr(row, column.name)
        if column.name.endswith("_json") and value:
            value = json.loads(value)
        elif isinstance(value, datetime.datetime):
            value = as_utc(value).isoformat()
        elif isinstance(value, datetime.date):
            value = value.isoformat()
        out[column.name] = value
    # Push keys are credentials for the user's browser, not data about them.
    out.pop("p256dh", None)
    out.pop("auth", None)
    # Somebody else's account id.
    out.pop("invited_by", None)
    return out


# People who were never invited, or no longer are, keep these two rights.
@router.get("/export")
@limiter.limit("5/minute")
def export_data(
    request: Request,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_signed_in_user),
) -> Dict[str, Any]:
    data = {
        model.__tablename__: [
            _row_dict(r) for r in db.query(model).filter(model.user_id == user.uid).all()
        ]
        for model in USER_TABLES
    }
    data["cohorts_owned"] = [
        _row_dict(r) for r in db.query(Cohort).filter(Cohort.owner_id == user.uid).all()
    ]
    return {"exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "data": data}


@router.delete("")
@limiter.limit("3/minute")
def delete_account_data(
    request: Request,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_signed_in_user),
) -> Dict[str, Any]:
    """Erase everything held about the caller, in one transaction.

    The sign-in record itself lives in Firebase and is removed by the client.
    """
    owned = [c.id for c in db.query(Cohort.id).filter(Cohort.owner_id == user.uid).all()]
    if owned:
        db.query(CohortMember).filter(CohortMember.cohort_id.in_(owned)).delete(
            synchronize_session=False
        )
        db.query(Cohort).filter(Cohort.id.in_(owned)).delete(synchronize_session=False)
    counts = {
        model.__tablename__: db.query(model)
        .filter(model.user_id == user.uid)
        .delete(synchronize_session=False)
        for model in USER_TABLES
    }
    db.commit()
    logger.info("Erased account data: %s rows", sum(counts.values()))
    return {"status": "deleted", "rows": counts}
