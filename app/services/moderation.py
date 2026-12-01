# 금지어 · 피싱 패턴 검사 (개발자 2 공통 모듈)
# 개발자 1의 닉네임 검사에서도 같은 DB 기반 금지어 정책을 사용한다.
# 반환: "PHISHING" > "WORD" > None (피싱을 우선 노출)

from __future__ import annotations

import re
from time import monotonic
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BannedWord

# 요청마다 전체 조회를 피하기 위한 간단한 프로세스 캐시(운영자 갱신 시 invalidate_cache 호출).
_CACHE: Optional[list[tuple[str, str, bool]]] = None  # (pattern, type, is_regex)
_CACHE_LOADED_AT = 0.0
CACHE_TTL_SECONDS = 30


def invalidate_cache() -> None:
    global _CACHE, _CACHE_LOADED_AT
    _CACHE = None
    _CACHE_LOADED_AT = 0.0


def _load(db: Session) -> list[tuple[str, str, bool]]:
    global _CACHE, _CACHE_LOADED_AT
    if _CACHE is None or monotonic() - _CACHE_LOADED_AT >= CACHE_TTL_SECONDS:
        rows = db.execute(select(BannedWord)).scalars().all()
        _CACHE = [(r.pattern, r.type, r.is_regex) for r in rows]
        _CACHE_LOADED_AT = monotonic()
    return _CACHE


def _match(pattern: str, is_regex: bool, text: str) -> bool:
    if is_regex:
        try:
            return re.search(pattern, text) is not None
        except re.error:
            return False
    return pattern in text


def scan_text(db: Session, *texts: str) -> Optional[str]:
    """여러 텍스트를 합쳐 검사. 피싱 우선, 없으면 금지어, 둘 다 없으면 None."""
    combined = " ".join(t for t in texts if t)
    hit_word = False
    for pattern, wtype, is_regex in _load(db):
        if _match(pattern, is_regex, combined):
            if wtype == "PHISHING":
                return "PHISHING"
            hit_word = True
    return "WORD" if hit_word else None


def contains_banned(db: Session, text: str) -> Optional[str]:
    """단일 텍스트 검사(닉네임 등). 개발자 1 재사용용."""
    return scan_text(db, text)


def nickname_is_banned(db: Session, nickname: str) -> bool:
    return contains_banned(db, nickname) is not None
