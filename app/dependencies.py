from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.api import ApiError
from app.database import get_db
from app.models.user import User
from app.security import decode_access_token

bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if not credentials:
        raise ApiError("AUTH_EXPIRED", "로그인이 필요합니다.", status=401)
    try:
        claims = decode_access_token(credentials.credentials)
        user_id = int(claims["sub"])
    except (ValueError, KeyError, TypeError):
        raise ApiError("AUTH_EXPIRED", "다시 로그인해 주세요.", status=401)
    user = db.query(User).filter(User.id == user_id, User.deleted_at.is_(None)).first()
    if not user:
        raise ApiError("AUTH_EXPIRED", "다시 로그인해 주세요.", status=401)
    return user
