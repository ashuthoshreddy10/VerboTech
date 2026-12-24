"""Cohorts: a placement cell, class or team following practice progress.

What a coordinator sees is deliberately narrow: activity, scores and skill
averages since the member joined. Never a transcript, a recording or a question's answer - people
do not practise honestly in front of an audience. Joining is the member's own
action, and leaving removes them from the dashboard at once.
"""
from __future__ import annotations

import datetime
import secrets
import uuid
from collections import defaultdict
from statistics import mean
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth import AuthenticatedUser, get_current_user
from db import Cohort, CohortMember, SessionData, as_utc, get_db
from insights import progress, skill_summary
from rate_limit import limiter
from reports import loads

router = APIRouter(prefix="/api/cohorts", tags=["cohorts"])

# No 0/O or 1/I/L: codes get read off a projector.
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
MAX_COHORTS_PER_OWNER = 25
MAX_MEMBERS = 1000
INACTIVE_AFTER_DAYS = 14


class CohortCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)


class CohortJoin(BaseModel):
    code: str = Field(min_length=4, max_length=20)
    display_name: str = Field(min_length=2, max_length=80)


def _owned(db: Session, cohort_id: str, uid: str) -> Cohort:
    cohort = (
        db.query(Cohort).filter(Cohort.id == cohort_id, Cohort.owner_id == uid).first()
    )
    if cohort is None:
        raise HTTPException(404, "Group not found.")
    return cohort


@router.post("", status_code=201)
@limiter.limit("10/minute")
def create_cohort(
    request: Request,
    body: CohortCreate,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    if db.query(Cohort).filter(Cohort.owner_id == user.uid).count() >= MAX_COHORTS_PER_OWNER:
        raise HTTPException(409, "You have reached the limit of groups.")
    cohort = Cohort(
        id=uuid.uuid4().hex,
        name=body.name.strip(),
        owner_id=user.uid,
        join_code="".join(secrets.choice(_ALPHABET) for _ in range(8)),
    )
    db.add(cohort)
    db.commit()
    return {"id": cohort.id, "name": cohort.name, "join_code": cohort.join_code, "members": 0}


@router.get("")
@limiter.limit("60/minute")
def list_cohorts(
    request: Request,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, List[Dict[str, Any]]]:
    owned = db.query(Cohort).filter(Cohort.owner_id == user.uid).order_by(Cohort.created_at).all()
    joined = (
        db.query(Cohort, CohortMember.display_name)
        .join(CohortMember, CohortMember.cohort_id == Cohort.id)
        .filter(CohortMember.user_id == user.uid)
        .all()
    )
    return {
        "owned": [
            {
                "id": c.id,
                "name": c.name,
                "join_code": c.join_code,
                "members": db.query(CohortMember).filter(CohortMember.cohort_id == c.id).count(),
            }
            for c in owned
        ],
        "joined": [{"id": c.id, "name": c.name, "display_name": n} for c, n in joined],
    }


@router.post("/join", status_code=201)
@limiter.limit("5/minute")
def join_cohort(
    request: Request,
    body: CohortJoin,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    cohort = (
        db.query(Cohort).filter(Cohort.join_code == body.code.strip().upper()).first()
    )
    if cohort is None:
        raise HTTPException(404, "That code does not match a group.")
    member = (
        db.query(CohortMember)
        .filter(CohortMember.cohort_id == cohort.id, CohortMember.user_id == user.uid)
        .first()
    )
    if member is None:
        if db.query(CohortMember).filter(CohortMember.cohort_id == cohort.id).count() >= MAX_MEMBERS:
            raise HTTPException(409, "This group is full.")
        member = CohortMember(cohort_id=cohort.id, user_id=user.uid)
        db.add(member)
    member.display_name = body.display_name.strip()
    db.commit()
    return {"id": cohort.id, "name": cohort.name}


@router.delete("/{cohort_id}/membership")
@limiter.limit("10/minute")
def leave_cohort(
    request: Request,
    cohort_id: str,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    db.query(CohortMember).filter(
        CohortMember.cohort_id == cohort_id, CohortMember.user_id == user.uid
    ).delete(synchronize_session=False)
    db.commit()
    return {"status": "left"}


@router.delete("/{cohort_id}")
@limiter.limit("10/minute")
def delete_cohort(
    request: Request,
    cohort_id: str,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    cohort = _owned(db, cohort_id, user.uid)
    db.query(CohortMember).filter(CohortMember.cohort_id == cohort.id).delete(
        synchronize_session=False
    )
    db.delete(cohort)
    db.commit()
    return {"status": "deleted"}


@router.get("/{cohort_id}/dashboard")
@limiter.limit("30/minute")
def dashboard(
    request: Request,
    cohort_id: str,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    cohort = _owned(db, cohort_id, user.uid)
    members = db.query(CohortMember).filter(CohortMember.cohort_id == cohort.id).all()

    # Only sessions the server scored: the legacy endpoint stores whatever
    # number the browser sends, which a student could simply make up.
    # And only since they joined: practice from before was not done in view of
    # a coordinator, so joining must not reveal it.
    sessions = defaultdict(list)
    joined = {m.user_id: as_utc(m.joined_at) for m in members}
    if members:
        for row in (
            db.query(
                SessionData.user_id,
                SessionData.timestamp,
                SessionData.confidence_score,
                SessionData.score_version,
                SessionData.skills_json,
            )
            .filter(
                SessionData.user_id.in_([m.user_id for m in members]),
                SessionData.source == "server",
            )
            .order_by(SessionData.timestamp)
            .all()
        ):
            if as_utc(row.timestamp) >= joined[row.user_id]:
                sessions[row.user_id].append(row)

    now = datetime.datetime.now(datetime.timezone.utc)
    rows, latest_scores, all_skills = [], [], defaultdict(list)
    active = 0
    for m in members:
        own = sessions[m.user_id]
        # Only the newest scoring version: an average across two scales, or a
        # change between them, would say nothing about the student.
        newest = max((s.score_version or 1 for s in own), default=1)
        scores = [
            s.confidence_score for s in own
            if s.confidence_score is not None and (s.score_version or 1) == newest
        ]
        summary = skill_summary([loads(s.skills_json) for s in own])
        for item in summary:
            all_skills[(item["skill"], item["label"])].append(item["score"])
        last = as_utc(own[-1].timestamp) if own else None
        days = (now - last).days if last else None
        status = "not_started" if last is None else ("inactive" if days >= INACTIVE_AFTER_DAYS else "active")
        active += status == "active"
        state = progress(scores)
        if state["latest"] is not None:
            latest_scores.append(state["latest"])
        rows.append(
            {
                "name": m.display_name,
                "sessions": len(own),
                "last_active": last.isoformat() if last else None,
                "status": status,
                "score": state["latest"],
                "change": state["change"],
                "focus": summary[0]["label"] if summary else None,
            }
        )

    # Those who need help first: not started, then lowest score.
    rows.sort(key=lambda r: (r["score"] is not None, r["score"] or 0, r["name"].lower()))
    return {
        "id": cohort.id,
        "name": cohort.name,
        "join_code": cohort.join_code,
        "members": rows,
        "summary": {
            "members": len(rows),
            "active": active,
            "not_started": sum(r["status"] == "not_started" for r in rows),
            "average_score": round(mean(latest_scores), 1) if latest_scores else None,
        },
        "skills": sorted(
            (
                {"skill": k, "label": label, "score": round(mean(v), 1), "members": len(v)}
                for (k, label), v in all_skills.items()
            ),
            key=lambda i: i["score"],
        ),
    }
