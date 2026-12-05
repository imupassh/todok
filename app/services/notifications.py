"""Persist in-app notifications and enqueue preference-aware FCM delivery."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.models import Notification
from app.services.job_queue import enqueue_fcm

# type → (preference category, title, message, target ID field)
_SPEC: dict[str, tuple[str, str, str, Optional[str]]] = {
    "REPLY_ARRIVED": ("letter", "답장이 도착했어요", "내 요청에 음성 편지가 도착했어요", "letterId"),
    "REQUEST_COMPLETED": ("letter", "답장을 모두 받았어요", "요청에 답장 3명이 모두 도착했어요", "requestId"),
    "REQUEST_PUBLISHED": ("letter", "요청이 올라갔어요", "편지 요청이 공개됐어요", "requestId"),
    "REQUEST_REJECTED": ("letter", "요청을 올리지 못했어요", "이 문구는 올릴 수 없어요", "requestId"),
    "REQUEST_EXPIRING": ("letter", "곧 마감돼요", "곧 마감되는 내 요청이 있어요", "requestId"),
    "LETTER_DELIVERED": ("letter", "편지가 전달됐어요", "보낸 편지가 상대에게 전달됐어요", "letterId"),
    "LETTER_REJECTED": ("letter", "편지를 전달하지 못했어요", "보낸 편지를 전달할 수 없어요", "letterId"),
    "READING_PUBLISHED": ("reaction", "낭독이 공개됐어요", "낭독이 공개됐어요", "readingId"),
    "READING_REJECTED": ("reaction", "낭독이 공개되지 못했어요", "낭독이 공개되지 못했어요", "readingId"),
    "READING_REACTED": ("reaction", "응원이 도착했어요", "누군가 응원을 보냈어요", "readingId"),
    "LETTER_REACTED": ("reaction", "응원이 도착했어요", "보낸 편지에 응원이 도착했어요", "letterId"),
    "SANCTION": ("notice", "이용 안내", "올리기가 잠시 제한돼요", None),
    "NOTICE": ("notice", "공지", "", None),
    "MAILBOX_FULL_WARNING": ("letter", "편지가 곧 사라져요", "읽지 않은 편지를 확인해 주세요.", None),
}

# D-17 mailbox warning is push-only; it must not appear in the durable in-app feed.
_PUSH_ONLY = {"MAILBOX_FULL_WARNING"}


def _target_id(payload: Optional[dict], key: Optional[str]) -> Optional[str]:
    if not payload or not key:
        return None
    value = payload.get(key)
    return str(value) if value is not None else None


def enqueue_push(
    db: Session,
    user_id: int,
    push_type: str,
    payload: Optional[dict] = None,
    *,
    title: Optional[str] = None,
    message: Optional[str] = None,
) -> Optional[Notification]:
    """Store eligible in-app events and enqueue FCM in the caller's transaction."""
    spec = _SPEC.get(push_type)
    notification: Optional[Notification] = None
    if spec is not None and push_type not in _PUSH_ONLY:
        _category, default_title, default_message, target_key = spec
        notification = Notification(
            user_id=user_id,
            type=push_type,
            title=title or default_title,
            message=message or default_message,
            target_id=_target_id(payload, target_key),
        )
        db.add(notification)
        db.flush()

    fcm_payload = {"userId": user_id, "type": push_type}
    if payload:
        fcm_payload.update(payload)
    if notification is not None:
        fcm_payload["notificationId"] = str(notification.public_id)
        fcm_payload["targetId"] = notification.target_id
        fcm_payload["title"] = notification.title
        fcm_payload["message"] = notification.message
    enqueue_fcm(db, fcm_payload)
    return notification
