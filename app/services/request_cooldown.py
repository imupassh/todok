"""Shared request-creation cooldown rules for the app API."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LetterRequest
from app.services import settings as settings_svc


def request_cooldown_state(
    db: Session,
    requester_id: int,
    now: datetime | None = None,
) -> tuple[bool, datetime | None]:
    """Return whether creation is blocked and the next known available time.

    A request under review blocks another request until moderation finishes.
    Rejected requests allow an immediate retry. Published requests start the
    configured cooldown at published_at, not at their submission time.
    """
    now = now or datetime.now(timezone.utc)
    last = db.execute(
        select(LetterRequest)
        .where(LetterRequest.requester_id == requester_id)
        .order_by(LetterRequest.id.desc())
        .limit(1)
    ).scalar_one_or_none()

    if last is None or last.status == "REJECTED":
        return False, None
    if last.status == "REVIEWING" or last.published_at is None:
        return True, None

    cooldown_h = settings_svc.get_int(db, "request_cooldown_hours", 24)
    available_at = last.published_at + timedelta(hours=cooldown_h)
    if available_at.tzinfo is None and now.tzinfo is not None:
        available_at = available_at.replace(tzinfo=timezone.utc)
    return (now < available_at, available_at if now < available_at else None)
