# 인증 · 권한 의존성
#
# [Day 1 스텁] 실제 JWT 발급·검증은 개발자 1이 Day 1 오후에 get_current_user로 인도한다.
# 그 전까지 개발자 2가 라우터를 진행할 수 있도록 임시 스텁을 둔다.
#   - Authorization: Bearer <token>
#   - 개발용 토큰 형식: "dev-<user_id>" 또는 숫자 user_id 문자열
# 개발자 1의 실제 구현이 들어오면 이 파일의 get_current_user만 교체하면 된다.

from __future__ import annotations

from typing import Optional

from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.database import get_db
from app.models import User

ADMIN_ROLES = {"ADMIN", "OPERATOR"}


def _parse_dev_token(token: str) -> Optional[int]:
    token = token.strip()
    if token.startswith("dev-"):
        token = token[len("dev-"):]
    try:
        return int(token)
    except ValueError:
        return None


def get_current_user(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("AUTH_EXPIRED")
    token = authorization[len("bearer "):].strip()

    user_id = _parse_dev_token(token)  # TODO(개발자1): 실제 JWT 검증으로 교체
    if user_id is None:
        raise AppError("AUTH_EXPIRED")

    user = db.execute(
        select(User).where(User.id == user_id, User.deleted_at.is_(None))
    ).scalar_one_or_none()
    if user is None:
        raise AppError("AUTH_EXPIRED")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    role = getattr(user, "role", None)
    if role not in ADMIN_ROLES:
        raise AppError("FORBIDDEN")
    return user
