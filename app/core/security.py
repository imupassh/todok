"""Shared auth dependencies backed by developer 1's JWT implementation."""

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.database import get_db
from app.dependencies import get_current_user
from app.models.consent import Consent, Policy
from app.models.user import User

ADMIN_ROLES = {"ADMIN", "OPERATOR"}


def require_admin(user: User = Depends(get_current_user)) -> User:
    role = getattr(user, "role", None)
    if role not in ADMIN_ROLES:
        raise AppError("FORBIDDEN")
    return user


def _has_required_consents(db: Session, user: User) -> bool:
    """TERMS·PRIVACY 현재본에 모두 동의했는지(로그인 next 로직과 동일 기준)."""
    return (
        db.query(Consent.id)
        .join(Policy, Consent.policy_id == Policy.id)
        .filter(
            Consent.user_id == user.id,
            Consent.agreed.is_(True),
            Policy.type.in_(("TERMS", "PRIVACY")),
            Policy.is_current.is_(True),
        )
        .count()
        == 2
    )


def require_onboarded_user(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """온보딩(약관 동의 + 닉네임 설정) 완료 전 토큰으로는 일반 API 접근 차단.

    로그인은 CONSENT/PROFILE 단계에서도 accessToken을 발급하므로, 클라이언트가
    next를 따르지 않아도 서버가 직접 게이트한다. 온보딩 전용 엔드포인트
    (약관 동의·닉네임·프로필·내 정보)와 운영자(ADMIN/OPERATOR)는 예외.
    """
    if getattr(user, "role", None) in ADMIN_ROLES:
        return user
    if not user.nickname or not _has_required_consents(db, user):
        raise AppError("ONBOARDING_REQUIRED")
    return user
