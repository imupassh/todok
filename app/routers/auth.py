from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4
import json
import secrets
import urllib.parse
import urllib.request

from fastapi import APIRouter, Depends, Request, Response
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
    """Verify a Kakao access token and return Kakao's stable numeric user ID."""
    if is_development() and get_setting("KAKAO_AUTH_MODE", "mock") == "mock":
        mock_subject = token[5:] if token.startswith("mock:") else ""
        if not mock_subject.isdecimal():
            raise ApiError("AUTH_EXPIRED", "카카오 인증 토큰이 올바르지 않습니다.", status=401)
        return int(mock_subject)

    import urllib.error

    request = urllib.request.Request(
        "https://kapi.kakao.com/v2/user/me",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            raise ApiError("AUTH_EXPIRED", "카카오 인증 토큰이 만료되었거나 올바르지 않습니다.", status=401) from exc
        raise ApiError("SERVER_ERROR", "카카오 인증을 확인하지 못했습니다.", status=503) from exc
    except (urllib.error.URLError, TimeoutError, ValueError, UnicodeDecodeError) as exc:
        raise ApiError("SERVER_ERROR", "카카오 인증을 확인하지 못했습니다.", status=503) from exc

    kakao_id = payload.get("id") if isinstance(payload, dict) else None
    if isinstance(kakao_id, bool) or not str(kakao_id or "").isdecimal():
        raise ApiError("AUTH_EXPIRED", "카카오 인증 토큰이 올바르지 않습니다.", status=401)
    return int(kakao_id)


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
    if user is not None and user.deleted_at is not None:
        raise ApiError("AUTH_EXPIRED", "회원 탈퇴 처리가 진행 중입니다.", status=401)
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


def unlink_kakao_account(kakao_id: int) -> None:
    """Call Kakao's Admin-key unlink API; development Mock skips the external call."""
    if is_development() and get_setting("KAKAO_AUTH_MODE", "mock") == "mock":
        return
    admin_key = get_setting("KAKAO_ADMIN_KEY")
    if not admin_key:
        raise RuntimeError("Kakao unlink is not configured")
    body = urllib.parse.urlencode({"target_id_type": "user_id", "target_id": kakao_id}).encode()
    request = urllib.request.Request(
        "https://kapi.kakao.com/v1/user/unlink",
        data=body,
        headers={"Authorization": f"KakaoAK {admin_key}", "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        response.read()


async def _callback_values(request: Request) -> dict:
    values = dict(request.query_params)
    content_type = request.headers.get("content-type", "")
    raw = await request.body()
    if not raw:
        return values
    if "application/json" in content_type:
        try:
            payload = json.loads(raw)
            values.update(payload if isinstance(payload, dict) else {})
        except (ValueError, UnicodeDecodeError):
            pass
    else:
        values.update({key: parts[-1] for key, parts in urllib.parse.parse_qs(raw.decode("utf-8", "ignore")).items() if parts})
    return values


@router.post("/auth/kakao/unlink", status_code=200)
async def kakao_unlink_callback(request: Request, db: Session = Depends(get_db)):
    """Kakao webhook receiver. Always ACKs within its short webhook deadline."""
    try:
        admin_key = get_setting("KAKAO_ADMIN_KEY")
        authorization = request.headers.get("authorization", "")
        if not admin_key or not secrets.compare_digest(authorization, f"KakaoAK {admin_key}"):
            return Response(status_code=200)
        values = await _callback_values(request)
        app_id = get_setting("KAKAO_APP_ID")
        if app_id and str(values.get("app_id", "")) != app_id:
            return Response(status_code=200)
        raw_user_id = str(values.get("user_id", ""))
        if raw_user_id.isdecimal():
            from app.services.withdrawal import enqueue_callback_withdrawal
            enqueue_callback_withdrawal(db, int(raw_user_id))
    except Exception:
        db.rollback()
    return Response(status_code=200)
