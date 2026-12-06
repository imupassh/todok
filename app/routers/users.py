from datetime import datetime, time, timedelta, timezone
from enum import Enum
import re
import os
import secrets

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api import ApiError, success
from app.database import get_db
from app.dependencies import get_current_user
from app.models.consent import Consent, Policy
from app.models.user import User
from app.models import Letter, LetterRequest, Notification, Reading
from app.services.moderation import nickname_is_banned

router = APIRouter(prefix="/api/v1", tags=["users"])


class PolicyType(str, Enum):
    TERMS = "TERMS"
    PRIVACY = "PRIVACY"
    MARKETING = "MARKETING"


class ConsentItem(BaseModel):
    type: PolicyType
    version: str
    agreed: bool


class ConsentBody(BaseModel):
    over14: bool
    consents: list[ConsentItem] = Field(min_length=1)


class ProfileBody(BaseModel):
    nickname: str | None = None
    avatarCode: str | None = None


class InviteCodeBody(BaseModel):
    inviteCode: str


_NICKNAME_RE = re.compile(r"^[가-힣A-Za-z0-9]{2,10}$")
_AVATAR_CODES = {"CREAM", "CORAL", "YELLOW", "GREEN", "GRAY"}


def _valid_nickname(value: str) -> bool:
    return bool(_NICKNAME_RE.fullmatch(value))


def _valid_institution_invite_code(value: str) -> bool:
    if not value or len(value) > 12:
        return False
    configured = [
        item.strip() for item in os.getenv("INSTITUTION_INVITE_CODES", "").split(",")
        if item.strip()
    ]
    return any(secrets.compare_digest(value, candidate) for candidate in configured)


@router.get("/policies/{type}")
def get_policy(type: PolicyType, db: Session = Depends(get_db)):
    policy = db.query(Policy).filter(Policy.type == type.value, Policy.is_current.is_(True)).first()
    if not policy:
        raise ApiError("CONTENT_UNAVAILABLE", "현재 제공 중인 약관이 없습니다.", status=404)
    return success({
        "type": policy.type,
        "version": policy.version,
        "title": policy.title,
        "content": policy.content,
        "isRequired": policy.is_required,
        "effectiveAt": policy.effective_at.isoformat(),
    })


@router.post("/users/me/consents", status_code=204)
def save_consents(
    body: ConsentBody,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not body.over14:
        raise ApiError("CONSENT_REQUIRED", "만 14세 이상만 가입할 수 있습니다.", status=422)
    if len({item.type for item in body.consents}) != len(body.consents):
        raise ApiError("CONSENT_REQUIRED", "약관 종류는 한 번씩만 전달해 주세요.", status=422)
    by_type = {item.type.value: item for item in body.consents}
    for required in ("TERMS", "PRIVACY"):
        item = by_type.get(required)
        if item is None or not item.agreed:
            raise ApiError("CONSENT_REQUIRED", "필수 약관에 동의해 주세요.", status=422)
    policies = {}
    for item in body.consents:
        policy = db.query(Policy).filter(
            Policy.type == item.type.value,
            Policy.version == item.version,
            Policy.is_current.is_(True),
        ).first()
        if not policy:
            raise ApiError("CONSENT_REQUIRED", "약관 버전이 변경되었습니다. 최신 약관을 확인해 주세요.", status=422)
        policies[item.type.value] = (policy, item.agreed)
    for policy, agreed in policies.values():
        row = db.query(Consent).filter(Consent.user_id == user.id, Consent.policy_id == policy.id).first()
        if row:
            row.agreed = agreed
            row.agreed_at = datetime.now(timezone.utc)
        else:
            db.add(Consent(user_id=user.id, policy_id=policy.id, agreed=agreed))
    user.over14_confirmed_at = datetime.now(timezone.utc)
    db.commit()
    response.status_code = 204


@router.post("/users/me/invite-code", status_code=204)
def register_institution_invite_code(
    body: InviteCodeBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not _valid_institution_invite_code(body.inviteCode):
        raise ApiError("CONTENT_UNAVAILABLE", "초대 코드를 확인할 수 없습니다.", status=404)
    if user.invite_code_registered_at is None:
        user.invite_code_registered_at = datetime.now(timezone.utc)
        db.commit()
    return Response(status_code=204)


@router.get("/nicknames/availability")
def nickname_availability(
    nickname: str = Query(),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    normalized = nickname.strip()
    if not _valid_nickname(normalized):
        return success({"available": False, "reason": "INVALID_FORMAT"})
    if nickname_is_banned(db, normalized):
        return success({"available": False, "reason": "BANNED"})
    exists = db.query(User.id).filter(func.lower(User.nickname) == normalized.lower()).first()
    return success({"available": not bool(exists), "reason": "DUPLICATE" if exists else None})


@router.patch("/users/me/profile")
def update_profile(
    body: ProfileBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if "nickname" in body.model_fields_set:
        nickname = body.nickname.strip()
        if not _valid_nickname(nickname):
            raise ApiError("INVALID_FORMAT", "닉네임은 한글·영문·숫자 2~10자로 입력해 주세요.", status=400)
        if nickname_is_banned(db, nickname):
            raise ApiError("NICKNAME_BANNED", "사용할 수 없는 닉네임입니다.", status=409)
        duplicate = db.query(User.id).filter(func.lower(User.nickname) == nickname.lower(), User.id != user.id).first()
        if duplicate:
            raise ApiError("NICKNAME_DUPLICATE", "이미 사용 중인 닉네임입니다.", status=409)
        user.nickname = nickname
        user.profile_completed_at = user.profile_completed_at or datetime.now(timezone.utc)
    if "avatarCode" in body.model_fields_set:
        if body.avatarCode is not None and body.avatarCode not in _AVATAR_CODES:
            raise ApiError("INVALID_FORMAT", "지원하지 않는 avatarCode입니다.", status=400)
        user.avatar_code = body.avatarCode
    db.commit()
    db.refresh(user)
    return success(_me_payload(db, user))


def _me_payload(db: Session, user: User) -> dict:
    now = datetime.now(timezone.utc)
    created_at = user.created_at or now
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    joined_days = max(1, (now.date() - created_at.date()).days + 1)
    today_start = datetime.combine(now.date(), time.min, tzinfo=timezone.utc)
    upload_count = db.query(func.count(Reading.id)).filter(
        Reading.user_id == user.id, Reading.created_at >= today_start, Reading.deleted_at.is_(None)
    ).scalar() or 0
    letter_count = db.query(func.count(Letter.id)).filter(
        Letter.sender_id == user.id, Letter.submitted_at >= today_start
    ).scalar() or 0
    last_request = db.query(LetterRequest).filter(LetterRequest.requester_id == user.id).order_by(
        LetterRequest.id.desc()
    ).first()
    next_request_at = None
    if last_request and last_request.status != "REJECTED" and last_request.created_at:
        from app.services.settings import get_int
        next_request_at = last_request.created_at + timedelta(
            hours=get_int(db, "request_cooldown_hours", 24)
        )
        if next_request_at <= now:
            next_request_at = None
    has_unread_notifications = db.query(Notification.id).filter(
        Notification.user_id == user.id, Notification.is_read.is_(False)
    ).first() is not None
    return {
        "id": str(user.public_id),
        "nickname": user.nickname,
        "avatarCode": user.avatar_code,
        "joinedDays": joined_days,
        "profileCompleted": user.profile_completed_at is not None,
        "sanctionedUntil": user.upload_blocked_until.isoformat() if user.upload_blocked_until else None,
        "remainingUploads": max(0, 5 - upload_count),
        "remainingLetters": max(0, 10 - letter_count),
        "nextRequestAvailableAt": next_request_at.isoformat() if next_request_at else None,
        "hasUnreadNotifications": has_unread_notifications,
    }


@router.get("/users/me")
def get_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return success(_me_payload(db, user))


@router.delete("/users/me", status_code=202)
def request_withdrawal(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    from app.services.job_queue import enqueue_job

    user.deleted_at = datetime.now(timezone.utc)
    enqueue_job(db, "KAKAO_UNLINK", {"userId": user.id, "kakaoId": user.kakao_id})
    db.commit()
    return Response(status_code=202)
