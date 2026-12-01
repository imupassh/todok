# 편지 보내기 앱 API (개발자 2) — Day 2 분량: GET /stamps, POST /letters/upload-url
# 계약: openapi_app_all_v0.2_11-30.yaml

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import responses
from app.core.errors import AppError
from app.core.security import get_current_user
from app.database import get_db
from app.models import Letter, LetterRequest, Stamp, User
from app.schemas.letter import LetterUploadUrlRequest
from app.services import settings as settings_svc, storage
from app.services.sanctions import check_sanction

router = APIRouter(prefix="/api/v1", tags=["letters"])


@router.get("/stamps")
def list_stamps(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    rows = db.execute(
        select(Stamp)
        .where(Stamp.is_active.is_(True))
        .order_by(Stamp.sort_order.asc(), Stamp.id.asc())
    ).scalars().all()
    items = [
        {
            "id": str(s.public_id),
            "name": s.name,
            "imageUrl": storage.presigned_get(s.image_key, 3600),
            "sortOrder": s.sort_order,
        }
        for s in rows
    ]
    return responses.ok({"items": items})


@router.post("/letters/upload-url")
def create_letter_upload_url(
    body: LetterUploadUrlRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)

    # 1) 녹음 길이 (30초)
    max_sec = settings_svc.get_int(db, "letter_duration_sec", 30)
    if body.duration_sec is None or body.duration_sec <= 0 or body.duration_sec > max_sec:
        raise AppError("RECORDING_TOO_LONG", details={"limitSec": max_sec})

    # 2) 제재
    check_sanction(db, user)

    # 3) 요청이 게시 중인지 (PUBLISHED · 미삭제 · 미만료)
    lr = db.execute(
        select(LetterRequest).where(LetterRequest.public_id == body.request_id)
    ).scalar_one_or_none()
    open_now = (
        lr is not None
        and lr.status == "PUBLISHED"
        and lr.deleted_at is None
        and lr.expires_at is not None
        and lr.expires_at > now
    )
    if not open_now:
        raise AppError("REQUEST_CLOSED")

    # 4) 하루 편지 보내기 한도
    limit = settings_svc.get_int(db, "daily_letter_limit", 10)
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    sent_today = db.execute(
        select(func.count(Letter.id)).where(
            Letter.sender_id == user.id,
            Letter.created_at >= start_of_day,
        )
    ).scalar_one()
    if sent_today >= limit:
        retry_at = start_of_day + timedelta(days=1)
        raise AppError("LETTER_DAILY_LIMIT", details={"retryAt": retry_at.isoformat()})

    # 5) S3 업로드 서명 URL 발급 (음성은 서버 미경유)
    key = storage.build_object_key("letters", user.id)
    result = storage.presigned_put(key, body.content_type)
    return responses.ok(result)
