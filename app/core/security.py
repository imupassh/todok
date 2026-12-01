"""Shared auth dependencies backed by developer 1's JWT implementation."""

from fastapi import Depends

from app.core.errors import AppError
from app.dependencies import get_current_user
from app.models.user import User

ADMIN_ROLES = {"ADMIN", "OPERATOR"}


def require_admin(user: User = Depends(get_current_user)) -> User:
    role = getattr(user, "role", None)
    if role not in ADMIN_ROLES:
        raise AppError("FORBIDDEN")
    return user
