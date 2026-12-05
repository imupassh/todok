# 공용 신고·반응 API (개발자 2) — GET /reaction-types, /report-reasons, POST /reports
# 계약: openapi_app_all_v0.2_11-30.yaml (moderation-shared)

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core import responses
from app.core.errors import AppError
from app.core.security import get_current_user
from app.database import get_db
from app.models import Letter, LetterRequest, Report, User
from app.schemas.moderation import ReportCreateRequest
from app.services import reference

router = APIRouter(prefix="/api/v1", tags=["moderation-shared"])


@router.get("/reaction-types")
def get_reaction_types(_: User = Depends(get_current_user)):
    return responses.ok({"items": reference.REACTION_TYPES})


@router.get("/report-reasons")
def get_report_reasons(_: User = Depends(get_current_user)):
    return responses.ok({"items": reference.REPORT_REASONS})


def _resolve_target(db: Session, target_type: str, public_id: UUID):
    """대상 public_id → 내부 정수 id. 없으면 None."""
    if target_type == "LETTER":
        letter = db.execute(
            select(Letter).where(Letter.public_id == public_id)
        ).scalar_one_or_none()
        if letter is None or letter.status in ("WITHDRAWN", "REJECTED"):
            return None
        return letter.id
    if target_type == "REQUEST":
        lr = db.execute(
            select(LetterRequest).where(LetterRequest.public_id == public_id)
        ).scalar_one_or_none()
        if lr is None or lr.deleted_at is not None or lr.status in ("REJECTED", "EXPIRED"):
            return None
        return lr.id
    if target_type == "READING":
        # 개발자 1 테이블: raw SQL (회수·삭제·숨김 제외)
        row = db.execute(
            text(
                "SELECT id FROM readings "
                "WHERE public_id = :pid AND deleted_at IS NULL "
                "AND status NOT IN ('WITHDRAWN','REJECTED')"
            ),
            {"pid": str(public_id)},
        ).first()
        return row[0] if row is not None else None
    return None


@router.post("/reports", status_code=201)
def create_report(
    body: ReportCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if body.target_type not in ("READING", "LETTER", "REQUEST"):
        raise AppError("SERVER_ERROR", "targetType은 READING/LETTER/REQUEST예요", status=400)
    if not reference.is_report_code(body.reason_code):
        raise AppError("SERVER_ERROR", "알 수 없는 신고 사유예요", status=400)

    target_id = _resolve_target(db, body.target_type, body.target_id)
    if target_id is None:
        raise AppError("CONTENT_UNAVAILABLE", "대상을 찾을 수 없어요")

    # 중복 신고 (reporter + target 유니크)
    dup = db.execute(
        select(Report).where(
            Report.reporter_id == user.id,
            Report.target_type == body.target_type,
            Report.target_id == target_id,
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise AppError("ALREADY_REPORTED")

    detail = (body.detail or "").strip() or None
    report = Report(
        reporter_id=user.id,
        target_type=body.target_type,
        target_id=target_id,
        reason_code=body.reason_code,
        detail=detail,          # B-12 신고 상세(ETC 자유 입력)
        status="PENDING",
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    # 신고자에게만 즉시 숨김(목록·피드에서 reports를 조인해 제외). reportId는 UUID(B-12).
    return responses.ok({"reportId": str(report.public_id), "hiddenForReporter": True})
