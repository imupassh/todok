# 운영자 검수 큐 API (A-01·A-02) — 계약: openapi_admin_moderation_v0.1_11-28.yaml
# GET /admin/reviews (글/음성 대기열), POST approve, POST reject

from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core import responses
from app.core.errors import AppError
from app.core.pagination import clamp_limit, decode_cursor, encode_cursor, take_page
from app.core.security import require_admin
from app.database import get_db
from app.models import Letter, LetterRequest, ReviewQueue, User
from app.schemas.admin import ReviewRejectBody
from app.services import reviews as reviews_svc
from app.services import storage

router = APIRouter(prefix="/api/v1/admin", tags=["admin-review"])

# query type → review_queue.target_type
_TYPE_MAP = {"request": "REQUEST", "reading": "READING", "letter": "LETTER"}
_STREAM_TTL = 600  # 검수용 서명 URL 10분


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def _decision_result(item: ReviewQueue) -> dict:
    return {
        "id": item.id,
        "status": item.status,            # APPROVED / REJECTED
        "decidedAt": _iso(item.decided_at),
    }


def _enrich(db: Session, item: ReviewQueue) -> dict:
    base = {
        "id": item.id,
        "targetType": item.target_type,
        "queueType": item.queue_type,
        "createdAt": _iso(item.created_at),
        "filterResult": item.filter_result,
        "title": None,
        "content": None,
        "audioUrl": None,
        "sttText": None,
        "sourceText": None,
        "targetId": None,
    }
    if item.target_type == "REQUEST":
        lr = db.get(LetterRequest, item.target_id)
        if lr is not None:
            base["targetId"] = str(lr.public_id)
            base["title"] = lr.title
            base["content"] = lr.content
    elif item.target_type == "LETTER":
        letter = db.get(Letter, item.target_id)
        if letter is not None:
            base["targetId"] = str(letter.public_id)
            base["sttText"] = letter.stt_text
            base["audioUrl"] = storage.presigned_get(letter.audio_key, _STREAM_TTL)
            req = db.get(LetterRequest, letter.request_id)
            base["sourceText"] = req.content if req is not None else None
    elif item.target_type == "READING":
        # 개발자 1 테이블: 모델 미존재라 raw SQL로 최소 필드 조회
        row = db.execute(
            text("SELECT public_id, audio_key, stt_text, passage_id FROM readings WHERE id=:id"),
            {"id": item.target_id},
        ).first()
        if row is not None:
            base["targetId"] = str(row[0])
            base["audioUrl"] = storage.presigned_get(row[1], _STREAM_TTL)
            base["sttText"] = row[2]
            prow = db.execute(
                text("SELECT text FROM passages WHERE id=:id"), {"id": row[3]}
            ).first()
            base["sourceText"] = prow[0] if prow is not None else None
    return base


@router.get("/reviews")
def get_reviews(
    type: str = Query(...),
    cursor: Optional[str] = Query(default=None),
    limit: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    target_type = _TYPE_MAP.get(type)
    if target_type is None:
        raise AppError("SERVER_ERROR", "type은 request/reading/letter 중 하나예요", status=400)

    lim = clamp_limit(limit)
    pending_count = db.execute(
        select(func.count(ReviewQueue.id)).where(
            ReviewQueue.target_type == target_type, ReviewQueue.status == "PENDING"
        )
    ).scalar_one()

    after = decode_cursor(cursor)
    stmt = (
        select(ReviewQueue)
        .where(ReviewQueue.target_type == target_type, ReviewQueue.status == "PENDING")
        .order_by(ReviewQueue.id.asc())
        .limit(lim + 1)
    )
    if after is not None:
        stmt = stmt.where(ReviewQueue.id > after)
    rows = db.execute(stmt).scalars().all()
    items, next_id = take_page(rows, lim)
    next_cursor = encode_cursor(next_id) if next_id is not None else None
    return responses.page(
        [_enrich(db, it) for it in items],
        next_cursor,
        extra={"pendingCount": pending_count},
    )


@router.post("/reviews/{review_id}/approve")
def approve_review(
    review_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    item = reviews_svc.approve(db, review_id, admin.id)
    return responses.ok(_decision_result(item))


@router.post("/reviews/{review_id}/reject")
def reject_review(
    review_id: int,
    body: ReviewRejectBody,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    item = reviews_svc.reject(db, review_id, admin.id, body.reason_code, body.memo)
    return responses.ok(_decision_result(item))
