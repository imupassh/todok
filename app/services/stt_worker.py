"""Idempotent, database-backed RTZR queue consumer."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Letter, Reading, SttJob
from app.services import review_queue, storage
from app.services.moderation import scan_text
from app.services.stt import MockSttProvider, PermanentSttError, get_provider

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
LOCK_TIMEOUT = timedelta(minutes=10)


def _complete(db: Session, job: SttJob, transcript: str | None, mock: bool = False) -> None:
    model = Reading if job.target_type == "READING" else Letter
    target = db.get(model, job.target_id)
    if target is not None:
        target.stt_text = transcript
        result = {"sttStatus": "MOCK" if mock else "DONE"}
        if transcript:
            result["textFilter"] = scan_text(db, transcript) or "CLEAR"
        review_queue.enqueue(db, job.target_type, job.target_id, "VOICE", result)
    job.status = "DONE"
    job.error_code = None
    job.finished_at = datetime.now(timezone.utc)
    job.locked_at = None
    job.next_run_at = None
    db.commit()


def run_stt_once(db: Session) -> bool:
    now = datetime.now(timezone.utc)
    stale = now - LOCK_TIMEOUT
    eligible = or_(
        (SttJob.status == "PENDING") & or_(SttJob.next_run_at.is_(None), SttJob.next_run_at <= now),
        (SttJob.status == "RUNNING") & (
            (SttJob.next_run_at <= now)
            | (SttJob.next_run_at.is_(None) & SttJob.locked_at.is_not(None) & (SttJob.locked_at <= stale))
        ),
    )
    job = db.execute(
        select(SttJob).where(eligible).order_by(SttJob.id).with_for_update(skip_locked=True).limit(1)
    ).scalar_one_or_none()
    if job is None:
        return False

    job.status = "RUNNING"
    job.locked_at = now
    job.next_run_at = now + timedelta(seconds=10)
    db.commit()

    try:
        provider = get_provider()
        if isinstance(provider, MockSttProvider):
            _complete(db, job, None, mock=True)
            return True
        if job.rtzr_job_id:
            result = provider.result(job.rtzr_job_id)
            status = result.get("status")
            if status == "transcribing":
                job.next_run_at = now + timedelta(seconds=5)
                job.locked_at = None
                db.commit()
                return True
            if status == "failed":
                error_code = str(result.get("error", {}).get("code", "RTZR_FAILED"))
                if error_code in {"H0001", "AUDIO_EMPTY", "UNSUPPORTED_FORMAT"}:
                    raise PermanentSttError(error_code)
                job.rtzr_job_id = None
                raise RuntimeError(error_code)
            if status != "completed":
                raise RuntimeError("unexpected RTZR job status")
            utterances = result.get("results", {}).get("utterances", [])
            transcript = " ".join(str(item.get("msg", "")).strip() for item in utterances if item.get("msg"))
            _complete(db, job, transcript)
            return True

        content_key = None
        if job.target_type == "READING":
            target = db.get(Reading, job.target_id)
            content_key = target.audio_key if target else None
        else:
            target = db.get(Letter, job.target_id)
            content_key = target.audio_key if target else None
        if not content_key:
            raise PermanentSttError("TARGET_OR_AUDIO_NOT_FOUND")
        audio = storage.read_audio(content_key)
        if not audio:
            raise PermanentSttError("AUDIO_EMPTY")
        job.rtzr_job_id = provider.submit(audio)
        job.attempt_count += 1
        job.next_run_at = datetime.now(timezone.utc) + timedelta(seconds=5)
        job.locked_at = None
        db.commit()
        return True
    except PermanentSttError as exc:
        job.status = "FAILED"
        job.error_code = str(exc)[:32]
        job.finished_at = datetime.now(timezone.utc)
        job.locked_at = None
        db.commit()
        return True
    except Exception as exc:
        logger.warning("STT job %s failed: %s", job.id, type(exc).__name__)
        job.attempt_count += 1
        job.error_code = type(exc).__name__[:32]
        job.locked_at = None
        if job.attempt_count >= MAX_ATTEMPTS:
            job.status = "FAILED"
            job.finished_at = datetime.now(timezone.utc)
            # Failed transcription still goes to manual voice review with NULL stt_text.
            if db.get(Reading if job.target_type == "READING" else Letter, job.target_id):
                review_queue.enqueue(db, job.target_type, job.target_id, "VOICE", {"sttStatus": "FAILED"})
        else:
            job.status = "PENDING"
            job.next_run_at = datetime.now(timezone.utc) + timedelta(seconds=2 ** job.attempt_count)
        db.commit()
        return True
