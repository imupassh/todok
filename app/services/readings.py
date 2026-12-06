"""Reading lifecycle helpers shared by owner and moderation flows."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Reading, Reaction
from app.services.job_queue import enqueue_s3_delete


def archive_previous_published_readings(db: Session, current: Reading) -> int:
    """Soft-delete older public takes for the same owner and passage."""
    previous = db.execute(
        select(Reading).where(
            Reading.user_id == current.user_id,
            Reading.passage_id == current.passage_id,
            Reading.id != current.id,
            Reading.status == "PUBLISHED",
            Reading.deleted_at.is_(None),
        ).with_for_update()
    ).scalars().all()
    now = datetime.now(timezone.utc)
    for old in previous:
        old.status = "WITHDRAWN"
        old.is_hidden = True
        old.deleted_at = now
        db.query(Reaction).filter(
            Reaction.target_type == "READING", Reaction.target_id == old.id
        ).delete(synchronize_session=False)
        enqueue_s3_delete(db, old.audio_key)
    return len(previous)
