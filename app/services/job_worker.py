"""Durable worker for push delivery, Kakao unlink and S3 cleanup jobs."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.config import get_setting, is_development
from app.models import JobQueue, Letter, LetterBookmark, NotificationSettings, PushToken, Reading
from app.services import storage
from app.services.job_queue import enqueue_job
from app.services.withdrawal import erase_user

logger = logging.getLogger(__name__)
LOCK_TIMEOUT = timedelta(minutes=10)
MAX_JOB_ATTEMPTS = 8
_firebase_app = None
_last_sweep_date = None


def _firebase_messaging():
    global _firebase_app
    raw = get_setting("FCM_CREDENTIALS_JSON")
    if not raw:
        if get_setting("FCM_MOCK", "true" if is_development() else "false").lower() == "true":
            return None
        raise RuntimeError("FCM credentials are not configured")
    import firebase_admin
    from firebase_admin import credentials, messaging

    if _firebase_app is None:
        if raw.lstrip().startswith("{"):
            data = json.loads(raw)
            cred = credentials.Certificate(data)
        else:
            cred = credentials.Certificate(str(Path(raw).expanduser()))
        try:
            _firebase_app = firebase_admin.get_app()
        except ValueError:
            _firebase_app = firebase_admin.initialize_app(cred)
    return messaging


def _deliver_push(db: Session, payload: dict) -> None:
    user_id = int(payload.get("userId", 0))
    if user_id <= 0:
        raise ValueError("FCM job has no userId")
    push_type = str(payload.get("type", "NOTICE"))
    letter_events = {
        "REPLY_ARRIVED", "REQUEST_COMPLETED", "REQUEST_PUBLISHED", "REQUEST_REJECTED",
        "REQUEST_EXPIRING", "LETTER_ARRIVED", "LETTER_DELIVERED", "LETTER_REJECTED",
        "BURN_WARNING", "MAILBOX_FULL_WARNING",
    }
    reaction_events = {"READING_PUBLISHED", "READING_REJECTED", "READING_REACTED", "LETTER_REACTED"}
    preference_name = (
        "letter_enabled" if push_type in letter_events
        else "reaction_enabled" if push_type in reaction_events
        else "notice_enabled"
    )
    preferences = db.get(NotificationSettings, user_id)
    if preferences is not None and not getattr(preferences, preference_name):
        return
    tokens = db.query(PushToken).filter(PushToken.user_id == user_id, PushToken.is_active.is_(True)).all()
    if not tokens:
        return
    messaging = _firebase_messaging()
    if messaging is None:
        logger.info("FCM Mock: type=%s user_id=%s tokens=%s", push_type, user_id, len(tokens))
        return
    title, body = {
        "LETTER_ARRIVED": ("새 편지가 도착했어요", "우체통을 확인해 주세요."),
        "BURN_WARNING": ("편지가 곧 사라져요", "읽지 않은 편지를 확인해 주세요."),
        "MAILBOX_FULL_WARNING": ("편지가 곧 사라져요", "읽지 않은 편지를 확인해 주세요."),
        "REPLY_ARRIVED": ("답장이 도착했어요", "내 요청에 음성 편지가 도착했어요."),
        "REQUEST_COMPLETED": ("답장을 모두 받았어요", "요청에 답장 3명이 모두 도착했어요."),
        "REQUEST_PUBLISHED": ("요청이 올라갔어요", "편지 요청이 공개됐어요."),
        "REQUEST_REJECTED": ("요청을 올리지 못했어요", "이 문구는 올릴 수 없어요."),
        "REQUEST_EXPIRING": ("곧 마감돼요", "곧 마감되는 내 요청이 있어요."),
        "LETTER_DELIVERED": ("편지를 전달했어요", "마음이 도착했는지 확인해 보세요."),
        "LETTER_REJECTED": ("편지를 전달하지 못했어요", "보낸 편지를 전달할 수 없어요."),
        "READING_PUBLISHED": ("낭독이 공개됐어요", "내 목소리를 들어보세요."),
        "READING_REJECTED": ("낭독 검수가 완료됐어요", "검수 결과를 확인해 주세요."),
        "READING_REACTED": ("응원이 도착했어요", "누군가 응원을 보냈어요."),
        "LETTER_REACTED": ("응원이 도착했어요", "보낸 편지에 응원이 도착했어요."),
        "SANCTION": ("이용 안내", "올리기가 잠시 제한돼요."),
    }.get(push_type, ("토독 알림", "새로운 소식이 있어요."))
    title = str(payload.get("title") or title)
    body = str(payload.get("message") or body)
    data = {key: str(value) for key, value in payload.items() if value is not None}
    for token in tokens:
        try:
            messaging.send(messaging.Message(
                token=token.token,
                notification=messaging.Notification(title=title, body=body),
                data=data,
            ))
        except Exception as exc:
            message = str(exc).lower()
            if (
                "unregistered" in message
                or "registration-token-not-registered" in message
                or exc.__class__.__name__ == "UnregisteredError"
            ):
                token.is_active = False
                db.commit()
                continue
            raise
    db.flush()


def _unlink_kakao(kakao_id: int) -> None:
    from app.routers.auth import unlink_kakao_account
    unlink_kakao_account(kakao_id)


def _process(db: Session, job: JobQueue) -> None:
    payload = job.payload or {}
    if job.job_type == "FCM_SEND":
        _deliver_push(db, payload)
    elif job.job_type in {"S3_DELETE", "S3_CLEANUP"} and (payload.get("audio_key") or payload.get("key")):
        storage.delete_audio(str(payload.get("audio_key") or payload.get("key")))
    elif job.job_type == "KAKAO_UNLINK":
        _unlink_kakao(int(payload["kakaoId"]))
        enqueue_job(db, "WITHDRAW_RETRY", {"userId": int(payload["userId"]), "source": "USER_REQUEST"})
    elif job.job_type == "WITHDRAW_RETRY":
        erase_user(db, int(payload["userId"]))
    else:
        raise ValueError(f"unknown job type: {job.job_type}")


def run_job_once(db: Session) -> bool:
    now = datetime.now(timezone.utc)
    stale = now - LOCK_TIMEOUT
    eligible = or_(
        (JobQueue.status == "PENDING") & (JobQueue.run_at <= now),
        (JobQueue.status == "RUNNING") & JobQueue.locked_at.is_not(None) & (JobQueue.locked_at <= stale),
    )
    job = db.execute(
        select(JobQueue).where(eligible).order_by(JobQueue.run_at, JobQueue.id)
        .with_for_update(skip_locked=True).limit(1)
    ).scalar_one_or_none()
    if job is None:
        return False
    job.status = "RUNNING"
    job.locked_at = now
    db.commit()
    try:
        _process(db, job)
        job.status = "DONE"
        job.locked_at = None
        job.last_error = None
        if job.job_type in {"KAKAO_UNLINK", "WITHDRAW_RETRY"}:
            job.payload = {"completed": True}
        db.commit()
    except Exception as exc:
        db.rollback()
        job = db.get(JobQueue, job.id)
        if job is None:
            return True
        job.attempts += 1
        job.last_error = type(exc).__name__[:255]
        job.locked_at = None
        if job.attempts >= MAX_JOB_ATTEMPTS:
            job.status = "FAILED"
        else:
            job.status = "PENDING"
            job.run_at = datetime.now(timezone.utc) + timedelta(seconds=min(60 * (2 ** (job.attempts - 1)), 3600))
        logger.warning("Background job %s failed (%s/%s): %s", job.id, job.attempts, job.status, type(exc).__name__)
        db.commit()
    return True


def _completed_deletions(db: Session) -> set[str]:
    values = db.query(JobQueue.payload).filter(
        JobQueue.job_type == "S3_DELETE", JobQueue.status.in_(("PENDING", "RUNNING", "DONE"))
    ).all()
    return {
        item[0].get("audio_key") or item[0].get("key")
        for item in values
        if isinstance(item[0], dict) and (item[0].get("audio_key") or item[0].get("key"))
    }


def run_daily_s3_cleanup(db: Session) -> int:
    """Delete >24h orphan uploads and enqueue content keys released by D-18."""
    global _last_sweep_date
    today = datetime.now(timezone.utc).date()
    if _last_sweep_date == today:
        return 0
    # One daily S3 listing across all API worker processes.
    if not db.execute(text("SELECT pg_try_advisory_lock(1364479819)")).scalar():
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=1)
    done_or_queued = _completed_deletions(db)
    referenced = {key for (key,) in db.query(Reading.audio_key).all() if key}
    released_letters = db.query(Letter).filter(Letter.status.in_(("REJECTED", "WITHDRAWN"))).all()
    for letter in released_letters:
        bookmarked = db.query(LetterBookmark.id).filter(LetterBookmark.letter_id == letter.id).first()
        if not bookmarked:
            if letter.audio_key not in done_or_queued:
                enqueue_job(db, "S3_DELETE", {"audio_key": letter.audio_key})
                done_or_queued.add(letter.audio_key)
        else:
            referenced.add(letter.audio_key)
    referenced.update(
        key for (key,) in db.query(Letter.audio_key).filter(
            ~Letter.status.in_(("REJECTED", "WITHDRAWN"))
        ).all() if key
    )
    db.commit()

    deleted = 0
    for prefix in ("todok/readings/", "todok/letters/"):
        token = None
        while True:
            page = storage.list_audio_objects(prefix, token)
            for obj in page.get("Contents", []):
                key = obj.get("Key")
                modified = obj.get("LastModified")
                if key and modified and modified < cutoff and key not in referenced:
                    try:
                        storage.delete_audio(key)
                        deleted += 1
                    except Exception as exc:
                        if key not in done_or_queued:
                            db.add(JobQueue(job_type="S3_DELETE", payload={"audio_key": key}, status="PENDING"))
                            done_or_queued.add(key)
                        logger.warning("Orphan S3 deletion deferred: %s", type(exc).__name__)
            if not page.get("IsTruncated"):
                break
            token = page.get("NextContinuationToken")
            if not token:
                break
    db.commit()
    _last_sweep_date = today
    db.execute(text("SELECT pg_advisory_unlock(1364479819)"))
    db.commit()
    return deleted
