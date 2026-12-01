"""Shared STT adapter and transactional job registration."""

from typing import Protocol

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
