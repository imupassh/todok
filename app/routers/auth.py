from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.api import ApiError, success
from app.config import get_setting, is_development
from app.database import get_db
from app.dependencies import get_current_user
from app.models.consent import Consent, Policy
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.security import create_access_token, hash_token, new_refresh_token

router = APIRouter(prefix="/api/v1", tags=["auth"])
REFRESH_TTL = timedelta(days=14)


class KakaoLoginBody(BaseModel):
    kakaoAccessToken: str = Field(min_length=1)


class RefreshBody(BaseModel):
    refreshToken: str = Field(min_length=1)


def verify_kakao_access_token(token: str) -> int:
    """Replaceable provider boundary. Development accepts mock:<stable-subject>."""
    if is_development() and get_setting("KAKAO_AUTH_MODE", "mock") == "mock":
        mock_subject = token[5:] if token.startswith("mock:") else ""
        if not mock_subject.isdecimal():
            raise ApiError("AUTH_EXPIRED", "카카오 인증 토큰이 올바르지 않습니다.", status=401)
        return int(mock_subject)
    raise ApiError("SERVER_ERROR", "카카오 인증 연동이 아직 설정되지 않았습니다.", status=503)


def _issue_refresh(db: Session, user: User, family_id: UUID | None = None) -> str:
    raw = new_refresh_token()
    row = RefreshToken(
        user_id=user.id,
        token_hash=hash_token(raw),
        expires_at=datetime.now(timezone.utc) + REFRESH_TTL,
        family_id=family_id or uuid4(),
    )
    db.add(row)
    db.flush()
    return raw


def _tokens(db: Session, user: User, family_id: UUID | None = None) -> dict:
    refresh = _issue_refresh(db, user, family_id)
    db.commit()
    return {
        "accessToken": create_access_token(user.id),
        "refreshToken": refresh,
        "tokenType": "Bearer",
    }


@router.post("/auth/kakao")
def kakao_login(body: KakaoLoginBody, db: Session = Depends(get_db)):
    kakao_id = verify_kakao_access_token(body.kakaoAccessToken)
    user = db.query(User).filter(User.kakao_id == kakao_id).first()
    is_new = user is None
    if user is None:
        user = User(kakao_id=kakao_id, role="USER", sanction_level=0)
        db.add(user)
        db.flush()
    user.last_login_at = datetime.now(timezone.utc)
    has_required_consents = (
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
    tokens = _tokens(db, user)
    next_step = "CONSENT" if is_new or not has_required_consents else ("PROFILE" if not user.nickname else "HOME")
    return success({**tokens, "next": next_step, "isNew": is_new})


@router.post("/auth/refresh")
def refresh(body: RefreshBody, db: Session = Depends(get_db)):
    row = db.query(RefreshToken).filter(RefreshToken.token_hash == hash_token(body.refreshToken)).with_for_update().first()
    now = datetime.now(timezone.utc)
    if row is None:
        raise ApiError("AUTH_EXPIRED", "다시 로그인해 주세요.", status=401)
    if row.revoked_at is not None:
        if row.family_id is not None:
            db.query(RefreshToken).filter(RefreshToken.family_id == row.family_id).update({"revoked_at": now})
        db.commit()
        raise ApiError("AUTH_EXPIRED", "다시 로그인해 주세요.", status=401)
    if row.expires_at <= now:
        row.revoked_at = now
        db.commit()
        raise ApiError("AUTH_EXPIRED", "다시 로그인해 주세요.", status=401)
    user = db.query(User).filter(User.id == row.user_id, User.deleted_at.is_(None)).first()
    if user is None:
        raise ApiError("AUTH_EXPIRED", "다시 로그인해 주세요.", status=401)
    family_id = row.family_id
    row.used_at = now
    row.revoked_at = now
    tokens = _tokens(db, user, family_id)
    return success(tokens)


@router.post("/auth/logout", status_code=204)
def logout(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    # The contract authenticates logout with Bearer and defines no request body.
    # JWTs do not identify a refresh-token family, so revoke all of this user's
    # active refresh sessions.
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(timezone.utc))
    )
    db.commit()
    return Response(status_code=204)
