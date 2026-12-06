# 검수 승인/반려 처리 (운영자 A-01·A-02)
#
# review_queue 한 건을 APPROVED/REJECTED로 확정하고, 대상 콘텐츠 상태를 전이한다.
#  - REQUEST → letter_requests (PUBLISHED: 승인 시각부터 게시 TTL 시작)
#  - LETTER  → letters        (PUBLISHED: 우체통 도착은 작업 ④ Day3에서 처리)
#  - READING → readings        (개발자 1 테이블: 모델 미존재라 raw SQL로 상태만 전이)
# 푸시는 notifications.enqueue_push 인터페이스로 위임(개발자 1 FCM 큐).

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Letter, LetterBookmark, LetterRequest, Reading, ReviewQueue
from app.services import delivery, notifications, settings as settings_svc
from app.services.readings import archive_previous_published_readings

READING_REJECTION_CODES = {"NOISE", "INAUDIBLE", "NOT_MATCHING", "OFFENSIVE", "PERSONAL_INFO", "ETC"}


def _load_pending(db: Session, review_id: int) -> ReviewQueue:
    item = db.get(ReviewQueue, review_id)
    if item is None:
        raise AppError("CONTENT_UNAVAILABLE", "검수 대상을 찾을 수 없어요")
    if item.status != "PENDING":
        raise AppError("ALREADY_DECIDED")
    return item


def _target_owner_reading(db: Session, reading_internal_id: int) -> Optional[int]:
    row = db.execute(
        text("SELECT user_id FROM readings WHERE id = :id"), {"id": reading_internal_id}
    ).first()
    return row[0] if row else None


def approve(db: Session, review_id: int, admin_id: int) -> ReviewQueue:
    item = _load_pending(db, review_id)
    now = datetime.now(timezone.utc)

    if item.target_type == "REQUEST":
        lr = db.get(LetterRequest, item.target_id)
        if lr is not None:
            ttl_h = settings_svc.get_int(db, "request_publish_ttl_hours", 24)
            lr.status = "PUBLISHED"
            lr.published_at = now
            lr.expires_at = now + timedelta(hours=ttl_h)
            notifications.enqueue_push(db, lr.requester_id, "REQUEST_PUBLISHED",
                                       {"requestId": str(lr.public_id)})
    elif item.target_type == "LETTER":
        letter = db.get(Letter, item.target_id)
        if letter is not None:
            letter.status = "PUBLISHED"
            # 작업 ④ 편지 도착 처리: 우체통 insert·5개 유지·소각 경고·도착 푸시
            delivery.deliver_letter(db, letter)
            # 보낸 사람에게 전달 완료 안내(읽음 정보는 주지 않음)
            notifications.enqueue_push(db, letter.sender_id, "LETTER_DELIVERED",
                                       {"letterId": str(letter.public_id)})
    elif item.target_type == "READING":
        reading = db.get(Reading, item.target_id)
        if reading is None:
            raise AppError("CONTENT_UNAVAILABLE", "검수할 낭독을 찾을 수 없어요")
        if reading.deleted_at is not None:
            raise AppError("CONTENT_UNAVAILABLE", "삭제된 낭독은 공개할 수 없어요")
        archive_previous_published_readings(db, reading)
        if reading is not None:
            reading.status = "PUBLISHED"
            reading.is_hidden = False
            reading.published_at = now
            notifications.enqueue_push(
                db, reading.user_id, "READING_PUBLISHED", {"readingId": str(reading.public_id)}
            )

    item.status = "APPROVED"
    item.decided_by = admin_id
    item.decided_at = now
    db.commit()
    db.refresh(item)
    return item


def reject(db: Session, review_id: int, admin_id: int, reason_code: str,
           memo: Optional[str] = None) -> ReviewQueue:
    item = _load_pending(db, review_id)
    if item.target_type == "READING" and reason_code not in READING_REJECTION_CODES:
        raise AppError("INVALID_FORMAT", "낭독 반려 사유 코드가 올바르지 않아요", status=400)
    now = datetime.now(timezone.utc)

    if item.target_type == "REQUEST":
        lr = db.get(LetterRequest, item.target_id)
        if lr is not None:
            lr.status = "REJECTED"
            lr.reject_reason = reason_code
            notifications.enqueue_push(db, lr.requester_id, "REQUEST_REJECTED",
                                       {"requestId": str(lr.public_id), "reasonCode": reason_code})
    elif item.target_type == "LETTER":
        letter = db.get(Letter, item.target_id)
        if letter is not None:
            letter.status = "REJECTED"
            letter.reject_reason_code = reason_code  # B-9 발신자 노출용
            bookmarked = db.query(LetterBookmark.id).filter(LetterBookmark.letter_id == letter.id).first()
            if bookmarked is None:
                from app.services.job_queue import enqueue_s3_delete
                enqueue_s3_delete(db, letter.audio_key)
            notifications.enqueue_push(db, letter.sender_id, "LETTER_REJECTED",
                                       {"letterId": str(letter.public_id), "reasonCode": reason_code})
    elif item.target_type == "READING":
        db.execute(
            text("UPDATE readings SET status='REJECTED', reject_reason_code=:rc WHERE id=:id"),
            {"rc": reason_code, "id": item.target_id},
        )
        owner = _target_owner_reading(db, item.target_id)
        if owner is not None:
            notifications.enqueue_push(db, owner, "READING_REJECTED", {"reasonCode": reason_code})

    item.status = "REJECTED"
    item.decided_by = admin_id
    item.reject_reason = reason_code
    item.decided_at = now
    db.commit()
    db.refresh(item)
    return item
