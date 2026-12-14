# 편지 요청 API 6개 (개발자 2) — 계약: openapi_app_all_v0.2_11-30.yaml

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core import responses
from app.core.pagination import clamp_limit, decode_cursor, encode_cursor, take_page
from app.core.security import get_current_user, require_onboarded_user
from app.database import get_db
from app.models import Letter, LetterRequest, Report, RequestExample, User
from app.schemas.letter_request import LetterRequestCheckBody, LetterRequestCreateBody
from app.services import moderation, review_queue, settings as settings_svc, notifications
from app.services.sanctions import check_sanction
from app.services.request_cooldown import request_cooldown_state

router = APIRouter(
    prefix="/api/v1",
    tags=["letter-requests"],
    dependencies=[Depends(require_onboarded_user)],  # 온보딩 전 토큰 차단
)

TITLE_MAX = 10
CONTENT_MAX = 100  # 팀 결정(2026-12-11): 답장 녹음 예시문 수용 위해 50→100


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _my_request(lr: LetterRequest) -> dict:
    return {
        "id": str(lr.public_id),
        "title": lr.title,
        "content": lr.content,
        "status": lr.status,
        "replyCount": lr.letter_count or 0,                        # B-4
        "completedAt": _iso(lr.completed_at),                      # B-4
        "completionAcknowledged": bool(lr.completion_acknowledged),  # B-4
        "publishedAt": _iso(lr.published_at),
        "expiresAt": _iso(lr.expires_at),
        "rejectReason": lr.reject_reason,
        "createdAt": _iso(lr.created_at),
    }


def _open_card(db: Session, lr: LetterRequest, closing_soon: bool) -> dict:
    requester = db.get(User, lr.requester_id)
    return {
        "id": str(lr.public_id),
        "title": lr.title,
        "content": lr.content,
        "expiresAt": _iso(lr.expires_at),
        "closingSoon": closing_soon,
        "replyCount": lr.letter_count or 0,                              # B-6
        "publishedAt": _iso(lr.published_at),                            # B-6
        "requesterNickname": requester.nickname if requester is not None else None,  # B-6
    }


def _review_exempt_kakao_ids(db: Session) -> set[int]:
    """시연 촬영용 계정: 설정값(쉼표 구분 kakao_id)으로 요청 검수·쿨다운 면제."""
    raw = settings_svc.get_value(db, "review_exempt_kakao_ids")
    ids: set[int] = set()
    if raw:
        for part in raw.replace(" ", "").split(","):
            if part.isdigit():
                ids.add(int(part))
    return ids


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

    # 시연 촬영용 면제 계정: 쿨다운·운영자 검수 모두 건너뛰고 즉시 공개(PUBLISHED).
    exempt = user.kakao_id in _review_exempt_kakao_ids(db)

    # 검수 중에는 대기, 반려는 즉시 재요청, 공개 후에는 published_at 기준 쿨다운.
    if not exempt:
        blocked, available_at = request_cooldown_state(db, user.id)
        if blocked:
            details = {"retryAt": available_at.isoformat()} if available_at is not None else None
            message = "요청 검수가 끝난 뒤 다시 요청할 수 있어요" if available_at is None else None
            raise AppError("REQUEST_COOLDOWN", message=message, details=details)

    reason = moderation.scan_text(db, body.title, body.content)
    if reason is not None:
        raise AppError("TEXT_BLOCKED", details={"reasonType": reason})

    if exempt:
        now = datetime.now(timezone.utc)
        ttl_h = settings_svc.get_int(db, "request_publish_ttl_hours", 24)
        lr = LetterRequest(
            requester_id=user.id,
            title=body.title,
            content=body.content,
            status="PUBLISHED",
            published_at=now,
            expires_at=now + timedelta(hours=ttl_h),
        )
        db.add(lr)
        db.flush()
        notifications.enqueue_push(db, lr.requester_id, "REQUEST_PUBLISHED",
                                   {"requestId": str(lr.public_id)})
    else:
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

    # D-3 제외 대상
    #  - 내가 이미 답장한 요청(letters.sender_id = me)
    #  - 내가 신고한 요청(reports target_type=REQUEST)
    #  - 본인 요청 / COMPLETED(정원 참, status!=PUBLISHED로 자연 제외)
    answered = select(Letter.request_id).where(Letter.sender_id == user.id)
    reported = select(Report.target_id).where(
        Report.reporter_id == user.id, Report.target_type == "REQUEST"
    )
    base = (
        select(LetterRequest)
        .where(
            LetterRequest.status == "PUBLISHED",
            LetterRequest.deleted_at.is_(None),
            LetterRequest.expires_at.isnot(None),
            LetterRequest.expires_at > now,
            LetterRequest.requester_id != user.id,  # 본인 요청 제외
            LetterRequest.id.notin_(answered),       # 이미 답장한 요청 제외(D-3)
            LetterRequest.id.notin_(reported),       # 내가 신고한 요청 제외(D-3)
        )
    )

    # 마감 임박 묶음(상단 강조): 마감 6시간 이내, 임박 순
    closing_rows = db.execute(
        base.where(LetterRequest.expires_at <= closing_threshold)
        .order_by(LetterRequest.expires_at.asc())
        .limit(lim)
    ).scalars().all()
    closing_soon_cards = [_open_card(db, lr, True) for lr in closing_rows]

    # 전체 목록: 요청된 지 오래된 순(created_at·id asc), 커서 keyset
    after = decode_cursor(cursor)
    stmt = base.order_by(LetterRequest.id.asc()).limit(lim + 1)
    if after is not None:
        stmt = stmt.where(LetterRequest.id > after)
    rows = db.execute(stmt).scalars().all()
    items, next_id = take_page(rows, lim)
    item_cards = [
        _open_card(db, lr, lr.expires_at is not None and lr.expires_at <= closing_threshold)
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
    return responses.ok(_open_card(db, lr, closing))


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
        .where(LetterRequest.deleted_at.is_(None))   # D-12: 0통 EXPIRED(소프트삭제)는 24h 뒤 목록에서 숨김(11/21 WF)
        .order_by(LetterRequest.id.desc())
        .limit(lim + 1)
    )
    if after is not None:
        stmt = stmt.where(LetterRequest.id < after)
    rows = db.execute(stmt).scalars().all()
    items, next_id = take_page(rows, lim)
    next_cursor = encode_cursor(next_id) if next_id is not None else None
    return responses.page([_my_request(lr) for lr in items], next_cursor)


@router.post("/users/me/letter-requests/{request_id}/completion-ack", status_code=204)
def acknowledge_completion(
    request_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # C-4: 요청자가 "답장이 다 왔어요" 완료 팝업을 확인했다고 기록
    lr = db.execute(
        select(LetterRequest).where(LetterRequest.public_id == request_id)
    ).scalar_one_or_none()
    if lr is None or lr.requester_id != user.id:
        raise AppError("CONTENT_UNAVAILABLE", "대상을 찾을 수 없어요", status=404)
    if not lr.completion_acknowledged:
        lr.completion_acknowledged = True
        db.commit()
    return Response(status_code=204)
