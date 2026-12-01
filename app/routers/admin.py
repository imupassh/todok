# 운영자 웹 API (Day 1 범위: banned-words · request-examples · settings)
# 계약: openapi_admin_moderation_v0.1_11-28.yaml. 운영자 권한(require_admin)만 호출 가능.

from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core import responses
from app.core.security import require_admin
from app.database import get_db
from app.models import BannedWord, RequestExample, Setting, User
from app.schemas.admin import (
    BannedWordCreate,
    RequestExampleCreate,
    RequestExampleUpdate,
    SettingsUpdate,
)
from app.services import moderation

router = APIRouter(prefix="/api/v1/admin", tags=["admin-content"])


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


# ---------------- banned-words (A-08) ----------------
def _banned_dict(b: BannedWord) -> dict:
    return {
        "id": b.id,
        "pattern": b.pattern,
        "type": b.type,
        "isRegex": b.is_regex,
        "createdAt": _iso(b.created_at),
    }


@router.get("/banned-words")
def list_banned_words(
    type: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    stmt = select(BannedWord).order_by(BannedWord.id.asc())
    if type is not None:
        stmt = stmt.where(BannedWord.type == type)
    rows = db.execute(stmt).scalars().all()
    return responses.ok({"items": [_banned_dict(b) for b in rows]})


@router.post("/banned-words", status_code=201)
def create_banned_word(
    body: BannedWordCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if body.type not in ("WORD", "PHISHING"):
        raise AppError("SERVER_ERROR", "type은 WORD 또는 PHISHING이어야 해요", status=400)
    b = BannedWord(
        pattern=body.pattern,
        type=body.type,
        is_regex=body.is_regex,
        created_by=admin.id,
    )
    db.add(b)
    db.commit()
    db.refresh(b)
    moderation.invalidate_cache()
    return responses.ok(_banned_dict(b))


@router.delete("/banned-words/{word_id}", status_code=204)
def delete_banned_word(
    word_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    b = db.get(BannedWord, word_id)
    if b is not None:
        db.delete(b)
        db.commit()
        moderation.invalidate_cache()
    return Response(status_code=204)


# ---------------- request-examples (A-10) ----------------
def _example_dict(e: RequestExample) -> dict:
    return {"id": e.id, "text": e.text, "sortOrder": e.sort_order}


@router.get("/request-examples")
def list_examples(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    rows = db.execute(
        select(RequestExample).order_by(RequestExample.sort_order.asc(), RequestExample.id.asc())
    ).scalars().all()
    return responses.ok({"items": [_example_dict(e) for e in rows]})


@router.post("/request-examples", status_code=201)
def create_example(
    body: RequestExampleCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    e = RequestExample(text=body.text, sort_order=body.sort_order, is_active=True)
    db.add(e)
    db.commit()
    db.refresh(e)
    return responses.ok(_example_dict(e))


@router.put("/request-examples/{example_id}")
def update_example(
    example_id: int,
    body: RequestExampleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    e = db.get(RequestExample, example_id)
    if e is None:
        raise AppError("CONTENT_UNAVAILABLE", "대상을 찾을 수 없어요", status=404)
    if body.text is not None:
        e.text = body.text
    if body.sort_order is not None:
        e.sort_order = body.sort_order
    db.commit()
    db.refresh(e)
    return responses.ok(_example_dict(e))


@router.delete("/request-examples/{example_id}", status_code=204)
def delete_example(
    example_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    e = db.get(RequestExample, example_id)
    if e is not None:
        db.delete(e)
        db.commit()
    return Response(status_code=204)


# ---------------- settings (A-09) ----------------
def _setting_dict(s: Setting) -> dict:
    return {
        "key": s.key,
        "value": s.value,
        "valueType": s.value_type,
        "description": s.description,
        "updatedAt": _iso(s.updated_at),
    }


@router.get("/settings")
def list_settings(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    rows = db.execute(select(Setting).order_by(Setting.key.asc())).scalars().all()
    return responses.ok({"items": [_setting_dict(s) for s in rows]})


@router.put("/settings")
def update_settings(
    body: SettingsUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    for item in body.items:
        s = db.get(Setting, item.key)
        if s is None:
            # 신규 키는 STRING으로 생성(타입 지정이 필요하면 시드로 선등록 권장)
            s = Setting(key=item.key, value=item.value, value_type="STRING", updated_by=admin.id)
            db.add(s)
        else:
            s.value = item.value
            s.updated_by = admin.id
    db.commit()
    rows = db.execute(select(Setting).order_by(Setting.key.asc())).scalars().all()
    return responses.ok({"items": [_setting_dict(s) for s in rows]})
