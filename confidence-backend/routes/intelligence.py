"""Reasoning graphs, claim memory, the answer arena, the twin and readiness."""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth import AuthenticatedUser, get_current_user
from db import (
    AnswerArena, BehaviourSnapshot, Claim, ClaimLink, SessionData, UserPreference, get_db, session_scope,
)
from intelligence import mastery, service, twin
from intelligence.arena import run_arena
from intelligence.claims import claim_dict, links_for
from rate_limit import limiter
from reports import loads

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["intelligence"])


@router.post("/sessions/{session_id}/analysis")
@limiter.limit("20/minute")
async def analyse_session(
    request: Request, session_id: int, user: AuthenticatedUser = Depends(get_current_user)
) -> Dict[str, Any]:
    """The reasoning graph and any open question about earlier claims.

    Works from the transcript we stored, never from text the browser sends.
    Costs up to three model calls the first time, and none after that.
    """
    result = await service.analyse(user.uid, session_id)
    if result is None:
        raise HTTPException(404, "Report not found.")
    return result


@router.post("/sessions/{session_id}/arena")
@limiter.limit("6/minute")
async def answer_arena(
    request: Request, session_id: int, user: AuthenticatedUser = Depends(get_current_user)
) -> Dict[str, Any]:
    def stored() -> Optional[Dict[str, Any]]:
        with session_scope() as db:
            row = db.query(AnswerArena).filter(
                AnswerArena.session_id == session_id, AnswerArena.user_id == user.uid
            ).first()
            return json.loads(row.result_json) if row else None

    answer = await asyncio.to_thread(service.load_answer, user.uid, session_id)
    if answer is None:
        raise HTTPException(404, "Report not found.")
    if len(answer["transcript"].split()) < 15:
        raise HTTPException(422, "This answer is too short to rewrite in different ways.")
    async with service.session_lock(session_id, "arena"):
        result = await asyncio.to_thread(stored)
        if result:
            return result
        result = await run_arena(answer["question"], answer["transcript"])
        if result is None:
            raise HTTPException(503, "Other versions could not be written right now. Please try again.")
        # A result without scores is shown but not kept, so asking again can
        # still complete it.
        if result["judged"]:
            def save() -> None:
                with session_scope() as db:
                    if db.query(SessionData.id).filter(SessionData.id == session_id).first():
                        db.merge(AnswerArena(
                            session_id=session_id, user_id=user.uid, result_json=json.dumps(result)
                        ))

            await asyncio.to_thread(save)
    return result


# --------------------------------------------------------------- claim memory


@router.get("/claims")
@limiter.limit("60/minute")
def list_claims(
    request: Request, db: Session = Depends(get_db), user: AuthenticatedUser = Depends(get_current_user)
) -> Dict[str, Any]:
    rows = (
        db.query(Claim).filter(Claim.user_id == user.uid).order_by(Claim.created_at.desc()).limit(300).all()
    )
    return {
        "remembering": service.preferences(user.uid)["remember_claims"],
        "claims": [claim_dict(c) for c in rows],
        "links": links_for(db, user.uid),
    }


class Resolution(BaseModel):
    # compatible: both are true. current: only the later one is right.
    # earlier: only the earlier one is right. dismiss: not worth explaining.
    outcome: Literal["compatible", "current", "earlier", "dismiss"]
    clarification: str = Field(default="", max_length=1000)


@router.post("/claims/links/{link_id}")
@limiter.limit("30/minute")
def resolve_link(
    request: Request, link_id: int, body: Resolution,
    db: Session = Depends(get_db), user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    link = db.query(ClaimLink).filter(ClaimLink.id == link_id, ClaimLink.user_id == user.uid).first()
    if link is None:
        raise HTTPException(404, "That comparison no longer exists.")
    note = body.clarification.strip()
    if body.outcome == "compatible" and len(note) < 5:
        raise HTTPException(422, "Add a few words on how both can be true.")
    earlier = db.query(Claim).filter(Claim.id == link.earlier_id, Claim.user_id == user.uid).first()
    later = db.query(Claim).filter(Claim.id == link.later_id, Claim.user_id == user.uid).first()
    if earlier is None or later is None:
        raise HTTPException(404, "That comparison no longer exists.")
    if body.outcome == "current":
        earlier.status, later.status = "superseded", "active"
    elif body.outcome == "earlier":
        earlier.status, later.status = "active", "superseded"
    else:
        earlier.status = later.status = "active"
    if note:
        # Kept with the claim, so the next comparison already knows.
        later.clarification = note
        if body.outcome == "compatible":
            earlier.clarification = note
    link.status = "dismissed" if body.outcome == "dismiss" else "clarified"
    link.clarification = note or None
    link.resolved_at = datetime.datetime.now(datetime.timezone.utc)
    db.commit()
    return next(item for item in links_for(db, user.uid) if item["id"] == link_id)


@router.delete("/claims/{claim_id}")
@limiter.limit("60/minute")
def delete_claim(
    request: Request, claim_id: int,
    db: Session = Depends(get_db), user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    if not db.query(Claim).filter(Claim.id == claim_id, Claim.user_id == user.uid).delete():
        raise HTTPException(404, "That is already gone.")
    db.query(ClaimLink).filter(
        ClaimLink.user_id == user.uid, (ClaimLink.earlier_id == claim_id) | (ClaimLink.later_id == claim_id)
    ).delete(synchronize_session=False)
    db.commit()
    return {"status": "deleted"}


# ------------------------------------------------------------ twin, readiness


def _snapshots(db: Session, user_id: str) -> List[Dict[str, Any]]:
    """Habits per answer, oldest first, filling in answers from before 2.0."""
    have = {s.session_id: s for s in db.query(BehaviourSnapshot).filter(BehaviourSnapshot.user_id == user_id).all()}
    rows = (
        db.query(SessionData)
        .filter(SessionData.user_id == user_id, SessionData.source == "server")
        .order_by(SessionData.timestamp.desc())
        .limit(200)
        .all()
    )
    out = []
    for row in reversed(rows):
        if row.id in have:
            found = json.loads(have[row.id].features_json)
        elif row.report_json:
            found = twin.features(loads(row.report_json), row.duration or 0)
        else:
            continue
        out.append({"category": row.category, "features": found})
    return out


@router.get("/twin")
@limiter.limit("30/minute")
def communication_twin(
    request: Request, db: Session = Depends(get_db), user: AuthenticatedUser = Depends(get_current_user)
) -> Dict[str, Any]:
    return twin.build(_snapshots(db, user.uid))


@router.get("/readiness")
@limiter.limit("30/minute")
def readiness(
    request: Request, db: Session = Depends(get_db), user: AuthenticatedUser = Depends(get_current_user)
) -> Dict[str, Any]:
    return {
        **service.readiness_profile(db, user.uid),
        "mastery": mastery.describe(service.beliefs(db, user.uid)),
    }


# ----------------------------------------------------------------- preferences


class Preferences(BaseModel):
    allow_visual: bool
    remember_claims: bool
    retention_days: Optional[int] = Field(default=None, ge=1, le=3650)


@router.get("/preferences")
@limiter.limit("60/minute")
def get_preferences(request: Request, user: AuthenticatedUser = Depends(get_current_user)) -> Dict[str, Any]:
    return service.preferences(user.uid)


@router.post("/preferences")
@limiter.limit("20/minute")
def set_preferences(
    request: Request, body: Preferences,
    db: Session = Depends(get_db), user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    db.merge(UserPreference(user_id=user.uid, **body.model_dump()))
    if not body.remember_claims:
        # Turning memory off empties it. Keeping what was remembered would not
        # be what the switch says.
        for model in (ClaimLink, Claim):
            db.query(model).filter(model.user_id == user.uid).delete(synchronize_session=False)
    db.commit()
    return service.preferences(user.uid)
