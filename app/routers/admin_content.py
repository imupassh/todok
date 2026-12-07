# 운영자 콘텐츠 관리 API (A-06 문장 · A-07 우표 · A-11 약관)
# 계약: openapi_admin_moderation_v0.1_11-28.yaml

from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import responses
from app.core.errors import AppError
from app.core.pagination import clamp_limit, decode_cursor, encode_cursor, take_page
from app.core.security import require_admin
from app.database import get_db
from app.models import Passage, Policy, Stamp, User
from app.schemas.admin import PassageUpsert, PolicyUpsert, StampUpsert
from app.services import passages as passages_svc
from app.services import storage

router = APIRouter(prefix="/api/v1/admin", tags=["admin-content"])

_IMAGE_TTL = 3600
_POLICY_TYPES = {"TERMS", "PRIVACY", "MARKETING"}


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


# ---------------- passages (A-06) ----------------
def _passage_dict(p: Passage) -> dict:
    return {
        "id": p.id,
        "title": p.title,
        "text": p.text,
        "category": p.category,
        "mood": p.mood,
        "difficulty": p.difficulty,
        "summary": p.summary,
        "coverImageUrl": p.cover_image_url,
        "source": p.source,
        "charCount": passages_svc.char_count(p.text),
        "maxRecordSec": p.max_record_sec,
        "isActive": p.is_active,
    }


@router.get("/passages")
def list_passages(
    category: Optional[str] = Query(default=None),
    cursor: Optional[str] = Query(default=None),
    limit: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    lim = clamp_limit(limit)
    after = decode_cursor(cursor)
    stmt = select(Passage).order_by(Passage.id.asc()).limit(lim + 1)
    if category is not None:
        stmt = stmt.where(Passage.category == category)
    if after is not None:
        stmt = stmt.where(Passage.id > after)
    rows = db.execute(stmt).scalars().all()
    items, next_id = take_page(rows, lim)
    next_cursor = encode_cursor(next_id) if next_id is not None else None
    return responses.page([_passage_dict(p) for p in items], next_cursor)


@router.post("/passages", status_code=201)
def create_passage(
    body: PassageUpsert,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    if body.category not in passages_svc.PASSAGE_CATEGORIES:
        raise AppError("INVALID_FORMAT", "category는 QUOTE, POEM, STORY 중 하나여야 해요", status=400)
    if body.difficulty is not None and body.difficulty not in passages_svc.PASSAGE_DIFFICULTIES:
        raise AppError("INVALID_FORMAT", "difficulty는 EASY, NORMAL, HARD 중 하나여야 해요", status=400)
    p = Passage(
        title=(body.title or body.text[:100]).strip(),
        text=body.text,
        category=body.category,
        mood=body.mood,
        difficulty=body.difficulty or passages_svc.difficulty_for_text(body.text),
        difficulty_is_custom=body.difficulty is not None,
        summary=body.summary,
        cover_image_url=body.cover_image_url,
        source=body.source.strip() or None if body.source is not None else None,
        max_record_sec=passages_svc.compute_max_record_sec(db, body.text),
        is_active=body.is_active,
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return responses.ok(_passage_dict(p))


@router.put("/passages/{passage_id}")
def update_passage(
    passage_id: int,
    body: PassageUpsert,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    if body.category not in passages_svc.PASSAGE_CATEGORIES:
        raise AppError("INVALID_FORMAT", "category는 QUOTE, POEM, STORY 중 하나여야 해요", status=400)
    if body.difficulty is not None and body.difficulty not in passages_svc.PASSAGE_DIFFICULTIES:
        raise AppError("INVALID_FORMAT", "difficulty는 EASY, NORMAL, HARD 중 하나여야 해요", status=400)
    p = db.get(Passage, passage_id)
    if p is None:
        raise AppError("CONTENT_UNAVAILABLE", "문장을 찾을 수 없어요")
    previous_text = p.text
    p.text = body.text
    if "title" in body.model_fields_set:
        p.title = (body.title or body.text[:100]).strip()
    elif p.title == previous_text[:100]:
        p.title = body.text[:100]
    p.category = body.category
    p.mood = body.mood
    if "difficulty" in body.model_fields_set:
        p.difficulty = body.difficulty or passages_svc.difficulty_for_text(body.text)
        p.difficulty_is_custom = body.difficulty is not None
    elif not p.difficulty_is_custom:
        p.difficulty = passages_svc.difficulty_for_text(body.text)
    if "summary" in body.model_fields_set:
        p.summary = body.summary
    if "cover_image_url" in body.model_fields_set:
        p.cover_image_url = body.cover_image_url
    if "source" in body.model_fields_set:
        p.source = body.source.strip() or None if body.source is not None else None
    p.is_active = body.is_active
    p.max_record_sec = passages_svc.compute_max_record_sec(db, body.text)
    db.commit()
    db.refresh(p)
    return responses.ok(_passage_dict(p))


@router.delete("/passages/{passage_id}", status_code=204)
def delete_passage(
    passage_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    # readings가 참조하므로 하드 삭제 대신 비활성화(목록·앱 노출에서 제외)
    p = db.get(Passage, passage_id)
    if p is not None:
        p.is_active = False
        db.commit()
    return Response(status_code=204)


# ---------------- stamps (A-07) ----------------
def _stamp_admin_dict(s: Stamp) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "imageUrl": storage.presigned_get(s.image_key, _IMAGE_TTL),
        "isActive": s.is_active,
        "sortOrder": s.sort_order,
    }


@router.get("/stamps")
def list_stamps_admin(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    rows = db.execute(
        select(Stamp).order_by(Stamp.sort_order.asc(), Stamp.id.asc())
    ).scalars().all()
    return responses.ok({"items": [_stamp_admin_dict(s) for s in rows]})


@router.post("/stamps", status_code=201)
def create_stamp(
    body: StampUpsert,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    s = Stamp(
        name=body.name,
        image_key=body.image_key,
        is_active=body.is_active,
        sort_order=body.sort_order,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return responses.ok(_stamp_admin_dict(s))


@router.put("/stamps/{stamp_id}")
def update_stamp(
    stamp_id: int,
    body: StampUpsert,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    s = db.get(Stamp, stamp_id)
    if s is None:
        raise AppError("CONTENT_UNAVAILABLE", "우표를 찾을 수 없어요")
    s.name = body.name
    s.image_key = body.image_key
    s.is_active = body.is_active
    s.sort_order = body.sort_order
    db.commit()
    db.refresh(s)
    return responses.ok(_stamp_admin_dict(s))


@router.delete("/stamps/{stamp_id}", status_code=204)
def delete_stamp(
    stamp_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    # letters가 참조하므로 하드 삭제 대신 비활성화
    s = db.get(Stamp, stamp_id)
    if s is not None:
        s.is_active = False
        db.commit()
    return Response(status_code=204)


# ---------------- policies (A-11) ----------------
def _policy_dict(p: Policy) -> dict:
    return {
        "id": p.id,
        "type": p.type,
        "version": p.version,
        "title": p.title,
        "isRequired": p.is_required,
        "isCurrent": p.is_current,
        "effectiveAt": _iso(p.effective_at),
    }


@router.put("/policies/{policy_type}", status_code=201)
def upsert_policy(
    policy_type: str,
    body: PolicyUpsert,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    policy_type = policy_type.upper()
    if policy_type not in _POLICY_TYPES:
        raise AppError("SERVER_ERROR", "type은 TERMS/PRIVACY/MARKETING 중 하나예요", status=400)

    dup = db.execute(
        select(Policy).where(Policy.type == policy_type, Policy.version == body.version)
    ).scalar_one_or_none()
    if dup is not None:
        raise AppError("DUPLICATE_VERSION")

    # 같은 type의 기존 현재본 해제 후 새 버전을 현재본으로
    for old in db.execute(
        select(Policy).where(Policy.type == policy_type, Policy.is_current.is_(True))
    ).scalars().all():
        old.is_current = False

    p = Policy(
        type=policy_type,
        version=body.version,
        title=body.title,
        content=body.content,
        is_required=body.is_required,
        is_current=True,
        effective_at=body.effective_at,
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return responses.ok(_policy_dict(p))
