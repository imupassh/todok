# F-2 내 음성·STT 전체 삭제 (개발자 2)
#
# 사용자가 올린 모든 음성·STT를 내린다. 호출자가 commit 한다.
#  - 편지(letters, 개발자 2): 내가 보낸 편지를 WITHDRAWN 처리 + stt_text 제거
#    + 받은 사람 우체통/북마크 정리 + S3 삭제 작업 등록(D-18)
#  - 낭독(readings, 개발자 1 테이블): 테이블이 있을 때만 to_regclass 가드로
#    WITHDRAWN + is_hidden + stt_text 제거 + S3 삭제 등록. 미생성 환경이면 no-op.
#
# 오디오 파일 자체는 S3_DELETE Worker(작업 ②, 개발자 1)가 비동기로 제거한다.

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Letter, LetterBookmark, Mailbox
from app.services import jobs


def purge_user_voices(db: Session, user_id: int) -> dict:
    now = datetime.now(timezone.utc)
    result = {"letters": 0, "readings": 0}

    # 1) 내가 보낸 편지 전부(WITHDRAWN 제외) → 음성·STT 내림
    letters = db.execute(
        select(Letter).where(
            Letter.sender_id == user_id,
            Letter.status != "WITHDRAWN",
        )
    ).scalars().all()
    for letter in letters:
        letter.status = "WITHDRAWN"
        letter.stt_text = None
        # 받은 사람 우체통에서 제거
        for m in db.execute(
            select(Mailbox).where(
                Mailbox.letter_id == letter.id, Mailbox.deleted_at.is_(None)
            )
        ).scalars().all():
            m.status = "EXPIRED"
            m.deleted_at = now
        # 북마크(받은/보낸) 제거
        for b in db.execute(
            select(LetterBookmark).where(LetterBookmark.letter_id == letter.id)
        ).scalars().all():
            db.delete(b)
        # 참조 사라짐 → S3 삭제 등록(D-18)
        jobs.enqueue_s3_delete(db, letter.audio_key)
        result["letters"] += 1

    # 2) 내 낭독 전부(개발자 1 테이블) → readings 존재할 때만
    if db.execute(text("SELECT to_regclass('readings')")).scalar() is not None:
        rows = db.execute(
            text(
                "SELECT audio_key FROM readings "
                "WHERE user_id = :uid AND status <> 'WITHDRAWN'"
            ),
            {"uid": user_id},
        ).all()
        for (audio_key,) in rows:
            jobs.enqueue_s3_delete(db, audio_key)
        db.execute(
            text(
                "UPDATE readings SET status='WITHDRAWN', is_hidden=true, stt_text=NULL "
                "WHERE user_id = :uid AND status <> 'WITHDRAWN'"
            ),
            {"uid": user_id},
        )
        result["readings"] = len(rows)

    return result
