# 푸시 큐 등록 (인터페이스 스텁)
#
# [도메인 경계] FCM 큐 등록(job_queue의 FCM_SEND) 함수는 개발자 1이 Day 2 정오에 인도한다.
# 운영자 승인/반려의 "안내·도착 푸시"가 그 전부터 흐름상 호출되도록 합의된 시그니처로 둔다.
# 현재는 no-op 스텁(job_queue 미생성 환경에서도 승인/반려가 실패하지 않도록).
# 개발자 1의 실제 큐 등록 함수가 들어오면 이 함수 내부만 교체한다.

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.services.job_queue import enqueue_fcm


def enqueue_push(
    db: Session,
    user_id: int,
    push_type: str,       # LETTER_ARRIVED / REVIEW_APPROVED / REVIEW_REJECTED / BURN_WARNING ...
    payload: Optional[dict] = None,
) -> None:
    job_payload = {"userId": user_id, "type": push_type}
    if payload:
        job_payload.update(payload)
    enqueue_fcm(db, job_payload)
