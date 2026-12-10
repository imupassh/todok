"""Passage catalog, reading upload submission, and shared notification APIs."""

from datetime import datetime, time, timedelta, timezone
from math import ceil
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import ApiError, success
from app.database import get_db
from app.dependencies import get_current_user
from app.core.security import require_onboarded_user
from app.models import Notification, NotificationSettings, Passage, PushToken, Reading, Reaction, Report, ReviewQueue, Sanction, SttJob, User
from app.core.pagination import clamp_limit, decode_cursor, decode_feed_cursor, encode_cursor, encode_feed_cursor
from app.core.timeutil import kst_day_start, kst_next_day_start
from app.services import reference
from app.services.sanctions import check_sanction
from app.services.stt import register_stt_job
from app.services import notifications, passages as passages_svc, settings as settings_svc, storage
from app.services.readings import archive_previous_published_readings
from app.services.storage import (
    build_object_key,
    validate_audio_key,
    validate_upload_metadata, verify_uploaded_audio,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["readings"],
    dependencies=[Depends(require_onboarded_user)],  # 온보딩 전 토큰 차단
)
_MOOD_LABELS = {"COURAGE": "용기", "HOPE": "희망", "CALM": "평온"}


def _parse_difficulties(value: str | None) -> tuple[str, ...]:
    if value is None or not value.strip():
        return ()
    values = tuple(dict.fromkeys(item.strip().upper() for item in value.split(",") if item.strip()))
    if not values or any(item not in passages_svc.PASSAGE_DIFFICULTIES for item in values):
        raise ApiError("INVALID_FORMAT", "difficulty 값은 EASY, NORMAL, HARD 중에서 선택해 주세요.", status=400)
    return values


def _setting_int(db: Session, key: str, default: int) -> int:
    from app.models import Setting
    row = db.get(Setting, key)
    return int(row.value) if row else default


def _source_available():
    return Passage.source.is_not(None) & (func.length(func.trim(Passage.source)) > 0)


def _passage_payload(p: Passage, chars_per_sec: int, already_uploaded: bool = False) -> dict:
    count = passages_svc.char_count(p.text)
    return {
        "id": p.id,
        "title": p.title,
        "text": p.text,
        "category": p.category,
        "mood": p.mood,
        "difficulty": p.difficulty,
        "summary": p.summary,
        "coverImageUrl": p.cover_image_url,
        "alreadyUploaded": already_uploaded,
        "source": p.source,
        "charCount": count,
        "estimatedSec": max(1, ceil(count / chars_per_sec)),
        "maxRecordSec": p.max_record_sec or passages_svc.compute_max_record_sec(db, p.text),
    }


@router.get("/meta/filters")
def get_filters(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    categories = db.query(Passage.category).filter(
        Passage.is_active.is_(True), _source_available()
    ).distinct().order_by(Passage.category).all()
    moods = db.query(Passage.mood).filter(
        Passage.is_active.is_(True), _source_available(), Passage.mood.is_not(None)
    ).distinct().order_by(Passage.mood).all()
    return success({
        "categories": [{"code": value, "label": value} for (value,) in categories],
        "moods": [{"code": value, "label": _MOOD_LABELS.get(value, value)} for (value,) in moods],
        "difficulties": [{"code": value, "label": value} for value in passages_svc.PASSAGE_DIFFICULTIES],
    })


@router.get("/passages")
def list_passages(
    category: str | None = None,
    mood: str | None = None,
    difficulty: str | None = Query(default=None, description="쉼표로 구분한 난이도 코드"),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Passage).filter(Passage.is_active.is_(True), _source_available())
    if category:
        query = query.filter(Passage.category == category)
    if mood:
        query = query.filter(Passage.mood == mood)
    difficulties = _parse_difficulties(difficulty)
    if difficulties:
        query = query.filter(Passage.difficulty.in_(difficulties))
    after = decode_cursor(cursor)
    if after is not None:
        query = query.filter(Passage.id > after)
    rows = query.order_by(Passage.id).limit(limit + 1).all()
    more = len(rows) > limit
    rows = rows[:limit]
    uploaded_ids = set()
    if rows:
        uploaded_ids = set(db.query(Reading.passage_id).filter(
            Reading.user_id == user.id,
            Reading.passage_id.in_([row.id for row in rows]),
            Reading.status.in_(("REVIEWING", "PUBLISHED")),
            Reading.deleted_at.is_(None),
        ).all())
        uploaded_ids = {row[0] for row in uploaded_ids}
    chars_per_sec = max(1, settings_svc.get_int(db, "reading_chars_per_sec", 3))
    return success({
        "items": [_passage_payload(row, chars_per_sec, row.id in uploaded_ids) for row in rows],
        "meta": {"nextCursor": encode_cursor(rows[-1].id) if more and rows else None},
    })


class UploadUrlBody(BaseModel):
    passageId: int = Field(gt=0)
    durationSec: int = Field(gt=0)
    contentType: str = "audio/mp4"
    fileSize: int | None = Field(default=None, gt=0)


@router.post("/readings/upload-url")
def create_reading_upload_url(
    body: UploadUrlBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_sanction(db, user)
    passage = db.query(Passage).filter(
        Passage.id == body.passageId, Passage.is_active.is_(True), _source_available()
    ).first()
    if not passage:
        raise ApiError("CONTENT_UNAVAILABLE", "낭독 문장을 찾을 수 없습니다.", status=404)
    max_duration = passage.max_record_sec or passages_svc.compute_max_record_sec(db, passage.text)
    if body.durationSec > max_duration:
        raise ApiError("RECORDING_TOO_LONG", details={"limitSec": max_duration})
    try:
        validate_upload_metadata(body.contentType, body.fileSize)
    except ValueError as exc:
        raise ApiError("CONTENT_UNAVAILABLE", str(exc), status=400) from exc

    start = kst_day_start()
    count = db.query(func.count(Reading.id)).filter(
        Reading.user_id == user.id, Reading.created_at >= start, Reading.deleted_at.is_(None)
    ).scalar() or 0
    quota = _setting_int(db, "daily_upload_limit", 5)
    if count >= quota:
        retry = kst_next_day_start()
        raise ApiError("UPLOAD_DAILY_LIMIT", details={"retryAt": retry.isoformat()})

    key = build_object_key("readings", user.id)
    try:
        signed = storage.presigned_put(key, body.contentType)
    except RuntimeError as exc:
        raise ApiError("SERVER_ERROR", str(exc), status=503) from exc
    return success(signed)


class ReadingBody(BaseModel):
    passageId: int = Field(gt=0)
    audioKey: str
    durationSec: int = Field(gt=0)
    contentType: str = "audio/mp4"
    fileSize: int | None = Field(default=None, gt=0)


@router.post("/readings", status_code=201)
def submit_reading(
    body: ReadingBody,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_sanction(db, user)
    passage = db.query(Passage).filter(
        Passage.id == body.passageId, Passage.is_active.is_(True), _source_available()
    ).first()
    if not passage:
        raise ApiError("CONTENT_UNAVAILABLE", "낭독 문장을 찾을 수 없습니다.", status=404)
    max_duration = passage.max_record_sec or passages_svc.compute_max_record_sec(db, passage.text)
    if body.durationSec > max_duration:
        raise ApiError("RECORDING_TOO_LONG", details={"limitSec": max_duration})
    if not validate_audio_key(body.audioKey, "readings", user.id):
        raise ApiError("CONTENT_UNAVAILABLE", "업로드 키가 유효하지 않습니다.", status=400)
    try:
        validate_upload_metadata(body.contentType, body.fileSize)
        verify_uploaded_audio(body.audioKey, body.contentType, body.fileSize)
    except ValueError as exc:
        raise ApiError("CONTENT_UNAVAILABLE", str(exc), status=400) from exc
    except RuntimeError as exc:
        raise ApiError("SERVER_ERROR", "음성 저장소를 확인할 수 없습니다.", status=503) from exc
    except Exception as exc:
        raise ApiError("SERVER_ERROR", "음성 저장소를 확인할 수 없습니다.", status=503) from exc

    quota = _setting_int(db, "daily_upload_limit", 5)
    today_start = kst_day_start()
    count = db.query(func.count(Reading.id)).filter(
        Reading.user_id == user.id, Reading.created_at >= today_start, Reading.deleted_at.is_(None)
    ).scalar() or 0
    if count >= quota:
        retry = kst_next_day_start()
        raise ApiError("UPLOAD_DAILY_LIMIT", details={"retryAt": retry.isoformat()})
    duplicate_pending = db.query(Reading.id).filter(
        Reading.user_id == user.id, Reading.passage_id == passage.id,
        Reading.status == "REVIEWING", Reading.deleted_at.is_(None),
    ).first()
    if duplicate_pending:
        raise ApiError("CONTENT_UNAVAILABLE", "같은 문장은 검수 중이에요.", status=409)

    reading = Reading(
        user_id=user.id, passage_id=passage.id, audio_key=body.audioKey,
        duration_sec=body.durationSec, status="REVIEWING",
    )
    db.add(reading)
    db.flush()
    register_stt_job(db, "READING", reading.id)
    db.commit()
    db.refresh(reading)
    response.status_code = 201
    return success(_reading_payload(reading, passage), status_code=201)


def _reading_payload(reading: Reading, passage: Passage, db: Session | None = None,
                     include_received_reactions: bool = False) -> dict:
    payload = {
        "id": str(reading.public_id),
        "passageId": passage.id,
        "passageTitle": passage.title,
        "passageText": passage.text,
        "difficulty": passage.difficulty,
        "status": reading.status,
        "durationSec": reading.duration_sec,
        "rejectReasonCode": reading.reject_reason_code,
        "createdAt": reading.created_at.isoformat() if reading.created_at else None,
        "publishedAt": reading.published_at.isoformat() if reading.published_at else None,
    }
    if include_received_reactions and db is not None:
        payload["receivedReactions"] = [row[0] for row in db.query(Reaction.reaction_type).filter(
            Reaction.target_type == "READING", Reaction.target_id == reading.id,
            Reaction.user_id != reading.user_id,
        ).order_by(Reaction.created_at.asc()).all()]
    return payload


def _reading_card(db: Session, reading: Reading, passage: Passage, user_id: int) -> dict:
    author = db.get(User, reading.user_id)
    reaction = db.query(Reaction.reaction_type).filter(
        Reaction.user_id == user_id, Reaction.target_type == "READING", Reaction.target_id == reading.id
    ).scalar()
    return {
        "id": str(reading.public_id),
        "passageId": passage.id,
        "passageTitle": passage.title,
        "passageText": passage.text,
        "difficulty": passage.difficulty,
        "source": passage.source,
        "nickname": (author.nickname or "토독 사용자") if author else "탈퇴한 사용자",
        "avatarCode": author.avatar_code if author else None,
        "durationSec": reading.duration_sec,
        "createdAt": reading.created_at.isoformat() if reading.created_at else None,
        "isMine": reading.user_id == user_id,
        # 낭독 북마크는 Should 범위라 항상 false로 반환(12/4 계획서 11-6 기본안).
        "bookmarked": False,
        "myReaction": reaction,
    }


def _visible_reading(db: Session, public_id: UUID) -> Reading | None:
    return db.query(Reading).filter(
        Reading.public_id == public_id,
        Reading.status == "PUBLISHED",
        Reading.is_hidden.is_(False),
        Reading.deleted_at.is_(None),
    ).first()


def _page_readings(db: Session, query, user_id: int, limit: int, cursor: str | None, avoid_repeat: bool):
    after, last_author = decode_feed_cursor(cursor) if avoid_repeat else (decode_cursor(cursor), None)
    if after is not None:
        query = query.filter(Reading.id < after)
    # Use one raw page as a scan window so cursor advances over exactly the records returned.
    rows = query.order_by(Reading.id.desc()).limit(limit).all()
    if avoid_repeat:
        ordered = []
        remaining = list(rows)
        previous = last_author
        while remaining:
            index = next((i for i, row in enumerate(remaining) if row[0].user_id != previous), 0)
            chosen = remaining.pop(index)
            ordered.append(chosen)
            previous = chosen[0].user_id
        rows = ordered
    next_cursor = None
    if rows:
        boundary = min(row[0].id for row in rows)
        has_next = query.filter(Reading.id < boundary).first() is not None
        if has_next:
            if avoid_repeat:
                next_cursor = encode_feed_cursor(boundary, rows[-1][0].user_id)
            else:
                next_cursor = encode_cursor(boundary)
    return {
        "items": [_reading_card(db, reading, passage, user_id) for reading, passage in rows],
        "meta": {"nextCursor": next_cursor},
    }


@router.get("/readings/feed")
def get_reading_feed(
    category: str | None = None,
    mood: str | None = None,
    difficulty: str | None = Query(default=None, description="쉼표로 구분한 난이도 코드"),
    cursor: str | None = None,
    limit: int = Query(default=20, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    reported = select(Report.id).where(
        Report.reporter_id == user.id,
        Report.target_type == "READING",
        Report.target_id == Reading.id,
    ).exists()
    query = db.query(Reading, Passage).join(Passage).filter(
        Reading.status == "PUBLISHED", Reading.is_hidden.is_(False),
        Reading.deleted_at.is_(None), Passage.is_active.is_(True), _source_available(),
        ~reported,
    )
    if category:
        query = query.filter(Passage.category == category)
    if mood:
        query = query.filter(Passage.mood == mood)
    difficulties = _parse_difficulties(difficulty)
    if difficulties:
        query = query.filter(Passage.difficulty.in_(difficulties))
    return success(_page_readings(db, query, user.id, clamp_limit(limit), cursor, True))


@router.get("/passages/{id}/readings")
def get_passage_readings(
    id: int,
    cursor: str | None = None,
    limit: int = Query(default=20, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    reported = select(Report.id).where(
        Report.reporter_id == user.id,
        Report.target_type == "READING",
        Report.target_id == Reading.id,
    ).exists()
    query = db.query(Reading, Passage).join(Passage).filter(
        Reading.passage_id == id,
        Reading.status == "PUBLISHED", Reading.is_hidden.is_(False),
        Reading.deleted_at.is_(None), Passage.is_active.is_(True), _source_available(),
        ~reported,
    )
    return success(_page_readings(db, query, user.id, clamp_limit(limit), cursor, False))


@router.get("/readings/{id}/stream-url")
def get_reading_stream_url(
    id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    reading = _visible_reading(db, id)
    # Owners can listen to their own content while it is under review or withdrawn.
    if reading is None:
        reading = db.query(Reading).filter(
            Reading.public_id == id, Reading.user_id == user.id,
            Reading.deleted_at.is_(None),
        ).first()
    if reading is None:
        raise ApiError("CONTENT_UNAVAILABLE", status=410)
    ttl = max(1, reading.duration_sec) + 300
    expires = datetime.now(timezone.utc) + timedelta(seconds=ttl)
    return success({"streamUrl": storage.presigned_get(reading.audio_key, ttl), "expiresAt": expires.isoformat()})


class ReadingReactionBody(BaseModel):
    reactionType: str = Field(min_length=1, max_length=20)


@router.put("/readings/{id}/reactions", status_code=204)
def set_reading_reaction(
    id: UUID,
    body: ReadingReactionBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    reading = _visible_reading(db, id)
    if reading is None:
        raise ApiError("CONTENT_UNAVAILABLE", status=410)
    if not reference.is_reaction_code(body.reactionType):
        raise ApiError("CONTENT_UNAVAILABLE", "알 수 없는 반응 코드입니다.", status=400)
    reaction = db.query(Reaction).filter(
        Reaction.user_id == user.id, Reaction.target_type == "READING", Reaction.target_id == reading.id
    ).first()
    if reaction is None:
        db.add(Reaction(user_id=user.id, target_type="READING", target_id=reading.id,
                        reaction_type=body.reactionType))
        # Q5-2: 낭독 작성자에게 "응원이 도착했어요" 발송(최초 1회, 본인→본인 제외)
        if reading.user_id != user.id:
            notifications.enqueue_push(db, reading.user_id, "READING_REACTED",
                                       {"readingId": str(reading.public_id)})
    else:
        reaction.reaction_type = body.reactionType
    db.commit()
    return Response(status_code=204)


@router.delete("/readings/{id}/reactions", status_code=204)
def delete_reading_reaction(
    id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    reading = _visible_reading(db, id)
    if reading is None:
        raise ApiError("CONTENT_UNAVAILABLE", status=410)
    db.query(Reaction).filter(
        Reaction.user_id == user.id, Reaction.target_type == "READING", Reaction.target_id == reading.id
    ).delete(synchronize_session=False)
    db.commit()
    return Response(status_code=204)


def _my_readings(db: Session, user: User, status: str | None, cursor: str | None, limit: int):
    query = db.query(Reading, Passage).join(Passage, Reading.passage_id == Passage.id).filter(
        Reading.user_id == user.id, Reading.deleted_at.is_(None)
    )
    if status:
        query = query.filter(Reading.status == status)
    after = decode_cursor(cursor)
    if after is not None:
        query = query.filter(Reading.id < after)
    rows = query.order_by(Reading.id.desc()).limit(limit + 1).all()
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1][0].id) if more and rows else None
    return {"items": [_reading_payload(reading, passage) for reading, passage in rows],
            "meta": {"nextCursor": next_cursor}}


@router.get("/users/me/readings")
def get_my_readings(
    status: str | None = None,
    cursor: str | None = None,
    limit: int = Query(default=20, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return success(_my_readings(db, user, status, cursor, clamp_limit(limit)))


@router.get("/users/me/readings/{id}")
def get_my_reading(id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.query(Reading, Passage).join(Passage, Reading.passage_id == Passage.id).filter(
        Reading.public_id == id, Reading.user_id == user.id, Reading.deleted_at.is_(None)
    ).first()
    if row is None:
        raise ApiError("CONTENT_UNAVAILABLE", status=410)
    return success(_reading_payload(*row, db=db, include_received_reactions=True))


@router.post("/users/me/readings/{id}/withdraw")
def withdraw_reading(id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    reading = db.query(Reading).filter(
        Reading.public_id == id, Reading.user_id == user.id, Reading.deleted_at.is_(None)
    ).first()
    if reading is None:
        raise ApiError("CONTENT_UNAVAILABLE", status=410)
    reading.status = "WITHDRAWN"
    db.commit()
    db.refresh(reading)
    passage = db.get(Passage, reading.passage_id)
    return success(_reading_payload(reading, passage))


@router.post("/users/me/readings/{id}/republish")
def republish_reading(id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    reading = db.query(Reading).filter(
        Reading.public_id == id, Reading.user_id == user.id, Reading.deleted_at.is_(None)
    ).with_for_update().first()
    if reading is None:
        raise ApiError("CONTENT_UNAVAILABLE", "낭독을 찾을 수 없습니다.", status=404)
    # Moderation withdrawals set is_hidden; only the owner's voluntary withdrawal can be republished.
    if reading.status != "WITHDRAWN" or reading.is_hidden:
        raise ApiError("CONTENT_UNAVAILABLE", "자진 비공개한 낭독만 다시 공개할 수 있습니다.", status=409)
    archive_previous_published_readings(db, reading)
    reading.status = "PUBLISHED"
    reading.is_hidden = False
    reading.reject_reason_code = None
    reading.published_at = datetime.now(timezone.utc)
    notifications.enqueue_push(db, user.id, "READING_PUBLISHED", {"readingId": str(reading.public_id)})
    db.commit()
    db.refresh(reading)
    return success(_reading_payload(reading, db.get(Passage, reading.passage_id)))


@router.delete("/users/me/readings/{id}", status_code=204)
def delete_my_reading(id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    reading = db.query(Reading).filter(
        Reading.public_id == id, Reading.user_id == user.id
    ).with_for_update().first()
    if reading is None:
        raise ApiError("CONTENT_UNAVAILABLE", status=410)
    db.query(ReviewQueue).filter(ReviewQueue.target_type == "READING", ReviewQueue.target_id == reading.id).delete(synchronize_session=False)
    db.query(SttJob).filter(SttJob.target_type == "READING", SttJob.target_id == reading.id).delete(synchronize_session=False)
    db.query(Reaction).filter(Reaction.target_type == "READING", Reaction.target_id == reading.id).delete(synchronize_session=False)
    report_ids = [row[0] for row in db.query(Report.id).filter(
        Report.target_type == "READING", Report.target_id == reading.id
    ).all()]
    if report_ids:
        db.query(Sanction).filter(Sanction.report_id.in_(report_ids)).update(
            {Sanction.report_id: None}, synchronize_session=False
        )
        db.query(Report).filter(Report.id.in_(report_ids)).delete(synchronize_session=False)
    from app.services.job_queue import enqueue_s3_delete
    enqueue_s3_delete(db, reading.audio_key)
    db.delete(reading)
    db.commit()
    return Response(status_code=204)


class NotificationSettingsBody(BaseModel):
    reactionEnabled: bool | None = None
    letterEnabled: bool | None = None
    noticeEnabled: bool | None = None


def _notification_payload(row: NotificationSettings) -> dict:
    return {
        "reactionEnabled": row.reaction_enabled,
        "letterEnabled": row.letter_enabled,
        "noticeEnabled": row.notice_enabled,
    }


@router.get("/users/me/notification-settings")
def get_notification_settings(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(NotificationSettings, user.id)
    if row is None:
        row = NotificationSettings(user_id=user.id)
        db.add(row)
        db.commit()
        db.refresh(row)
    return success(_notification_payload(row))


@router.patch("/users/me/notification-settings")
def update_notification_settings(body: NotificationSettingsBody, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(NotificationSettings, user.id)
    if row is None:
        row = NotificationSettings(user_id=user.id)
        db.add(row)
    for request_name, column_name in (
        ("reactionEnabled", "reaction_enabled"),
        ("letterEnabled", "letter_enabled"),
        ("noticeEnabled", "notice_enabled"),
    ):
        value = getattr(body, request_name)
        if value is not None:
            setattr(row, column_name, value)
    db.commit()
    db.refresh(row)
    return success(_notification_payload(row))


class PushTokenBody(BaseModel):
    token: str = Field(min_length=1, max_length=255)
    platform: str = "ANDROID"
    deviceId: str = Field(min_length=1, max_length=100)


@router.put("/users/me/push-token", status_code=204)
def register_push_token(body: PushTokenBody, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.platform != "ANDROID":
        raise ApiError("CONTENT_UNAVAILABLE", "지원하지 않는 플랫폼입니다.", status=400)
    row = db.query(PushToken).filter(PushToken.token == body.token).first()
    if row is None:
        row = PushToken(user_id=user.id, token=body.token, platform=body.platform,
                        device_id=body.deviceId, last_seen_at=datetime.now(timezone.utc))
        db.add(row)
    else:
        row.user_id = user.id
        row.platform = body.platform
        row.device_id = body.deviceId
        row.is_active = True
        row.last_seen_at = datetime.now(timezone.utc)
    db.commit()
    return Response(status_code=204)


@router.delete("/users/me/push-token", status_code=204)
def delete_push_token(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.query(PushToken).filter(PushToken.user_id == user.id, PushToken.is_active.is_(True)).update(
        {PushToken.is_active: False, PushToken.last_seen_at: datetime.now(timezone.utc)}, synchronize_session=False
    )
    db.commit()
    return Response(status_code=204)
