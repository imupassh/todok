"""Delete in-app notifications older than the agreed 90-day retention window."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, text
from sqlalchemy.orm import Session

from app.models import Notification


def purge_expired_notifications(db: Session) -> int:
    # A transaction-scoped advisory lock keeps multiple API workers from repeating
    # the same maintenance delete at once.
    acquired = db.execute(text("SELECT pg_try_advisory_xact_lock(1364479820)")).scalar_one()
    if not acquired:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=90)
    result = db.execute(delete(Notification).where(Notification.created_at < cutoff))
    deleted = max(0, result.rowcount or 0)
    db.commit()
    return deleted
