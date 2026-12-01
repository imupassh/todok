# 제재 확인 (개발자 2 공통 모듈)
# 개발자 1의 /readings/upload-url 등이 check_sanction을 호출한다.
# Day 1: sanctions 테이블 + users.upload_blocked_until 양쪽을 본다(둘 다 비어 있으면 통과).

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Sanction, User


def active_block_until(db: Session, user: User) -> Optional[datetime]:
    now = datetime.now(timezone.utc)

    # 1) users.upload_blocked_until (개발자 1 소유 컬럼)
    blocked = getattr(user, "upload_blocked_until", None)
    candidates: list[datetime] = []
    if blocked is not None and blocked > now:
        candidates.append(blocked)

    # 2) sanctions 테이블의 활성 UPLOAD_BLOCK
    rows = db.execute(
        select(Sanction).where(
            Sanction.user_id == user.id,
            Sanction.level == "UPLOAD_BLOCK",
            Sanction.ends_at.isnot(None),
            Sanction.ends_at > now,
        )
    ).scalars().all()
    candidates.extend(r.ends_at for r in rows if r.ends_at)

    return max(candidates) if candidates else None


def check_sanction(db: Session, user: User) -> None:
    """업로드·편지 보내기·요청 전 호출. 제재 중이면 SANCTIONED(해제 일시 포함)."""
    release = active_block_until(db, user)
    if release is not None:
        raise AppError("SANCTIONED", details={"releaseAt": release.isoformat()})
