# 인앱 알림 목록·읽음 API (C-2·C-3) — 계약: openapi_app_all_v0.2
#
# 알림은 이벤트 시점에 notifications.enqueue_push 가 저장한다(E-3). 최신순 커서 페이지네이션.

from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import responses
from app.core.errors import AppError
from app.core.pagination import clamp_limit, decode_cursor, encode_cursor, take_page
from app.core.security import get_current_user, require_onboarded_user
from app.database import get_db
from app.models import Notification, User

router = APIRouter(
    prefix="/api/v1",
    tags=["notifications"],
    dependencies=[Depends(require_onboarded_user)],  # 온보딩 전 토큰 차단
)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def _item(n: Notification) -> dict:
    return {
        "id": str(n.public_id),
        "type": n.type,
        "title": n.title,
        "message": n.message,
        "createdAt": _iso(n.created_at),
        "read": bool(n.is_read),
        "targetId": n.target_id,
    }


@router.get("/users/me/notifications")
def list_notifications(
    cursor: Optional[str] = Query(default=None),
    limit: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    lim = clamp_limit(limit)
    after = decode_cursor(cursor)
    stmt = (
        select(Notification)
        .where(Notification.user_id == user.id)
        .order_by(Notification.id.desc())
        .limit(lim + 1)
    )
    if after is not None:
        stmt = stmt.where(Notification.id < after)
    rows = db.execute(stmt).scalars().all()
    items, next_id = take_page(rows, lim)
    next_cursor = encode_cursor(next_id) if next_id is not None else None
    return responses.page([_item(n) for n in items], next_cursor)


@router.post("/users/me/notifications/{notification_id}/read", status_code=204)
def mark_read(
    notification_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    n = db.execute(
        select(Notification).where(
            Notification.public_id == notification_id,
            Notification.user_id == user.id,
        )
    ).scalar_one_or_none()
    if n is None:
        raise AppError("CONTENT_UNAVAILABLE", "알림을 찾을 수 없어요", status=404)
    if not n.is_read:
        n.is_read = True
        db.commit()
    return Response(status_code=204)
