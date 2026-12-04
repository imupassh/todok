# 운영자 신고·제재 API (A-03·A-04) — 계약: openapi_admin_moderation_v0.1_11-28.yaml
# GET /admin/reports, POST /admin/reports/{id}/decision, GET /admin/users/{id}/sanctions

from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core import responses
from app.core.errors import AppError
from app.core.pagination import clamp_limit, decode_cursor, encode_cursor, take_page
from app.core.security import require_admin
from app.database import get_db
from app.models import Letter, LetterRequest, Report, Sanction, User
from app.schemas.admin import ReportDecisionBody
from app.services import reports as reports_svc
from app.services import sanctions as sanctions_svc
from app.services import storage
from app.services.reference import REPORT_REASONS

router = APIRouter(prefix="/api/v1/admin", tags=["admin-report"])

_STREAM_TTL = 600
_SEVERITY = {r["code"]: r["severity"] for r in REPORT_REASONS}


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def _sanction_dict(db: Session, s: Sanction) -> dict:
    report_uuid = None
    if s.report_id is not None:
        rep = db.get(Report, s.report_id)
        report_uuid = str(rep.public_id) if rep is not None else None
    return {
        "id": s.id,
        "level": s.level,
        "reason": s.reason,
        "reportId": report_uuid,   # B-12 UUID 통일
        "startsAt": _iso(s.starts_at),
        "endsAt": _iso(s.ends_at),
        "createdAt": _iso(s.created_at),
    }


def _report_queue_item(db: Session, r: Report) -> dict:
    target_uuid = None
    audio_url = None
    stt_text = None
    source_text = None

    if r.target_type == "LETTER":
        letter = db.get(Letter, r.target_id)
        if letter is not None:
            target_uuid = str(letter.public_id)
            audio_url = storage.presigned_get(letter.audio_key, _STREAM_TTL)
            stt_text = letter.stt_text
            req = db.get(LetterRequest, letter.request_id)
            source_text = req.content if req is not None else None
    elif r.target_type == "REQUEST":
        lr = db.get(LetterRequest, r.target_id)
        if lr is not None:
            target_uuid = str(lr.public_id)
            source_text = f"{lr.title} / {lr.content}"
    elif r.target_type == "READING":
        row = db.execute(
            text("SELECT public_id, audio_key, stt_text, passage_id FROM readings WHERE id=:id"),
            {"id": r.target_id},
        ).first()
        if row is not None:
            target_uuid = str(row[0])
            audio_url = storage.presigned_get(row[1], _STREAM_TTL)
            stt_text = row[2]
            prow = db.execute(
                text("SELECT text FROM passages WHERE id=:id"), {"id": row[3]}
            ).first()
            source_text = prow[0] if prow is not None else None

    report_count = db.execute(
        select(func.count(func.distinct(Report.reporter_id))).where(
            Report.target_type == r.target_type,
            Report.target_id == r.target_id,
        )
    ).scalar_one()

    return {
        "id": str(r.public_id),
        "targetType": r.target_type,
        "targetId": target_uuid,
        "reasonCode": r.reason_code,
        "detail": r.detail,
        "severity": _SEVERITY.get(r.reason_code, 1),
        "reportCount": report_count,
        "audioUrl": audio_url,
        "sttText": stt_text,
        "sourceText": source_text,
        "createdAt": _iso(r.created_at),
    }


@router.get("/reports")
def get_reports(
    status: str = Query(default="PENDING"),
    cursor: Optional[str] = Query(default=None),
    limit: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    lim = clamp_limit(limit)
    pending_count = db.execute(
        select(func.count(Report.id)).where(Report.status == "PENDING")
    ).scalar_one()

    after = decode_cursor(cursor)
    stmt = (
        select(Report)
        .where(Report.status == status)
        .order_by(Report.id.asc())
        .limit(lim + 1)
    )
    if after is not None:
        stmt = stmt.where(Report.id > after)
    rows = db.execute(stmt).scalars().all()
    items, next_id = take_page(rows, lim)
    next_cursor = encode_cursor(next_id) if next_id is not None else None
    return responses.page(
        [_report_queue_item(db, r) for r in items],
        next_cursor,
        extra={"pendingCount": pending_count},
    )


@router.post("/reports/{report_id}/decision")
def decide_report(
    report_id: UUID,
    body: ReportDecisionBody,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if body.decision not in ("NO_ISSUE", "ACTIONED"):
        raise AppError("SERVER_ERROR", "decision은 NO_ISSUE/ACTIONED예요", status=400)
    target = db.execute(
        select(Report).where(Report.public_id == report_id)
    ).scalar_one_or_none()
    if target is None:
        raise AppError("CONTENT_UNAVAILABLE", "신고를 찾을 수 없어요")
    report, sanction = reports_svc.decide_report(db, target.id, admin.id, body.decision, body.memo)
    return responses.ok({
        "reportId": str(report.public_id),
        "resolution": report.resolution,
        "sanction": _sanction_dict(db, sanction) if sanction is not None else None,
    })


@router.get("/users/{user_id}/sanctions")
def get_user_sanctions(
    user_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    # 계약은 PublicId(UUID)지만 users에 public_id가 없어 내부 정수 id로 해석(개발자 1과 조율 필요).
    try:
        uid = int(user_id)
    except ValueError:
        raise AppError("SERVER_ERROR", "user id 형식이 올바르지 않아요", status=400)

    user = db.get(User, uid)
    active_until = sanctions_svc.active_block_until(db, user) if user is not None else None
    rows = db.execute(
        select(Sanction).where(Sanction.user_id == uid).order_by(Sanction.starts_at.desc())
    ).scalars().all()
    return responses.ok({
        "userId": user_id,
        "activeBlockUntil": _iso(active_until),
        "items": [_sanction_dict(db, s) for s in rows],
    })
