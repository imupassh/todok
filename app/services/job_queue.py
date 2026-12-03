"""Helpers for durable background jobs; workers are implemented separately."""

from datetime import datetime, timezone

from app.models import JobQueue


def enqueue_job(db, job_type: str, payload: dict, run_at: datetime | None = None) -> JobQueue:
    row = JobQueue(
        job_type=job_type,
        payload=payload,
        status="PENDING",
        attempts=0,
        run_at=run_at or datetime.now(timezone.utc),
    )
    db.add(row)
    db.flush()
    return row


def enqueue_fcm(db, payload: dict) -> JobQueue:
    return enqueue_job(db, "FCM_SEND", payload)


def enqueue_s3_delete(db, audio_key: str) -> JobQueue:
    return enqueue_job(db, "S3_DELETE", {"audio_key": audio_key})
