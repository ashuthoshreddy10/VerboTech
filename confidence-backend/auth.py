"""Firebase ID token verification.

Tokens are checked against Google's public certificates for the Firebase
Secure Token service - the same mechanism the Admin SDK uses internally - so
no service-account key file needs to exist on this server. The only secret
this depends on is nothing: ``FIREBASE_PROJECT_ID`` is public information
already shipped in the frontend bundle (it appears in every Firebase ID
token's `aud` claim by design).

A request is trusted only after this module has verified the token's
signature, issuer, audience and expiry against Google's servers. Nothing
about a request - a `user_id` field in a POST body, a URL path segment, a
WebSocket message - is ever trusted without that check.
"""
from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass
from typing import Optional

from fastapi import Depends, Header, HTTPException, Request, status
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token as google_id_token

logger = logging.getLogger(__name__)

FIREBASE_PROJECT_ID = os.getenv("FIREBASE_PROJECT_ID", "").strip()

# google-auth defaults to zero clock-skew tolerance, which rejects a perfectly
# valid token whenever this server's clock trails Google's by even a second
# ("Token used too early"). Real machines drift, and they drift further over
# time - the box this was developed on went from 28 to 64 seconds slow inside
# an hour, silently 401-ing every request in between.
#
# 300s matches the Firebase Admin SDK's own tolerance and the common default
# across OIDC libraries. Against a 60-minute token lifetime it extends the
# window in which an already-expired token is still accepted by ~8%, which is
# the accepted trade for not rejecting valid users on an imperfectly synced
# clock. Tighten it with AUTH_CLOCK_SKEW_SEC where NTP is guaranteed.
AUTH_CLOCK_SKEW_SEC = int(os.getenv("AUTH_CLOCK_SKEW_SEC", "300"))

# A single Request object is reused across verifications so Google's public
# certs are cached in-process (per their Cache-Control headers, ~1 day)
# instead of being re-fetched on every login.
_google_request = GoogleAuthRequest()

# Development-only escape hatch for automated tests that cannot reasonably
# create real Firebase accounts on every run. It does nothing unless an
# operator explicitly sets AUTH_DEV_BYPASS_TOKEN - which must never be set in
# a production environment. Deliberately absent from .env.example so it can
# never be copied into a real deployment by accident.
_DEV_BYPASS_TOKEN = os.getenv("AUTH_DEV_BYPASS_TOKEN", "").strip()
_DEV_BYPASS_UID = "dev-bypass-user"


def check_bypass(token: str, environment: str) -> None:
    """Refuse to start with a sign-in bypass anywhere but a named test environment.

    ENVIRONMENT counts as production when unset, so a copied or leftover
    variable stops the server instead of quietly opening it.
    """
    if token and environment.strip().lower() not in {"test", "development"}:
        raise RuntimeError(
            "AUTH_DEV_BYPASS_TOKEN is set but ENVIRONMENT is not 'test' or 'development'. "
            "Remove AUTH_DEV_BYPASS_TOKEN."
        )


check_bypass(_DEV_BYPASS_TOKEN, os.getenv("ENVIRONMENT", "production"))

if _DEV_BYPASS_TOKEN:
    logger.warning(
        "AUTH_DEV_BYPASS_TOKEN is set - authentication is bypassed for one "
        "fixed token value. This must NEVER be set outside of a test "
        "environment."
    )


@dataclass(frozen=True)
class AuthenticatedUser:
    """The identity carried by a verified Firebase ID token."""

    uid: str
    email: Optional[str] = None
    email_verified: bool = False


class AuthError(Exception):
    """A token was missing, malformed, expired, or failed verification."""


def verify_id_token(token: str) -> AuthenticatedUser:
    """Verify a Firebase ID token and return the identity it carries.

    Raises ``AuthError`` for anything that is not a currently-valid token for
    this project - never returns a partial or best-guess identity.
    """
    if not token:
        raise AuthError("Missing token")

    if _DEV_BYPASS_TOKEN and token == _DEV_BYPASS_TOKEN:
        return AuthenticatedUser(uid=_DEV_BYPASS_UID, email=None, email_verified=True)

    if not FIREBASE_PROJECT_ID:
        # Fail closed: a deployment that forgot to set the project id must not
        # silently accept tokens it never actually checked the audience of.
        raise AuthError("Server is missing FIREBASE_PROJECT_ID configuration")

    try:
        claims = google_id_token.verify_firebase_token(
            token,
            _google_request,
            audience=FIREBASE_PROJECT_ID,
            clock_skew_in_seconds=AUTH_CLOCK_SKEW_SEC,
        )
    except ValueError as err:
        raise AuthError(f"Token verification failed: {err}") from err

    if claims is None:
        raise AuthError("Token verification returned no claims")

    uid = claims.get("uid") or claims.get("sub") or claims.get("user_id")
    if not uid:
        raise AuthError("Token has no subject/uid claim")

    return AuthenticatedUser(
        uid=str(uid),
        email=claims.get("email"),
        email_verified=bool(claims.get("email_verified", False)),
    )


def _extract_bearer(header_value: Optional[str]) -> str:
    if not header_value or not header_value.lower().startswith("bearer "):
        raise AuthError("Missing or malformed Authorization header")
    token = header_value[7:].strip()
    if not token:
        raise AuthError("Empty bearer token")
    return token


async def get_signed_in_user(
    request: Request, authorization: Optional[str] = Header(default=None)
) -> AuthenticatedUser:
    """FastAPI dependency: verifies the bearer token or raises 401.

    Says who someone is, not whether they were invited. Only for the few routes
    that must work for people without access: asking about access itself, and
    taking one's own data out.

    Also stores the identity on ``request.state.user`` so the rate limiter's
    key function can key limits by user instead of by IP for authenticated
    routes.
    """
    try:
        token = _extract_bearer(authorization)
        user = verify_id_token(token)
    except AuthError as err:
        logger.info("Rejected unauthenticated request to %s: %s", request.url.path, err)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from err

    request.state.user = user
    return user


async def get_current_user(user: AuthenticatedUser = Depends(get_signed_in_user)) -> AuthenticatedUser:
    """Signed in, and allowed to use the app. Every ordinary route uses this."""
    import access

    if access.invite_only():
        got = await asyncio.to_thread(access.access_for, user)
        if not got.allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, access.MESSAGES[got.reason or "not_invited"])
    return user
