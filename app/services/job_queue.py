"""Helpers for durable background jobs; workers are implemented separately."""

from app.models import JobQueue


def enqueue_fcm(db, payload: dict) -> JobQueue:
    row = JobQueue(job_type="FCM_SEND", payload=payload, status="PENDING", attempts=0)
    db.add(row)
    db.flush()
    return row
