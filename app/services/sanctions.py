# 제재 확인·부여 (개발자 2 공통 모듈)
# 개발자 1의 /readings/upload-url 등이 check_sanction을 호출한다.
# check_sanction: sanctions 테이블 + users.upload_blocked_until 양쪽을 본다(둘 다 비어 있으면 통과).
#   → 업로드·편지 보내기·요청에서만 호출. 청취·받기는 제한하지 않는다(정책).
# apply_sanction: 신고 ACTIONED 시 누적 단계 자동 계산(1회 내림·2회 경고·3회+ 7일 올리기 제한).

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Sanction, User
from app.services import settings as settings_svc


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


def apply_sanction(
    db: Session,
    user_id: int,
    report_id: Optional[int],
    reason: Optional[str],
    admin_id: int,
) -> Sanction:
    """신고 ACTIONED 시 누적 단계 자동 계산 후 제재 생성. 호출자가 commit 한다.

    누적 횟수(기존 제재 수 + 1):
      1회 → WITHDRAW(대상 내림만), 2회 → WARNING, 3회+ → UPLOAD_BLOCK(기본 7일).
    UPLOAD_BLOCK이면 users.upload_blocked_until·sanction_level도 동기화(개발자 1 컬럼).
    """
    now = datetime.now(timezone.utc)
    prior = db.execute(
        select(func.count(Sanction.id)).where(Sanction.user_id == user_id)
    ).scalar_one()
    seq = prior + 1

    ends_at: Optional[datetime] = None
    if seq == 1:
        level = "WITHDRAW"
    elif seq == 2:
        level = "WARNING"
    else:
        level = "UPLOAD_BLOCK"
        block_days = settings_svc.get_int(db, "sanction_block_days", 7)
        ends_at = now + timedelta(days=block_days)

    s = Sanction(
        user_id=user_id,
        level=level,
        report_id=report_id,
        reason=reason,
        starts_at=now,
        ends_at=ends_at,
        created_by=admin_id,
    )
    db.add(s)
    db.flush()

    # 개발자 1 users 컬럼 동기화
    user = db.get(User, user_id)
    if user is not None:
        user.sanction_level = seq
        if level == "UPLOAD_BLOCK":
            user.upload_blocked_until = ends_at
    return s
