# 신고 판정 처리 (운영자 A-03)
#
# decision=NO_ISSUE(문제없음) | ACTIONED(문제있음). ACTIONED면 대상 내림(WITHDRAWN) +
# 피신고자 제재 단계 자동 계산(sanctions.apply_sanction) + 같은 대상 대기 신고 일괄 종결.
# 호출자(라우터)가 결과를 응답으로 감싼다. 커밋은 이 함수가 수행한다.

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional, Tuple

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Letter, LetterRequest, Report, Sanction
from app.services import jobs, notifications, sanctions


def _owner_of_target(db: Session, target_type: str, target_id: int) -> Optional[int]:
    if target_type == "LETTER":
        letter = db.get(Letter, target_id)
        return letter.sender_id if letter is not None else None
    if target_type == "REQUEST":
        lr = db.get(LetterRequest, target_id)
        return lr.requester_id if lr is not None else None
    if target_type == "READING":
        row = db.execute(
            text("SELECT user_id FROM readings WHERE id = :id"), {"id": target_id}
        ).first()
        return row[0] if row is not None else None
    return None


def _take_down_target(db: Session, target_type: str, target_id: int) -> None:
    if target_type == "LETTER":
        letter = db.get(Letter, target_id)
        if letter is not None:
            letter.status = "WITHDRAWN"
            # 수신자 우체통·북마크에서 제거, 참조 없으면 S3 삭제 등록
            db.execute(
                text("UPDATE mailbox SET status='EXPIRED', deleted_at=now() "
                     "WHERE letter_id=:id AND deleted_at IS NULL"),
                {"id": target_id},
            )
            db.execute(text("DELETE FROM letter_bookmarks WHERE letter_id=:id"), {"id": target_id})
            jobs.enqueue_s3_delete(db, letter.audio_key)
    elif target_type == "REQUEST":
        # B-12 편지 요청 내림: 공개 목록에서 제거(소프트 삭제)
        lr = db.get(LetterRequest, target_id)
        if lr is not None:
            lr.status = "REJECTED"
            lr.deleted_at = datetime.now(timezone.utc)
    elif target_type == "READING":
        db.execute(
            text("UPDATE readings SET status='WITHDRAWN', is_hidden=true WHERE id=:id"),
            {"id": target_id},
        )


def decide_report(
    db: Session,
    report_id: int,
    admin_id: int,
    decision: str,            # NO_ISSUE / ACTIONED
    memo: Optional[str] = None,
) -> Tuple[Report, Optional[Sanction]]:
    report = db.get(Report, report_id)
    if report is None:
        raise AppError("CONTENT_UNAVAILABLE", "신고를 찾을 수 없어요")
    if report.status != "PENDING":
        raise AppError("ALREADY_DECIDED", "이미 처리된 신고예요")

    now = datetime.now(timezone.utc)
    sanction: Optional[Sanction] = None

    if decision == "ACTIONED":
        _take_down_target(db, report.target_type, report.target_id)
        owner = _owner_of_target(db, report.target_type, report.target_id)
        if owner is not None:
            sanction = sanctions.apply_sanction(db, owner, report.id, report.reason_code, admin_id)
            # 제재 안내 알림(공지 분류) — 평가 숫자 없이
            notifications.enqueue_push(db, owner, "SANCTION", {"level": sanction.level})
        # 같은 대상의 다른 대기 신고도 함께 종결
        siblings = db.execute(
            select(Report).where(
                Report.target_type == report.target_type,
                Report.target_id == report.target_id,
                Report.status == "PENDING",
                Report.id != report.id,
            )
        ).scalars().all()
        for sib in siblings:
            sib.status = "RESOLVED"
            sib.resolution = "ACTIONED"
            sib.resolved_by = admin_id
            sib.resolved_at = now

    report.status = "RESOLVED"
    report.resolution = decision
    report.resolved_by = admin_id
    report.resolved_at = now
    db.commit()
    if sanction is not None:
        db.refresh(sanction)
    db.refresh(report)
    return report, sanction
