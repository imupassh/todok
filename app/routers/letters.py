# 편지 보내기·우체통·열람·반응 앱 API (개발자 2)
# Day 2: GET /stamps, POST /letters/upload-url
# Day 3: POST /letters, GET /mailbox, POST /letters/{id}/open,
#        GET /letters/{id}/stream-url, PUT·DELETE /letters/{id}/reactions
# 계약: openapi_app_all_v0.2_11-30.yaml

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import responses
from app.core.errors import AppError
from app.core.pagination import clamp_limit, decode_cursor, encode_cursor, take_page
from app.core.security import get_current_user
from app.database import get_db
from app.models import (
    Letter, LetterBookmark, LetterRequest, Mailbox, Reaction, Stamp, User,
)
from app.schemas.letter import (
    LetterCreateRequest, LetterReactionBody, LetterUploadUrlRequest,
)
from app.services import reference, settings as settings_svc, storage, stt
from app.services.sanctions import check_sanction
from app.services.storage import validate_audio_key, validate_upload_metadata

router = APIRouter(prefix="/api/v1", tags=["letters"])

_IMAGE_TTL = 3600
_STREAM_BUFFER_SEC = 300  # 음성 길이 + 5분


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def _stamp_url(db: Session, stamp_id: int) -> Optional[str]:
    s = db.get(Stamp, stamp_id)
    return storage.presigned_get(s.image_key, _IMAGE_TTL) if s is not None else None


def _my_reaction(db: Session, user_id: int, letter_id: int) -> Optional[str]:
    r = db.execute(
        select(Reaction).where(
            Reaction.user_id == user_id,
            Reaction.target_type == "LETTER",
            Reaction.target_id == letter_id,
        )
    ).scalar_one_or_none()
    return r.reaction_type if r is not None else None


def _stream_ttl(letter: Letter) -> int:
    return (letter.duration_sec or 0) + _STREAM_BUFFER_SEC


# ---------------- Day 2 ----------------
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
            "imageUrl": storage.presigned_get(s.image_key, _IMAGE_TTL),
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

    max_sec = settings_svc.get_int(db, "letter_duration_sec", 30)
    if body.duration_sec is None or body.duration_sec <= 0 or body.duration_sec > max_sec:
        raise AppError("RECORDING_TOO_LONG", details={"limitSec": max_sec})
    try:
        validate_upload_metadata(body.content_type or "audio/mp4", body.file_size)
    except ValueError as exc:
        raise AppError("CONTENT_UNAVAILABLE", str(exc), status=400) from exc

    check_sanction(db, user)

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

    key = storage.build_object_key("letters", user.id)
    result = storage.presigned_put(key, body.content_type)
    return responses.ok(result)


# ---------------- Day 3: 편지 제출 ----------------
def _sent_letter(db: Session, letter: Letter, request_title: str) -> dict:
    return {
        "id": str(letter.public_id),
        "requestTitle": request_title,
        "status": letter.status,
        "stampImageUrl": _stamp_url(db, letter.stamp_id),
        "reaction": _my_reaction(db, letter.sender_id, letter.id),  # 상대 반응(제출 직후 None)
        "submittedAt": _iso(letter.submitted_at),
        "deliveredAt": _iso(letter.delivered_at),
    }


@router.post("/letters", status_code=201)
def create_letter(
    body: LetterCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)

    lr = db.execute(
        select(LetterRequest).where(LetterRequest.public_id == body.request_id)
    ).scalar_one_or_none()
    # D-11: 제출 시각 ≤ 마감 시각이면 마감(CLOSING) 후 승인돼도 전달
    open_ok = (
        lr is not None
        and lr.status in ("PUBLISHED", "CLOSING")
        and lr.deleted_at is None
        and lr.expires_at is not None
        and now <= lr.expires_at
    )
    if not open_ok:
        raise AppError("REQUEST_CLOSED")

    stamp = db.execute(
        select(Stamp).where(Stamp.public_id == body.stamp_id, Stamp.is_active.is_(True))
    ).scalar_one_or_none()
    if stamp is None:
        raise AppError("STAMP_REQUIRED")

    if not validate_audio_key(body.audio_key, "letters", user.id):
        raise AppError("CONTENT_UNAVAILABLE", "업로드 키가 유효하지 않습니다.", status=400)
    try:
        storage.verify_uploaded_audio(body.audio_key, "audio/mp4", None)
    except ValueError as exc:
        raise AppError("CONTENT_UNAVAILABLE", str(exc), status=400) from exc
    except RuntimeError as exc:
        raise AppError("SERVER_ERROR", "음성 저장소를 확인할 수 없습니다.", status=503) from exc

    letter = Letter(
        sender_id=user.id,
        request_id=lr.id,
        stamp_id=stamp.id,
        audio_key=body.audio_key,
        duration_sec=body.duration_sec,
        status="REVIEWING",
        submitted_at=now,
    )
    db.add(letter)
    db.flush()
    # 음성 검수: STT 등록(개발자 1 STT Worker가 완료 후 검수 큐 VOICE 등록)
    stt.enqueue(db, "LETTER", letter.id)
    db.commit()
    db.refresh(letter)
    return responses.ok(_sent_letter(db, letter, lr.title))


# ---------------- Day 3: 우체통 ----------------
def _mailbox_item(db: Session, m: Mailbox, letter: Letter, request_title: str) -> dict:
    bookmarked = db.execute(
        select(LetterBookmark.id).where(
            LetterBookmark.user_id == m.recipient_id,
            LetterBookmark.letter_id == letter.id,
            LetterBookmark.direction == "RECEIVED",
        )
    ).first() is not None
    return {
        "id": str(letter.public_id),
        "requestTitle": request_title,
        "stampImageUrl": _stamp_url(db, letter.stamp_id),
        "isRead": m.status == "READ",
        "receivedAt": _iso(m.created_at),
        "expiresAt": _iso(m.expires_at),
        "bookmarked": bookmarked,
        "reaction": _my_reaction(db, m.recipient_id, letter.id),
    }


@router.get("/mailbox")
def get_mailbox(
    cursor: Optional[str] = Query(default=None),
    limit: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    lim = clamp_limit(limit)
    unread_count = db.execute(
        select(func.count(Mailbox.id)).where(
            Mailbox.recipient_id == user.id,
            Mailbox.status == "UNREAD",
            Mailbox.deleted_at.is_(None),
        )
    ).scalar_one()

    after = decode_cursor(cursor)
    stmt = (
        select(Mailbox)
        .where(
            Mailbox.recipient_id == user.id,
            Mailbox.status.in_(("UNREAD", "READ")),
            Mailbox.deleted_at.is_(None),
        )
        .order_by(Mailbox.id.desc())
        .limit(lim + 1)
    )
    if after is not None:
        stmt = stmt.where(Mailbox.id < after)
    rows = db.execute(stmt).scalars().all()
    items, next_id = take_page(rows, lim)

    cards = []
    for m in items:
        letter = db.get(Letter, m.letter_id)
        if letter is None:
            continue
        req = db.get(LetterRequest, letter.request_id)
        cards.append(_mailbox_item(db, m, letter, req.title if req else ""))

    next_cursor = encode_cursor(next_id) if next_id is not None else None
    return responses.page(cards, next_cursor, extra={"unreadCount": unread_count})


# ---------------- Day 3: 열람·재생 ----------------
def _recipient_mailbox(db: Session, user_id: int, letter: Letter) -> Optional[Mailbox]:
    return db.execute(
        select(Mailbox).where(
            Mailbox.recipient_id == user_id,
            Mailbox.letter_id == letter.id,
            Mailbox.deleted_at.is_(None),
        )
    ).scalar_one_or_none()


def _letter_by_public(db: Session, public_id: UUID) -> Optional[Letter]:
    return db.execute(
        select(Letter).where(Letter.public_id == public_id)
    ).scalar_one_or_none()


@router.post("/letters/{letter_id}/open")
def open_letter(
    letter_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)
    letter = _letter_by_public(db, letter_id)
    if letter is None:
        raise AppError("CONTENT_UNAVAILABLE", "더 이상 들을 수 없는 편지예요")
    m = _recipient_mailbox(db, user.id, letter)
    if m is None:
        raise AppError("CONTENT_UNAVAILABLE", "더 이상 들을 수 없는 편지예요")
    if m.status in ("BURNED", "EXPIRED"):
        raise AppError("LETTER_EXPIRED")

    if m.status == "UNREAD":
        ttl_h = settings_svc.get_int(db, "opened_letter_ttl_hours", 24)
        m.status = "READ"
        m.opened_at = now
        m.expires_at = now + timedelta(hours=ttl_h)
        db.commit()
        db.refresh(m)
    else:  # 이미 READ
        if m.expires_at is not None and now > m.expires_at:
            raise AppError("LETTER_EXPIRED")

    ttl = _stream_ttl(letter)
    stream_expires = now + timedelta(seconds=ttl)
    return responses.ok({
        "streamUrl": storage.presigned_get(letter.audio_key, ttl),
        "streamUrlExpiresAt": _iso(stream_expires),
        "openedAt": _iso(m.opened_at),
        "mailboxExpiresAt": _iso(m.expires_at),
    })


@router.get("/letters/{letter_id}/stream-url")
def get_letter_stream_url(
    letter_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)
    letter = _letter_by_public(db, letter_id)
    if letter is None:
        raise AppError("LETTER_EXPIRED")
    m = _recipient_mailbox(db, user.id, letter)
    if m is None or m.status in ("BURNED", "EXPIRED"):
        raise AppError("LETTER_EXPIRED")
    if m.expires_at is not None and now > m.expires_at:
        raise AppError("LETTER_EXPIRED")

    ttl = _stream_ttl(letter)
    return responses.ok({
        "streamUrl": storage.presigned_get(letter.audio_key, ttl),
        "expiresAt": _iso(now + timedelta(seconds=ttl)),
    })


# ---------------- Day 3: 편지 응원 반응 ----------------
@router.put("/letters/{letter_id}/reactions", status_code=204)
def set_letter_reaction(
    letter_id: UUID,
    body: LetterReactionBody,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    letter = _letter_by_public(db, letter_id)
    if letter is None or letter.status in ("WITHDRAWN", "REJECTED"):
        raise AppError("CONTENT_UNAVAILABLE", "더 이상 들을 수 없는 편지예요")
    m = _recipient_mailbox(db, user.id, letter)
    if m is None or m.status in ("BURNED", "EXPIRED"):
        raise AppError("CONTENT_UNAVAILABLE", "더 이상 들을 수 없는 편지예요")
    if not reference.is_reaction_code(body.reaction_type):
        raise AppError("SERVER_ERROR", "알 수 없는 반응이에요", status=400)

    existing = db.execute(
        select(Reaction).where(
            Reaction.user_id == user.id,
            Reaction.target_type == "LETTER",
            Reaction.target_id == letter.id,
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(Reaction(user_id=user.id, target_type="LETTER",
                        target_id=letter.id, reaction_type=body.reaction_type))
    else:
        existing.reaction_type = body.reaction_type
    db.commit()
    return Response(status_code=204)


@router.delete("/letters/{letter_id}/reactions", status_code=204)
def cancel_letter_reaction(
    letter_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    letter = _letter_by_public(db, letter_id)
    if letter is not None:
        existing = db.execute(
            select(Reaction).where(
                Reaction.user_id == user.id,
                Reaction.target_type == "LETTER",
                Reaction.target_id == letter.id,
            )
        ).scalar_one_or_none()
        if existing is not None:
            db.delete(existing)
            db.commit()
    return Response(status_code=204)
