# 작업 ④ 편지 도착 처리 (L-01·L-06·L-07)
#
# 승인 이벤트에서 호출. 우체통 insert → 안 읽은 편지 5개 유지(6번째 도착 시 가장 오래된 1개 소각)
# → 도착 푸시. 소각 알림은 D-17: 별도 플래그 없이 안 읽은 수가 4→5로 전이할 때만 1회.
# 수신자 = 요청 작성자(letter_requests.requester_id). 호출자가 commit 한다.

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Letter, LetterBookmark, LetterRequest, Mailbox
from app.services import notifications, settings as settings_svc


def deliver_letter(db: Session, letter: Letter) -> None:
    # 멱등: 이미 우체통에 있으면 재처리 안 함
    exists = db.execute(
        select(Mailbox).where(Mailbox.letter_id == letter.id)
    ).scalar_one_or_none()
    if exists is not None:
        return

    req = db.get(LetterRequest, letter.request_id)
    if req is None:
        return
    recipient_id = req.requester_id
    now = datetime.now(timezone.utc)
    unread_max = settings_svc.get_int(db, "unread_letter_max", 5)

    unread_before = db.execute(
        select(func.count(Mailbox.id)).where(
            Mailbox.recipient_id == recipient_id,
            Mailbox.status == "UNREAD",
            Mailbox.deleted_at.is_(None),
        )
    ).scalar_one()

    db.add(Mailbox(recipient_id=recipient_id, letter_id=letter.id, status="UNREAD", created_at=now))
    letter.delivered_at = now
    req.letter_count = (req.letter_count or 0) + 1

    # E-1 답장 정원(기본 3명) 충족 → COMPLETED 전이(24시간 마감 자동작업 ⑥에서 제외)
    reply_max = settings_svc.get_int(db, "letter_reply_max", 3)
    if req.letter_count >= reply_max and req.status != "COMPLETED":
        req.status = "COMPLETED"
        req.completed_at = now
        notifications.enqueue_push(db, recipient_id, "REQUEST_COMPLETED",
                                   {"requestId": str(req.public_id)})

    unread_now = unread_before + 1

    # D-17: 안 읽은 수가 (max-1)→max 로 전이할 때만 소각 경고 1회(푸시만)
    if unread_before == unread_max - 1 and unread_now == unread_max:
        notifications.enqueue_push(db, recipient_id, "MAILBOX_FULL_WARNING", {"unread": unread_now})

    # 초과분(6번째 이상) → 가장 오래된 안 읽은 편지부터 소각해 max 유지
    # Q6-2: 북마크(받은함)한 편지는 소각 대상에서 제외해 보호한다.
    if unread_now > unread_max:
        overflow = unread_now - unread_max
        bookmarked = (
            select(LetterBookmark.id)
            .where(
                LetterBookmark.user_id == recipient_id,
                LetterBookmark.letter_id == Mailbox.letter_id,
                LetterBookmark.direction == "RECEIVED",
            )
            .exists()
        )
        oldest = db.execute(
            select(Mailbox)
            .where(
                Mailbox.recipient_id == recipient_id,
                Mailbox.status == "UNREAD",
                Mailbox.deleted_at.is_(None),
                ~bookmarked,
            )
            .order_by(Mailbox.created_at.asc(), Mailbox.id.asc())
            .limit(overflow)
        ).scalars().all()
        for m in oldest:
            m.status = "BURNED"

    # 도착 알림(요청자에게): 내 요청에 답장 도착
    notifications.enqueue_push(db, recipient_id, "REPLY_ARRIVED", {"letterId": str(letter.public_id)})
