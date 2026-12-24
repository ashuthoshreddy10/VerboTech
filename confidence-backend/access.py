"""Who may use the app while it is an invited pilot.

A Firebase sign-in proves who someone is, not that they were invited. With
``INVITE_ONLY`` on, a person also needs an invitation for their email address,
and must have verified that address: otherwise anyone could sign up with an
invited person's email and take their place.

On by default everywhere except a named test or development environment, so a
forgotten setting keeps people out rather than letting them in.
"""
from __future__ import annotations

import datetime
import logging
import os
from dataclasses import dataclass
from typing import Optional, Set

from sqlalchemy.orm import Session

from auth import AuthenticatedUser
from db import PilotMember, session_scope

logger = logging.getLogger(__name__)

# A rater takes part like anyone else and also rates answers. An admin invites
# people and sees whether the pilot is working, never what anybody said.
ROLES = ("participant", "rater", "admin")

MESSAGES = {
    "verify_email": "Verify your email address first, then try again.",
    "not_invited": "VerboTech is in a small invited trial, and this address has not been invited.",
    "revoked": "Your access to the trial has ended. You can still download or delete your data.",
}


def invite_only() -> bool:
    chosen = os.getenv("INVITE_ONLY", "").strip().lower()
    if chosen in {"true", "false"}:
        return chosen == "true"
    return os.getenv("ENVIRONMENT", "production").strip().lower() not in {"test", "development"}


def clean_email(value: Optional[str]) -> str:
    return (value or "").strip().lower()


def admin_emails() -> Set[str]:
    return {clean_email(e) for e in os.getenv("ADMIN_EMAILS", "").split(",") if e.strip()}


@dataclass(frozen=True)
class Access:
    allowed: bool
    role: str = "participant"
    reason: Optional[str] = None


def check(db: Session, user: AuthenticatedUser) -> Access:
    """What this person may do. Records their first arrival."""
    # An unverified address proves nothing, so it never matches anything.
    email = clean_email(user.email) if user.email_verified else ""
    if email and email in admin_emails():
        return Access(True, "admin")
    row = db.query(PilotMember).filter(PilotMember.user_id == user.uid).first()
    if row is None and email:
        row = db.query(PilotMember).filter(PilotMember.email == email).first()
    if row is None:
        if not invite_only():
            return Access(True)
        # Said to every unverified address, invited or not, so that it does not
        # reveal who was invited.
        return Access(False, reason="not_invited" if email or not user.email else "verify_email")
    if row.revoked_at is not None:
        # Taking an invitation back also takes back the role that came with it.
        return Access(False, reason="revoked") if invite_only() else Access(True)
    if row.user_id != user.uid:
        # First sign-in, or a new account on the same verified address.
        row.user_id = user.uid
        row.joined_at = row.joined_at or datetime.datetime.now(datetime.timezone.utc)
        db.commit()
    return Access(True, row.role if row.role in ROLES else "participant")


def access_for(user: AuthenticatedUser) -> Access:
    with session_scope() as db:
        return check(db, user)


def describe() -> str:
    if not invite_only():
        return "open to anyone who can sign in (INVITE_ONLY is off)"
    if admin_emails():
        return f"invited people only, {len(admin_emails())} admin address(es)"
    return "invited people only, and ADMIN_EMAILS is empty, so nobody can invite from the website"
