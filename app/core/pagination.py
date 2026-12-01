# 커서 페이지네이션 (keyset, 내부 정수 id 기준)
# cursor는 마지막 항목의 내부 id를 base64로 인코딩한 불투명 문자열.

from __future__ import annotations

import base64
from typing import Optional

from app.core.errors import AppError

DEFAULT_LIMIT = 20
MAX_LIMIT = 50


def clamp_limit(limit: Optional[int]) -> int:
    if not limit or limit < 1:
        return DEFAULT_LIMIT
    return min(limit, MAX_LIMIT)


def encode_cursor(internal_id: int) -> str:
    return base64.urlsafe_b64encode(str(internal_id).encode()).decode()


def decode_cursor(cursor: Optional[str]) -> Optional[int]:
    if not cursor:
        return None
    try:
        return int(base64.urlsafe_b64decode(cursor.encode()).decode())
    except Exception:
        raise AppError("SERVER_ERROR", "잘못된 커서예요", status=400)


def take_page(rows: list, limit: int):
    """limit+1개를 조회했다고 가정. (items, next_cursor_internal_id) 반환."""
    if len(rows) > limit:
        items = rows[:limit]
        return items, items[-1].id
    return rows, None
