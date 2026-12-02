"""Shared RTZR/STT adapter and registration helpers for readings and letters."""

from __future__ import annotations

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import SttJob


class SttProvider(Protocol):
    def transcribe(self, audio_url: str) -> str: ...


class MockSttProvider:
    def transcribe(self, audio_url: str) -> str:
        return ""


def register_stt_job(db: Session, target_type: str, target_id: int) -> SttJob:
    if target_type not in {"READING", "LETTER"}:
        raise ValueError("target_type must be READING or LETTER")
    job = SttJob(target_type=target_type, target_id=target_id, status="PENDING", attempt_count=0)
    db.add(job)
    db.flush()
    return job


def enqueue(db: Session, target_type: str, target_id: int) -> SttJob | None:
    """Develop-compatible alias for the shared job registration interface."""
    if target_type not in {"READING", "LETTER"}:
        raise ValueError("target_type must be READING or LETTER")
    if db.execute(text("SELECT to_regclass('stt_jobs')")).scalar() is None:
        return None
    return register_stt_job(db, target_type, target_id)
