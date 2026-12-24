"""Crashes that happened in someone's browser."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

import usage
from rate_limit import limiter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["monitoring"])


class ClientError(BaseModel):
    message: str = Field(max_length=300)
    where: str = Field(default="", max_length=1500)
    page: str = Field(default="", max_length=200)


# Open to signed-out visitors, since the sign-in page can crash too.
@router.post("/client-errors", status_code=204)
@limiter.limit("10/minute")
def report_client_error(request: Request, body: ClientError) -> None:
    # %r keeps line breaks from forging log entries.
    usage.record("browser_error", body.page.split("?")[0] or "unknown", detail=body.message)
    logger.error("Browser crash on %r: %r at %r", body.page, body.message, body.where)
