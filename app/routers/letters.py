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
from app.core.timeutil import kst_day_start, kst_next_day_start
from app.core.security import get_current_user, require_onboarded_user
from app.database import get_db
from app.models import (
    Letter, LetterBookmark, LetterRequest, Mailbox, Reaction, Report, Stamp, User,
)
from app.schemas.letter import (
    LetterBookmarkBody, LetterCreateRequest, LetterReactionBody, LetterUploadUrlRequest,
)
from app.services import jobs, notifications, reference, settings as settings_svc, storage, stt
from app.services import voices as voices_svc
from app.services.sanctions import check_sanction
from app.services.storage import validate_audio_key, validate_upload_metadata

router = APIRouter(
    prefix="/api/v1",
    tags=["letters"],
    dependencies=[Depends(require_onboarded_user)],  # 온보딩 전 토큰 차단
)

_IMAGE_TTL = 86400  # D-16: 우표 서명 주소 유효시간 24시간(앱을 오래 켜둬도 안 깨지게)
_STREAM_BUFFER_SEC = 300  # 음성 길이 + 5분
_SENT_KEEP = 30           # E-2 보낸 편지 보관 개수


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def _stamp_url(db: Session, stamp_id: int) -> Optional[str]:
    s = db.get(Stamp, stamp_id)
    return storage.presigned_get(s.image_key, _IMAGE_TTL) if s is not None else None


def _stamp_payload(db: Session, stamp_id: int) -> dict:
    """Expose the same public stamp ID returned by GET /stamps."""
    stamp = db.get(Stamp, stamp_id)
    return {
        "stampId": str(stamp.public_id) if stamp is not None else None,
        "stampImageUrl": storage.presigned_get(stamp.image_key, _IMAGE_TTL) if stamp is not None else None,
    }


def _nickname(db: Session, user_id: Optional[int]) -> Optional[str]:
    if user_id is None:
        return None
    u = db.get(User, user_id)
    return u.nickname if u is not None else None


def _my_reaction(db: Session, user_id: int, letter_id: int) -> Optional[str]:
    r = db.execute(
        select(Reaction).where(
            Reaction.user_id == user_id,
            Reaction.target_type == "LETTER",
            Reaction.target_id == letter_id,
        )
    ).scalar_one_or_none()
    return r.reaction_type if r is not None else None


def _reaction_row(db: Session, user_id: Optional[int], letter_id: int) -> Optional[Reaction]:
    """대상 사용자가 편지에 보낸 반응 행(코드 + 받은 시각)."""
    if user_id is None:
        return None
    return db.execute(
        select(Reaction).where(
            Reaction.user_id == user_id,
            Reaction.target_type == "LETTER",
            Reaction.target_id == letter_id,
        )
    ).scalar_one_or_none()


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
    start_of_day = kst_day_start()
    sent_today = db.execute(
        select(func.count(Letter.id)).where(
            Letter.sender_id == user.id,
            Letter.created_at >= start_of_day,
        )
    ).scalar_one()
    if sent_today >= limit:
        retry_at = kst_next_day_start()
        raise AppError("LETTER_DAILY_LIMIT", details={"retryAt": retry_at.isoformat()})

    key = storage.build_object_key("letters", user.id)
    result = storage.presigned_put(key, body.content_type)
    return responses.ok(result)


# ---------------- Day 3: 편지 제출 ----------------
def _sent_letter(db: Session, letter: Letter, req: Optional[LetterRequest]) -> dict:
    # D-15: 보낸 편지의 반응 = 받은 사람(요청 작성자)이 보낸 응원. 읽음 정보는 제공하지 않음.
    recipient_id = req.requester_id if req is not None else None
    reaction_row = _reaction_row(db, recipient_id, letter.id)
    bookmarked = db.execute(
        select(LetterBookmark.id).where(
            LetterBookmark.user_id == letter.sender_id,
            LetterBookmark.letter_id == letter.id,
            LetterBookmark.direction == "SENT",
        )
    ).first() is not None
    return {
        "id": str(letter.public_id),
        "requestTitle": req.title if req is not None else "",
        "status": letter.status,
        **_stamp_payload(db, letter.stamp_id),
        "reaction": reaction_row.reaction_type if reaction_row is not None else None,  # B-9
        "reactedAt": _iso(reaction_row.created_at) if reaction_row is not None else None,  # B-9
        "rejectReasonCode": letter.reject_reason_code,  # B-9 (status=REJECTED일 때)
        "bookmarked": bookmarked,                       # B-9
        "submittedAt": _iso(letter.submitted_at),
        "deliveredAt": _iso(letter.delivered_at),
    }


def _prune_sent_letters(db: Session, sender_id: int) -> None:
    """E-2: 발신자 보낸 편지는 최근 30개만 목록 보관. 초과분은 오래된 것부터 내림(soft).
    북마크(SENT)한 편지는 삭제하지 않고 목록에서만 내려 북마크로 남긴다."""
    active = db.execute(
        select(Letter)
        .where(Letter.sender_id == sender_id, Letter.sender_pruned_at.is_(None))
        .order_by(Letter.id.desc())
    ).scalars().all()
    if len(active) <= _SENT_KEEP:
        return
    now = datetime.now(timezone.utc)
    for letter in active[_SENT_KEEP:]:
        letter.sender_pruned_at = now


@router.post("/letters", status_code=201)
def create_letter(
    body: LetterCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)

    # D-4 제출 시점 재확인 ③ 제재 (업로드 주소 발급 때와 두 번 확인)
    check_sanction(db, user)

    # 요청 행을 잠가 동시 제출에도 정원이 넘지 않게 한다(E-1)
    lr = db.execute(
        select(LetterRequest)
        .where(LetterRequest.public_id == body.request_id)
        .with_for_update()
    ).scalar_one_or_none()
    # D-11: 제출 시각 ≤ 마감 시각이면 마감(CLOSING) 후 승인돼도 전달. COMPLETED/EXPIRED는 마감.
    open_ok = (
        lr is not None
        and lr.status in ("PUBLISHED", "CLOSING")
        and lr.deleted_at is None
        and lr.expires_at is not None
        and now <= lr.expires_at
    )
    if not open_ok:
        raise AppError("REQUEST_CLOSED")

    # D-4 제출 시점 재확인 ① 답장 정원(전달 완료 + 검수 대기 < 정원)
    reply_max = settings_svc.get_int(db, "letter_reply_max", 3)
    reviewing = db.execute(
        select(func.count(Letter.id)).where(
            Letter.request_id == lr.id, Letter.status == "REVIEWING"
        )
    ).scalar_one()
    if (lr.letter_count or 0) + reviewing >= reply_max:
        raise AppError("REQUEST_CLOSED", "이미 답장이 다 모인 요청이에요")

    # D-4 제출 시점 재확인 ② 하루 편지 보내기 한도
    daily_limit = settings_svc.get_int(db, "daily_letter_limit", 10)
    start_of_day = kst_day_start()
    sent_today = db.execute(
        select(func.count(Letter.id)).where(
            Letter.sender_id == user.id,
            Letter.created_at >= start_of_day,
        )
    ).scalar_one()
    if sent_today >= daily_limit:
        retry_at = kst_next_day_start()
        raise AppError("LETTER_DAILY_LIMIT", details={"retryAt": retry_at.isoformat()})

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
    # E-2 보낸 편지 30개 보관 유지
    _prune_sent_letters(db, user.id)
    db.commit()
    db.refresh(letter)
    return responses.ok(_sent_letter(db, letter, lr))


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
        "senderNickname": _nickname(db, letter.sender_id),  # B-7
        **_stamp_payload(db, letter.stamp_id),
        "isRead": m.status == "READ",
        "receivedAt": _iso(m.created_at),
        "openedAt": _iso(m.opened_at),                       # B-7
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
    # 내가 신고한 편지는 우체통에서 즉시 숨김(신고자에게만, D-13 정신)
    reported = select(Report.target_id).where(
        Report.reporter_id == user.id, Report.target_type == "LETTER"
    )
    unread_count = db.execute(
        select(func.count(Mailbox.id)).where(
            Mailbox.recipient_id == user.id,
            Mailbox.status == "UNREAD",
            Mailbox.deleted_at.is_(None),
            Mailbox.letter_id.notin_(reported),
        )
    ).scalar_one()

    after = decode_cursor(cursor)
    stmt = (
        select(Mailbox)
        .where(
            Mailbox.recipient_id == user.id,
            Mailbox.status.in_(("UNREAD", "READ")),
            Mailbox.deleted_at.is_(None),
            Mailbox.letter_id.notin_(reported),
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

    req = db.get(LetterRequest, letter.request_id)
    ttl = _stream_ttl(letter)
    stream_expires = now + timedelta(seconds=ttl)
    return responses.ok({
        "streamUrl": storage.presigned_get(letter.audio_key, ttl),
        "streamUrlExpiresAt": _iso(stream_expires),
        "openedAt": _iso(m.opened_at),
        "mailboxExpiresAt": _iso(m.expires_at),
        "requestTitle": req.title if req is not None else "",          # B-8
        "requestContent": req.content if req is not None else "",      # B-8
        "senderNickname": _nickname(db, letter.sender_id),             # B-8
    })


@router.get("/letters/{letter_id}/stream-url")
def get_letter_stream_url(
    letter_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)
    letter = _letter_by_public(db, letter_id)
    if letter is None or letter.status in ("WITHDRAWN", "REJECTED"):
        raise AppError("LETTER_EXPIRED")

    # D-14: 보낸 사람도 자기 편지를 다시 들을 수 있음(보낸 편지 목록·북마크 "나의 목소리").
    if letter.sender_id != user.id:
        m = _recipient_mailbox(db, user.id, letter)
        # 보낸 사람도 받은 사람도 아니면 410 유지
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
        # E-3: 보낸 사람에게 "보낸 편지에 응원이 도착했어요"(최초 1회, 읽음 정보는 제공 안 함)
        if letter.sender_id != user.id:
            notifications.enqueue_push(db, letter.sender_id, "LETTER_REACTED",
                                       {"letterId": str(letter.public_id)})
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


# ---------------- Day 4: 보낸 편지 ----------------
@router.get("/users/me/sent-letters")
def list_sent_letters(
    cursor: Optional[str] = Query(default=None),
    limit: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    lim = clamp_limit(limit)
    after = decode_cursor(cursor)
    stmt = (
        select(Letter)
        .where(
            Letter.sender_id == user.id,
            Letter.sender_pruned_at.is_(None),   # E-2 보관 30개 초과분 제외
        )
        .order_by(Letter.id.desc())
        .limit(lim + 1)
    )
    if after is not None:
        stmt = stmt.where(Letter.id < after)
    rows = db.execute(stmt).scalars().all()
    items, next_id = take_page(rows, lim)

    cards = [
        _sent_letter(db, letter, db.get(LetterRequest, letter.request_id))
        for letter in items
    ]
    next_cursor = encode_cursor(next_id) if next_id is not None else None
    return responses.page(cards, next_cursor)


@router.delete("/users/me/sent-letters/{letter_id}", status_code=204)
def delete_sent_letter(
    letter_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)
    letter = _letter_by_public(db, letter_id)
    if letter is None or letter.sender_id != user.id:
        raise AppError("CONTENT_UNAVAILABLE", "대상을 찾을 수 없어요", status=404)

    letter.status = "WITHDRAWN"
    # 받은 사람 우체통에서 제거
    for m in db.execute(
        select(Mailbox).where(Mailbox.letter_id == letter.id, Mailbox.deleted_at.is_(None))
    ).scalars().all():
        m.status = "EXPIRED"
        m.deleted_at = now
    # 북마크(받은/보낸)에서 제거
    for b in db.execute(
        select(LetterBookmark).where(LetterBookmark.letter_id == letter.id)
    ).scalars().all():
        db.delete(b)
    # 참조 사라짐 → S3 삭제 등록(D-18)
    jobs.enqueue_s3_delete(db, letter.audio_key)
    db.commit()
    return Response(status_code=204)


# ---------------- F-2: 내 음성·STT 전체 삭제 ----------------
@router.delete("/users/me/voices", status_code=204)
def delete_my_voices(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # 내가 올린 모든 편지·낭독 음성과 STT를 내린다(앱은 그때까지 메뉴 숨김).
    voices_svc.purge_user_voices(db, user.id)
    db.commit()
    return Response(status_code=204)


# ---------------- Day 4: 편지 북마크 ----------------
def _bookmark_item(db: Session, b: LetterBookmark, letter: Letter, req: Optional[LetterRequest]) -> dict:
    now = datetime.now(timezone.utc)
    ttl_h = settings_svc.get_int(db, "opened_letter_ttl_hours", 24)
    received_at: Optional[datetime] = None
    disappears = False

    if b.direction == "RECEIVED":
        m = _recipient_mailbox(db, b.user_id, letter)
        received_at = m.created_at if m is not None else None
        # 북마크 해제하면: 열어 본 지 24시간이 지난 편지는 바로 사라짐(B-10)
        if m is not None and m.opened_at is not None:
            disappears = (m.opened_at + timedelta(hours=ttl_h)) <= now
    else:  # SENT
        received_at = letter.submitted_at
        # 보관 30개에서 이미 밀려난 편지는 북마크 해제 시 사라짐(B-10)
        disappears = letter.sender_pruned_at is not None

    return {
        "id": str(letter.public_id),
        "direction": b.direction,
        "requestTitle": req.title if req is not None else "",
        **_stamp_payload(db, letter.stamp_id),
        "bookmarkedAt": _iso(b.created_at),
        "receivedAt": _iso(received_at),      # B-10 정렬용
        "disappearsOnRemove": disappears,     # B-10
    }


@router.get("/users/me/bookmarks")
def list_bookmarks(
    cursor: Optional[str] = Query(default=None),
    limit: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    lim = clamp_limit(limit)
    after = decode_cursor(cursor)
    stmt = (
        select(LetterBookmark)
        .where(LetterBookmark.user_id == user.id)
        .order_by(LetterBookmark.id.desc())
        .limit(lim + 1)
    )
    if after is not None:
        stmt = stmt.where(LetterBookmark.id < after)
    rows = db.execute(stmt).scalars().all()
    items, next_id = take_page(rows, lim)

    cards = []
    for b in items:
        letter = db.get(Letter, b.letter_id)
        if letter is None:
            continue
        req = db.get(LetterRequest, letter.request_id)
        cards.append(_bookmark_item(db, b, letter, req))
    next_cursor = encode_cursor(next_id) if next_id is not None else None
    return responses.page(cards, next_cursor)


def _bookmark_direction(db: Session, user_id: int, letter: Letter) -> Optional[str]:
    if letter.sender_id == user_id:
        return "SENT"
    m = db.execute(
        select(Mailbox).where(
            Mailbox.recipient_id == user_id,
            Mailbox.letter_id == letter.id,
            Mailbox.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if m is not None and m.status not in ("BURNED", "EXPIRED"):
        return "RECEIVED"
    return None


@router.put("/letters/{letter_id}/bookmark")
def add_bookmark(
    letter_id: UUID,
    body: Optional[LetterBookmarkBody] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    letter = _letter_by_public(db, letter_id)
    if letter is None or letter.status in ("WITHDRAWN", "REJECTED"):
        raise AppError("CONTENT_UNAVAILABLE", "더 이상 들을 수 없는 편지예요")
    direction = _bookmark_direction(db, user.id, letter)
    if direction is None:
        raise AppError("CONTENT_UNAVAILABLE", "더 이상 들을 수 없는 편지예요")
    req = db.get(LetterRequest, letter.request_id)

    existing = db.execute(
        select(LetterBookmark).where(
            LetterBookmark.user_id == user.id, LetterBookmark.letter_id == letter.id
        )
    ).scalar_one_or_none()
    if existing is not None:
        return responses.ok(_bookmark_item(db, existing, letter, req))  # 멱등

    max_bm = settings_svc.get_int(db, "letter_bookmark_max", 30)
    total = db.execute(
        select(func.count(LetterBookmark.id)).where(LetterBookmark.user_id == user.id)
    ).scalar_one()
    if total >= max_bm:
        oldest = db.execute(
            select(LetterBookmark)
            .where(LetterBookmark.user_id == user.id)
            .order_by(LetterBookmark.created_at.asc(), LetterBookmark.id.asc())
            .limit(1)
        ).scalar_one_or_none()
        replace = bool(body.replace_oldest) if body is not None else False
        if not replace:
            o_letter = db.get(Letter, oldest.letter_id) if oldest is not None else None
            o_req = db.get(LetterRequest, o_letter.request_id) if o_letter is not None else None
            raise AppError("BOOKMARK_FULL", details={"oldestBookmark": {
                "id": str(o_letter.public_id) if o_letter is not None else None,
                "requestTitle": o_req.title if o_req is not None else "",
                "direction": oldest.direction if oldest is not None else None,
            }})
        if oldest is not None:
            db.delete(oldest)

    bm = LetterBookmark(user_id=user.id, letter_id=letter.id, direction=direction)
    db.add(bm)
    # D-17: 받은 편지를 북마크하면 24시간 소멸 대상에서 제외 → expiresAt=null
    if direction == "RECEIVED":
        m = _recipient_mailbox(db, user.id, letter)
        if m is not None:
            m.expires_at = None
    db.commit()
    db.refresh(bm)
    return responses.ok(_bookmark_item(db, bm, letter, req))


@router.delete("/letters/{letter_id}/bookmark", status_code=204)
def remove_bookmark(
    letter_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)
    letter = _letter_by_public(db, letter_id)
    if letter is not None:
        bm = db.execute(
            select(LetterBookmark).where(
                LetterBookmark.user_id == user.id, LetterBookmark.letter_id == letter.id
            )
        ).scalar_one_or_none()
        if bm is not None:
            direction = bm.direction
            db.delete(bm)
            # D-17: 받은 편지는 해제 시 24시간 타이머 복원. 이미 지났으면 즉시 소멸.
            if direction == "RECEIVED":
                m = _recipient_mailbox(db, user.id, letter)
                if m is not None and m.status == "READ" and m.opened_at is not None:
                    ttl_h = settings_svc.get_int(db, "opened_letter_ttl_hours", 24)
                    expires_at = m.opened_at + timedelta(hours=ttl_h)
                    if expires_at <= now:
                        m.status = "EXPIRED"
                        m.deleted_at = now
                    else:
                        m.expires_at = expires_at
            db.commit()
    return Response(status_code=204)
