# 알림 생성 + 푸시 큐 등록 (E-3·E-4)
#
# 12/5 백엔드 결정:
#  - 인앱 알림 목록(notifications) 저장은 설정과 무관하게 항상 수행(E-4).
#  - FCM 실발송은 알림 설정(reaction/letter/notice)으로 제어 → 전송 계층은 개발자 1 인도(지금은 no-op).
# enqueue_push 는 이벤트 시점에 호출되어 (1) 알림 저장 (2) FCM 전송 등록을 담당한다.
# 커밋은 호출자가 수행한다(승인/반려/도착 트랜잭션에 함께 묶임).

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.models import Notification

# type → (설정 분류, 제목, 본문, payload에서 targetId를 꺼낼 키)
# 분류: reaction(반응·낭독) / letter(편지) / notice(공지)
_SPEC: dict[str, tuple[str, str, str, Optional[str]]] = {
    "REPLY_ARRIVED":     ("letter",   "답장이 도착했어요",       "내 요청에 음성 편지가 도착했어요", "letterId"),
    "REQUEST_COMPLETED": ("letter",   "답장을 모두 받았어요",     "요청에 답장 3명이 모두 도착했어요", "requestId"),
    "REQUEST_PUBLISHED": ("letter",   "요청이 올라갔어요",       "편지 요청이 공개됐어요",         "requestId"),
    "REQUEST_REJECTED":  ("letter",   "요청을 올리지 못했어요",   "이 문구는 올릴 수 없어요",       "requestId"),
    "REQUEST_EXPIRING":  ("letter",   "곧 마감돼요",             "곧 마감되는 내 요청이 있어요",   "requestId"),
    "LETTER_DELIVERED":  ("letter",   "편지가 전달됐어요",       "보낸 편지가 상대에게 전달됐어요", "letterId"),
    "LETTER_REJECTED":   ("letter",   "편지를 전달하지 못했어요", "보낸 편지를 전달할 수 없어요",   "letterId"),
    "READING_PUBLISHED": ("reaction", "낭독이 공개됐어요",       "낭독이 공개됐어요",             "readingId"),
    "READING_REJECTED":  ("reaction", "낭독이 공개되지 못했어요", "낭독이 공개되지 못했어요",       "readingId"),
    "READING_REACTED":   ("reaction", "응원이 도착했어요",       "누군가 응원을 보냈어요",         "readingId"),
    "LETTER_REACTED":    ("reaction", "응원이 도착했어요",       "보낸 편지에 응원이 도착했어요",   "letterId"),
    "SANCTION":          ("notice",   "이용 안내",               "올리기가 잠시 제한돼요",         None),
    "NOTICE":            ("notice",   "공지",                   "",                             None),
}

# 목록에 남기지 않고 푸시만 보내는 종류(일시 경고) — D-17 소각 경고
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
    """알림 저장(설정 무관) + FCM 전송 등록(설정 제어, 개발자 1 인도 전 no-op).

    반환: 저장된 Notification(목록 비대상이면 None).
    """
    spec = _SPEC.get(push_type)
    notification: Optional[Notification] = None

    if spec is not None and push_type not in _PUSH_ONLY:
        category, default_title, default_message, key = spec
        notification = Notification(
            user_id=user_id,
            type=push_type,
            title=title or default_title,
            message=message or default_message,
            target_id=_target_id(payload, key),
        )
        db.add(notification)

    # TODO(개발자1): 설정(reactionEnabled/letterEnabled/noticeEnabled) 확인 후 FCM_SEND 등록.
    #   payload.data = {type, targetId, notificationId}. 현재는 전송 계층 미인도라 no-op.
    return notification
