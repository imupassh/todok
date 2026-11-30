# 공통 성공 응답 봉투
# 성공: { "data": <body> }, 목록: { "data": { "items": [...], "meta": { "nextCursor": ... } } }

from __future__ import annotations

from typing import Any, Optional


def ok(data: Any) -> dict[str, Any]:
    return {"data": data}


def page(items: list, next_cursor: Optional[str] = None, extra: Optional[dict] = None) -> dict[str, Any]:
    body: dict[str, Any] = {"items": items, "meta": {"nextCursor": next_cursor}}
    if extra:
        body.update(extra)
    return {"data": body}
