# 운영 설정 값 읽기 헬퍼

from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Setting


def get_value(db: Session, key: str) -> Optional[str]:
    row = db.execute(select(Setting).where(Setting.key == key)).scalar_one_or_none()
    return row.value if row else None


def get_int(db: Session, key: str, default: int) -> int:
    v = get_value(db, key)
    if v is None:
        return default
    try:
        return int(v)
    except ValueError:
        return default


def get_float(db: Session, key: str, default: float) -> float:
    v = get_value(db, key)
    if v is None:
        return default
    try:
        return float(v)
    except ValueError:
        return default
