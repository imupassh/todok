"""Passage catalog, reading upload submission, and shared notification APIs."""

from datetime import datetime, time, timedelta, timezone
from math import ceil

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api import ApiError, success
from app.database import get_db
from app.dependencies import get_current_user
from app.models import NotificationSettings, Passage, PushToken, Reading, User
from app.services.sanctions import check_sanction
from app.services.stt import register_stt_job
from app.services import passages as passages_svc, settings as settings_svc, storage
from app.services.storage import (
    build_object_key,
    validate_audio_key,
    validate_upload_metadata, verify_uploaded_audio,
)

router = APIRouter(prefix="/api/v1", tags=["readings"])
_CATEGORY_LABELS = {"ENCOURAGEMENT": "응원", "MINDFULNESS": "마음 돌봄"}
_MOOD_LABELS = {"COURAGE": "용기", "HOPE": "희망", "CALM": "평온"}


def _setting_int(db: Session, key: str, default: int) -> int:
    from app.models import Setting
    row = db.get(Setting, key)
    return int(row.value) if row else default


def _passage_payload(db: Session, p: Passage) -> dict:
    count = passages_svc.char_count(p.text)
    chars_per_sec = max(1, settings_svc.get_int(db, "reading_chars_per_sec", 3))
    return {
        "id": p.id,
        "text": p.text,
        "category": p.category,
        "mood": p.mood,
        "source": p.source,
        "charCount": count,
        "estimatedSec": max(1, ceil(count / chars_per_sec)),
        "maxRecordSec": p.max_record_sec or passages_svc.compute_max_record_sec(db, p.text),
    }


@router.get("/meta/filters")
def get_filters(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    categories = db.query(Passage.category).filter(
        Passage.is_active.is_(True), Passage.source.is_not(None)
    ).distinct().order_by(Passage.category).all()
    moods = db.query(Passage.mood).filter(
        Passage.is_active.is_(True), Passage.source.is_not(None), Passage.mood.is_not(None)
    ).distinct().order_by(Passage.mood).all()
    return success({
        "categories": [{"code": value, "label": _CATEGORY_LABELS.get(value, value)} for (value,) in categories],
        "moods": [{"code": value, "label": _MOOD_LABELS.get(value, value)} for (value,) in moods],
        "typeTags": [],
    })


@router.get("/passages")
def list_passages(
    category: str | None = None,
    mood: str | None = None,
    cursor: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Passage).filter(Passage.is_active.is_(True), Passage.source.is_not(None))
    if category:
        query = query.filter(Passage.category == category)
    if mood:
        query = query.filter(Passage.mood == mood)
    if cursor is not None:
        query = query.filter(Passage.id > cursor)
    rows = query.order_by(Passage.id).limit(limit + 1).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return success({
        "items": [_passage_payload(db, row) for row in rows],
        "meta": {"nextCursor": rows[-1].id if more and rows else None, "hasNext": more},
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
        Passage.id == body.passageId, Passage.is_active.is_(True), Passage.source.is_not(None)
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

    today = datetime.now(timezone.utc).date()
    start = datetime.combine(today, time.min, tzinfo=timezone.utc)
    count = db.query(func.count(Reading.id)).filter(
        Reading.user_id == user.id, Reading.created_at >= start, Reading.deleted_at.is_(None)
    ).scalar() or 0
    quota = _setting_int(db, "daily_upload_limit", 5)
    if count >= quota:
        retry = datetime.combine(today + timedelta(days=1), time.min, tzinfo=timezone.utc)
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
        Passage.id == body.passageId, Passage.is_active.is_(True), Passage.source.is_not(None)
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
    today_start = datetime.combine(datetime.now(timezone.utc).date(), time.min, tzinfo=timezone.utc)
    count = db.query(func.count(Reading.id)).filter(
        Reading.user_id == user.id, Reading.created_at >= today_start, Reading.deleted_at.is_(None)
    ).scalar() or 0
    if count >= quota:
        retry = datetime.combine(today_start.date() + timedelta(days=1), time.min, tzinfo=timezone.utc)
        raise ApiError("UPLOAD_DAILY_LIMIT", details={"retryAt": retry.isoformat()})
    duplicate = db.query(Reading.id).filter(
        Reading.user_id == user.id, Reading.passage_id == passage.id,
        Reading.status == "PUBLISHED", Reading.deleted_at.is_(None),
    ).first()
    if duplicate:
        raise ApiError("CONTENT_UNAVAILABLE", "이미 공개한 문장입니다.", status=409)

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
    return success({
        "id": str(reading.public_id), "passageId": passage.id,
        "status": reading.status, "durationSec": reading.duration_sec,
        "createdAt": reading.created_at.isoformat() if reading.created_at else None,
    }, status_code=201)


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
