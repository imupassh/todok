"""Idempotent, database-backed RTZR queue consumer."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Letter, LetterRequest, Reading, SttJob
from app.services import review_queue, settings as settings_svc, storage
from app.services.moderation import scan_text
from app.services.stt import MockSttProvider, PermanentSttError, get_provider

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
LOCK_TIMEOUT = timedelta(minutes=10)

_NORMALIZE_RE = re.compile(r"[^0-9a-z가-힣]+")


def _normalize_script(text: str) -> str:
    """공백·문장부호·대소문자 차이를 무시하고 글자만 남긴다."""
    return _NORMALIZE_RE.sub("", (text or "").lower())


def _script_similarity(transcript: str, request_text: str) -> float:
    a, b = _normalize_script(transcript), _normalize_script(request_text)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _annotate_letter_script_match(db: Session, letter: Letter, transcript: str, result: dict) -> None:
    """답장 STT 결과를 연결된 요청글과 비교해 검수 항목에 일치 여부를 표시한다.

    답장은 요청글을 그대로 읽는 방식이므로, 녹음 내용이 요청글과 다르면
    운영자가 바로 알아볼 수 있게 scriptMatch/scriptMatchRatio를 남긴다.
    letter_script_match_enforce=true면 임계값 미만일 때 자동 반려한다.
    """
    req = db.get(LetterRequest, letter.request_id) if letter.request_id else None
    if req is None or not req.content:
        return
    ratio = _script_similarity(transcript, req.content)
    threshold = settings_svc.get_float(db, "letter_script_match_min", 0.6)
    matched = ratio >= threshold
    result["scriptMatch"] = "MATCH" if matched else "MISMATCH"
    result["scriptMatchRatio"] = round(ratio, 2)
    if matched:
        return
    enforce = (settings_svc.get_value(db, "letter_script_match_enforce") or "false").lower() == "true"
    if enforce:
        letter.status = "REJECTED"
        letter.reject_reason_code = "SCRIPT_MISMATCH"
        result["autoRejected"] = True


def _complete(db: Session, job: SttJob, transcript: str | None, mock: bool = False) -> None:
    model = Reading if job.target_type == "READING" else Letter
    target = db.get(model, job.target_id)
    if target is not None:
        target.stt_text = transcript
        result = {"sttStatus": "MOCK" if mock else "DONE"}
        if transcript:
            result["textFilter"] = scan_text(db, transcript) or "CLEAR"
            if job.target_type == "LETTER":
                _annotate_letter_script_match(db, target, transcript, result)
        if not (job.target_type == "LETTER" and result.get("autoRejected")):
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
