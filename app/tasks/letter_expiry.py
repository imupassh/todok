# 작업 ⑤ 열람 편지 24시간 삭제 (L-06)
#
# 조건: 우체통 상태 READ + 만료(expires_at < now) + 북마크(RECEIVED) 아님 → EXPIRED(소프트 삭제).
# 멱등·동시 실행 안전: FOR UPDATE SKIP LOCKED. 스케줄러가 주기 호출(예: 5분).
# S3 삭제는 편지에 참조가 전혀 없을 때만(발신자 보낸편지가 남아 있으면 유지) — 회수/반려 경로에서 처리.

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LetterBookmark, Mailbox


def expire_opened_letters(db: Session) -> int:
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(Mailbox)
        .where(
            Mailbox.status == "READ",
            Mailbox.expires_at.isnot(None),
            Mailbox.expires_at < now,
            Mailbox.deleted_at.is_(None),
        )
        .with_for_update(skip_locked=True)
    ).scalars().all()

    expired = 0
    for m in rows:
        bookmarked = db.execute(
            select(LetterBookmark.id).where(
                LetterBookmark.user_id == m.recipient_id,
                LetterBookmark.letter_id == m.letter_id,
                LetterBookmark.direction == "RECEIVED",
            )
        ).first() is not None
        if bookmarked:
            continue  # 북마크한 편지는 유지(L-10)
        m.status = "EXPIRED"
        m.deleted_at = now
        expired += 1

    db.commit()
    return expired
