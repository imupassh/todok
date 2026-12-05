# 작업 ⑥ 편지 요청 마감·0통 삭제 (L-09, D-11·D-12)
#
# close_expired_requests: 게시 만료(expires_at < now) 요청 처리
#   - 0통      → EXPIRED + 소프트 삭제(deleted_at), 푸시 없음(D-12)
#   - 1통 이상 → 검수 중(REVIEWING) 편지가 남아 있으면 CLOSING(보류), 없으면 CLOSED
#   - CLOSING 요청은 검수가 끝나면 CLOSED로 확정(D-11)
# purge_expired_requests: EXPIRED + 보관기간(expired_request_retention_days, 기본 7일) 경과 → 하드 삭제
# 멱등·동시 실행 안전: FOR UPDATE SKIP LOCKED.

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models import Letter, LetterRequest
from app.services import settings as settings_svc


def _has_pending_letters(db: Session, request_id: int) -> bool:
    return db.execute(
        select(func.count(Letter.id)).where(
            Letter.request_id == request_id, Letter.status == "REVIEWING"
        )
    ).scalar_one() > 0


def close_expired_requests(db: Session) -> dict:
    now = datetime.now(timezone.utc)
    result = {"expired": 0, "closing": 0, "closed": 0}

    # 1) 게시 만료된 PUBLISHED 요청
    published = db.execute(
        select(LetterRequest)
        .where(
            LetterRequest.status == "PUBLISHED",
            LetterRequest.expires_at.isnot(None),
            LetterRequest.expires_at < now,
            LetterRequest.deleted_at.is_(None),
        )
        .with_for_update(skip_locked=True)
    ).scalars().all()
    for lr in published:
        if (lr.letter_count or 0) == 0:
            lr.status = "EXPIRED"          # 0통: 푸시 없이 소프트 삭제(D-12)
            lr.deleted_at = now
            result["expired"] += 1
        elif _has_pending_letters(db, lr.id):
            lr.status = "CLOSING"          # 검수 중 편지 보류(D-11)
            result["closing"] += 1
        else:
            lr.status = "CLOSED"
            result["closed"] += 1

    # 2) CLOSING → 검수 끝났으면 CLOSED 확정
    closing = db.execute(
        select(LetterRequest).where(LetterRequest.status == "CLOSING")
        .with_for_update(skip_locked=True)
    ).scalars().all()
    for lr in closing:
        if not _has_pending_letters(db, lr.id):
            lr.status = "CLOSED"
            result["closed"] += 1

    db.commit()
    return result


def purge_expired_requests(db: Session) -> int:
    now = datetime.now(timezone.utc)
    retention_days = settings_svc.get_int(db, "expired_request_retention_days", 7)
    cutoff = now - timedelta(days=retention_days)

    rows = db.execute(
        select(LetterRequest).where(
            LetterRequest.status == "EXPIRED",
            LetterRequest.deleted_at.isnot(None),
            LetterRequest.deleted_at < cutoff,
        ).with_for_update(skip_locked=True)
    ).scalars().all()
    purged = 0
    for lr in rows:
        # 0통 요청이라 letters는 없음. 안전하게 잔여 letters 먼저 정리.
        db.execute(text("DELETE FROM letters WHERE request_id=:id"), {"id": lr.id})
        db.delete(lr)
        purged += 1
    db.commit()
    return purged
