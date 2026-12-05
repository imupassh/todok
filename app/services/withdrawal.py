"""Account erasure service shared by user requests and Kakao unlink callbacks."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models import (
    Consent, JobQueue, Letter, LetterBookmark, LetterRequest, Mailbox, NotificationSettings,
    Notification, PushToken, Reaction, Reading, RefreshToken, Report, ReviewQueue, Sanction, SttJob,
    User, WithdrawnUser,
)
from app.services.job_queue import enqueue_s3_delete


def kakao_hash(kakao_id: int) -> str:
    return hashlib.sha256(str(kakao_id).encode("ascii")).hexdigest()


def enqueue_callback_withdrawal(db: Session, kakao_id: int) -> None:
    from app.services.job_queue import enqueue_job

    user = db.query(User).filter(User.kakao_id == kakao_id).with_for_update().first()
    if user is None:
        return
    if user.deleted_at is None:
        user.deleted_at = datetime.now(timezone.utc)
    # Kakao already unlinked this account, so a queued user initiated unlink is obsolete.
    pending_unlinks = db.query(JobQueue).filter(
        JobQueue.job_type == "KAKAO_UNLINK", JobQueue.status.in_(("PENDING", "RUNNING"))
    ).all()
    for job in pending_unlinks:
        if (job.payload or {}).get("userId") == user.id and job.status == "PENDING":
            job.status = "DONE"
            job.payload = {"completed": True}
    pending_erasure = db.query(JobQueue).filter(
        JobQueue.job_type == "WITHDRAW_RETRY", JobQueue.status.in_(("PENDING", "RUNNING"))
    ).all()
    if not any((job.payload or {}).get("userId") == user.id for job in pending_erasure):
        enqueue_job(db, "WITHDRAW_RETRY", {"userId": user.id, "source": "KAKAO_CALLBACK"})
    db.commit()


def erase_user(db: Session, user_id: int) -> None:
    user = db.query(User).filter(User.id == user_id).with_for_update().first()
    if user is None:
        return
    now = datetime.now(timezone.utc)
    hashed_id = kakao_hash(user.kakao_id)
    days = 365
    try:
        from app.services.settings import get_int
        days = max(1, get_int(db, "sanction_retention_days", 365))
    except Exception:
        pass
    active_block = db.query(Sanction.ends_at).filter(
        Sanction.user_id == user_id,
        Sanction.level == "UPLOAD_BLOCK",
        Sanction.starts_at <= now,
        Sanction.ends_at.is_not(None),
        Sanction.ends_at > now,
    ).order_by(Sanction.ends_at.desc()).first()
    retain_until = max(now + timedelta(days=days), active_block[0] if active_block else now)
    tombstone = db.query(WithdrawnUser).filter(WithdrawnUser.kakao_hash == hashed_id).first()
    if tombstone is None:
        db.add(WithdrawnUser(kakao_hash=hashed_id, withdrawn_at=now, retain_until=retain_until))
    else:
        tombstone.withdrawn_at = now
        tombstone.retain_until = max(tombstone.retain_until or retain_until, retain_until)

    owned_readings = db.query(Reading).filter(Reading.user_id == user_id).all()
    reading_ids = [row.id for row in owned_readings]
    for row in owned_readings:
        enqueue_s3_delete(db, row.audio_key)

    requests = db.query(LetterRequest).filter(LetterRequest.requester_id == user_id).all()
    request_ids = [row.id for row in requests]
    letter_criteria = [Letter.sender_id == user_id]
    if request_ids:
        letter_criteria.append(Letter.request_id.in_(request_ids))
    sent_letters = db.query(Letter).filter(or_(*letter_criteria)).all()
    letter_ids = [row.id for row in sent_letters]
    for row in sent_letters:
        enqueue_s3_delete(db, row.audio_key)

    report_filter = []
    if reading_ids:
        report_filter.append((Report.target_type == "READING") & Report.target_id.in_(reading_ids))
    if letter_ids:
        report_filter.append((Report.target_type == "LETTER") & Report.target_id.in_(letter_ids))
    reports = db.query(Report).filter(or_(Report.reporter_id == user_id, *report_filter)).all()
    report_ids = [row.id for row in reports]
    if report_ids:
        db.query(Sanction).filter(Sanction.report_id.in_(report_ids)).update(
            {Sanction.report_id: None}, synchronize_session=False
        )
        db.query(Report).filter(Report.id.in_(report_ids)).delete(synchronize_session=False)

    if reading_ids:
        db.query(ReviewQueue).filter(ReviewQueue.target_type == "READING", ReviewQueue.target_id.in_(reading_ids)).delete(synchronize_session=False)
        db.query(SttJob).filter(SttJob.target_type == "READING", SttJob.target_id.in_(reading_ids)).delete(synchronize_session=False)
        db.query(Reaction).filter(Reaction.target_type == "READING", Reaction.target_id.in_(reading_ids)).delete(synchronize_session=False)
    if letter_ids:
        db.query(ReviewQueue).filter(ReviewQueue.target_type == "LETTER", ReviewQueue.target_id.in_(letter_ids)).delete(synchronize_session=False)
        db.query(SttJob).filter(SttJob.target_type == "LETTER", SttJob.target_id.in_(letter_ids)).delete(synchronize_session=False)
        db.query(Reaction).filter(Reaction.target_type == "LETTER", Reaction.target_id.in_(letter_ids)).delete(synchronize_session=False)
        db.query(Mailbox).filter(Mailbox.letter_id.in_(letter_ids)).delete(synchronize_session=False)
        db.query(LetterBookmark).filter(LetterBookmark.letter_id.in_(letter_ids)).delete(synchronize_session=False)
    # Received mail from other senders loses only this user's mailbox row; the sender's copy remains.
    db.query(Mailbox).filter(Mailbox.recipient_id == user_id).delete(synchronize_session=False)
    db.query(LetterBookmark).filter(LetterBookmark.user_id == user_id).delete(synchronize_session=False)
    db.query(ReviewQueue).filter(ReviewQueue.target_type == "REQUEST", ReviewQueue.target_id.in_(request_ids)).delete(synchronize_session=False) if request_ids else None
    db.query(Reading).filter(Reading.id.in_(reading_ids)).delete(synchronize_session=False) if reading_ids else None
    db.query(Letter).filter(Letter.id.in_(letter_ids)).delete(synchronize_session=False) if letter_ids else None
    db.query(LetterRequest).filter(LetterRequest.id.in_(request_ids)).delete(synchronize_session=False) if request_ids else None
    db.query(Reaction).filter(Reaction.user_id == user_id).delete(synchronize_session=False)
    db.query(RefreshToken).filter(RefreshToken.user_id == user_id).delete(synchronize_session=False)
    db.query(Consent).filter(Consent.user_id == user_id).delete(synchronize_session=False)
    db.query(Notification).filter(Notification.user_id == user_id).delete(synchronize_session=False)
    db.query(PushToken).filter(PushToken.user_id == user_id).delete(synchronize_session=False)
    db.query(NotificationSettings).filter(NotificationSettings.user_id == user_id).delete(synchronize_session=False)
    pending_pushes = db.query(JobQueue).filter(
        JobQueue.job_type == "FCM_SEND", JobQueue.status == "PENDING"
    ).all()
    for job in pending_pushes:
        if str((job.payload or {}).get("userId", "")) == str(user_id):
            job.status = "DONE"
            job.payload = {"cancelled": "USER_WITHDRAWN"}
    # Sanctions are intentionally retained without a users FK (ERD D-8).
    db.delete(user)
    db.commit()
