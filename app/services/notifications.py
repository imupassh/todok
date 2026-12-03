"""Queue FCM notices for the background worker."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.services.job_queue import enqueue_fcm


def enqueue_push(
    db: Session,
    user_id: int,
    push_type: str,       # LETTER_ARRIVED / REVIEW_APPROVED / REVIEW_REJECTED / BURN_WARNING ...
    payload: Optional[dict] = None,
) -> None:
    job_payload = {"userId": user_id, "type": push_type}
    if payload:
        job_payload.update(payload)
    enqueue_fcm(db, job_payload)
