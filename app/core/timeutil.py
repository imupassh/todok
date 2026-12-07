"""서비스 공통 시간 유틸.

하루 한도(낭독 업로드·편지 보내기)는 **한국시간(KST) 자정**을 경계로 센다.
DB의 created_at/submitted_at 은 timestamptz(aware)이므로 aware KST datetime 과
직접 비교해도 정확하다.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

KST = timezone(timedelta(hours=9))


def kst_day_start(now: datetime | None = None) -> datetime:
    """오늘(KST 기준)의 00:00 을 aware datetime(KST)으로 반환한다."""
    base = (now or datetime.now(KST)).astimezone(KST)
    return datetime.combine(base.date(), time.min, tzinfo=KST)


def kst_next_day_start(now: datetime | None = None) -> datetime:
    """다음 날(KST 기준)의 00:00 — 한도 초기화 시각(retryAt)."""
    return kst_day_start(now) + timedelta(days=1)
