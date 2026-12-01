# 편지 요청 API 6개 (개발자 2) — 계약: openapi_app_all_v0.2_11-30.yaml

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core import responses
from app.core.pagination import clamp_limit, decode_cursor, encode_cursor, take_page
from app.core.security import get_current_user
from app.database import get_db
from app.models import LetterRequest, RequestExample, User
from app.schemas.letter_request import LetterRequestCheckBody, LetterRequestCreateBody
from app.services import moderation, review_queue, settings as settings_svc
from app.services.sanctions import check_sanction

router = APIRouter(prefix="/api/v1", tags=["letter-requests"])

TITLE_MAX = 10
CONTENT_MAX = 50


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _my_request(lr: LetterRequest) -> dict:
    return {
        "id": str(lr.public_id),
        "title": lr.title,
        "content": lr.content,
        "status": lr.status,
        "publishedAt": _iso(lr.published_at),
        "expiresAt": _iso(lr.expires_at),
        "rejectReason": lr.reject_reason,
        "createdAt": _iso(lr.created_at),
    }


def _open_card(lr: LetterRequest, closing_soon: bool) -> dict:
    return {
        "id": str(lr.public_id),
        "title": lr.title,
        "content": lr.content,
        "expiresAt": _iso(lr.expires_at),
        "closingSoon": closing_soon,
    }


def _check_lengths(title: str, content: str) -> None:
    if len(title) > TITLE_MAX or len(content) > CONTENT_MAX:
        raise AppError("TEXT_TOO_LONG", details={"maxTitle": TITLE_MAX, "maxContent": CONTENT_MAX})


@router.get("/letter-requests/examples")
def get_examples(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    rows = db.execute(
        select(RequestExample)
        .where(RequestExample.is_active.is_(True))
        .order_by(RequestExample.sort_order.asc(), RequestExample.id.asc())
    ).scalars().all()
    return responses.ok({"items": [{"id": str(r.public_id), "text": r.text} for r in rows]})


@router.post("/letter-requests/check")
def check_request(
    body: LetterRequestCheckBody,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    _check_lengths(body.title, body.content)
    reason = moderation.scan_text(db, body.title, body.content)
    return responses.ok({"blocked": reason is not None, "reasonType": reason})


@router.post("/letter-requests", status_code=201)
def create_request(
    body: LetterRequestCreateBody,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _check_lengths(body.title, body.content)
    check_sanction(db, user)

    # 24시간 1회 쿨다운
    cooldown_h = settings_svc.get_int(db, "request_cooldown_hours", 24)
    last = db.execute(
        select(LetterRequest)
        .where(LetterRequest.requester_id == user.id)
        .order_by(LetterRequest.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    # The checklist allows immediate retry after rejection.
    if last is not None and last.status != "REJECTED" and last.created_at is not None:
        now = datetime.now(timezone.utc)
        retry_at = last.created_at + timedelta(hours=cooldown_h)
        if now < retry_at:
            raise AppError("REQUEST_COOLDOWN", details={"retryAt": retry_at.isoformat()})

    reason = moderation.scan_text(db, body.title, body.content)
    if reason is not None:
        raise AppError("TEXT_BLOCKED", details={"reasonType": reason})

    lr = LetterRequest(
        requester_id=user.id,
        title=body.title,
        content=body.content,
        status="REVIEWING",
    )
    db.add(lr)
    db.flush()
    review_queue.enqueue(db, "REQUEST", lr.id, "TEXT")
    db.commit()
    db.refresh(lr)
    return responses.ok(_my_request(lr))


@router.get("/letter-requests")
def list_open_requests(
    cursor: Optional[str] = Query(default=None),
    limit: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)
    lim = clamp_limit(limit)
    closing_h = settings_svc.get_int(db, "request_closing_soon_hours", 6)
    closing_threshold = now + timedelta(hours=closing_h)

    base = (
        select(LetterRequest)
        .where(
            LetterRequest.status == "PUBLISHED",
            LetterRequest.deleted_at.is_(None),
            LetterRequest.expires_at.isnot(None),
            LetterRequest.expires_at > now,
            LetterRequest.requester_id != user.id,  # 본인 요청 제외
        )
    )

    # 마감 임박 묶음(상단 강조): 마감 6시간 이내, 임박 순
    closing_rows = db.execute(
        base.where(LetterRequest.expires_at <= closing_threshold)
        .order_by(LetterRequest.expires_at.asc())
        .limit(lim)
    ).scalars().all()
    closing_soon_cards = [_open_card(lr, True) for lr in closing_rows]

    # 전체 목록: 요청된 지 오래된 순(created_at·id asc), 커서 keyset
    after = decode_cursor(cursor)
    stmt = base.order_by(LetterRequest.id.asc()).limit(lim + 1)
    if after is not None:
        stmt = stmt.where(LetterRequest.id > after)
    rows = db.execute(stmt).scalars().all()
    items, next_id = take_page(rows, lim)
    item_cards = [
        _open_card(lr, lr.expires_at is not None and lr.expires_at <= closing_threshold)
        for lr in items
    ]
    next_cursor = encode_cursor(next_id) if next_id is not None else None
    return responses.page(item_cards, next_cursor, extra={"closingSoon": closing_soon_cards})


@router.get("/letter-requests/{request_id}")
def get_request(
    request_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)
    lr = db.execute(
        select(LetterRequest).where(LetterRequest.public_id == request_id)
    ).scalar_one_or_none()
    visible = (
        lr is not None
        and lr.status == "PUBLISHED"
        and lr.deleted_at is None
        and lr.expires_at is not None
        and lr.expires_at > now
    )
    if not visible:
        raise AppError("REQUEST_CLOSED")
    closing_h = settings_svc.get_int(db, "request_closing_soon_hours", 6)
    closing = lr.expires_at <= now + timedelta(hours=closing_h)
    return responses.ok(_open_card(lr, closing))


@router.get("/users/me/letter-requests")
def my_requests(
    cursor: Optional[str] = Query(default=None),
    limit: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    lim = clamp_limit(limit)
    after = decode_cursor(cursor)
    stmt = (
        select(LetterRequest)
        .where(LetterRequest.requester_id == user.id)
        .order_by(LetterRequest.id.desc())
        .limit(lim + 1)
    )
    if after is not None:
        stmt = stmt.where(LetterRequest.id < after)
    rows = db.execute(stmt).scalars().all()
    items, next_id = take_page(rows, lim)
    next_cursor = encode_cursor(next_id) if next_id is not None else None
    return responses.page([_my_request(lr) for lr in items], next_cursor)
