from datetime import datetime, timezone
from enum import Enum

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api import ApiError, success
from app.database import get_db
from app.dependencies import get_current_user
from app.models.consent import Consent, Policy
from app.models.user import User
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
    nickname: str = Field(default=None, max_length=10)
    avatarCode: str = Field(default=None, max_length=20)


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


@router.get("/nicknames/availability")
def nickname_availability(
    nickname: str = Query(),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    normalized = nickname.strip()
    if not normalized or len(normalized) > 10:
        return success({"available": False, "reason": "BANNED"})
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
        if not nickname or len(nickname) > 10 or nickname_is_banned(db, nickname):
            raise ApiError("NICKNAME_BANNED", "사용할 수 없는 닉네임입니다.", status=409)
        duplicate = db.query(User.id).filter(func.lower(User.nickname) == nickname.lower(), User.id != user.id).first()
        if duplicate:
            raise ApiError("NICKNAME_DUPLICATE", "이미 사용 중인 닉네임입니다.", status=409)
        user.nickname = nickname
        user.profile_completed_at = user.profile_completed_at or datetime.now(timezone.utc)
    if "avatarCode" in body.model_fields_set:
        user.avatar_code = body.avatarCode
    db.commit()
    db.refresh(user)
    return success(_me_payload(user))


def _me_payload(user: User) -> dict:
    now = datetime.now(timezone.utc)
    created_at = user.created_at or now
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    joined_days = max(1, (now.date() - created_at.date()).days + 1)
    return {
        "id": str(user.public_id),
        "nickname": user.nickname,
        "avatarCode": user.avatar_code,
        "joinedDays": joined_days,
        "profileCompleted": user.profile_completed_at is not None,
        "sanctionedUntil": user.upload_blocked_until.isoformat() if user.upload_blocked_until else None,
        # Domain tables are being added on the next implementation days; on Day 1 there are no used items.
        "remainingUploads": 5,
        "remainingLetters": 10,
        "nextRequestAvailableAt": None,
    }


@router.get("/users/me")
def get_me(user: User = Depends(get_current_user)):
    return success(_me_payload(user))
