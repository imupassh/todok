# 낭독 문장 보조 계산 (A-06: 글자 수·제한 시간 자동)
#
# maxRecordSec = ceil(charCount / 낭독 속도) 를 [최소, 최대] 범위로 clamp.
# 속도·범위는 settings로 조정 가능(없으면 기본값).

from __future__ import annotations

import math

from sqlalchemy.orm import Session

from app.services import settings as settings_svc


def char_count(text: str) -> int:
    # 공백 제외 글자 수 (낭독 길이 추정 기준)
    return len(text.replace(" ", "").replace("\n", ""))


# 난이도 코드(프론트 필터 축). 공백 제외 글자 수 기준.
DIFFICULTY_CODES = ("EASY", "NORMAL", "HARD")


def difficulty_for(text: str, db: Session | None = None) -> str:
    """글자 수로 EASY/NORMAL/HARD 산정. 경계는 settings로 조정 가능."""
    chars = char_count(text)
    normal_min = settings_svc.get_int(db, "difficulty_normal_min", 60) if db is not None else 60
    hard_min = settings_svc.get_int(db, "difficulty_hard_min", 120) if db is not None else 120
    if chars >= hard_min:
        return "HARD"
    if chars >= normal_min:
        return "NORMAL"
    return "EASY"


def compute_max_record_sec(db: Session, text: str) -> int:
    chars = char_count(text)
    chars_per_sec = settings_svc.get_int(db, "reading_chars_per_sec", 3)
    min_sec = settings_svc.get_int(db, "passage_min_record_sec", 30)
    cap_sec = settings_svc.get_int(db, "passage_max_record_sec_cap", 300)
    if chars_per_sec < 1:
        chars_per_sec = 3
    est = math.ceil(chars / chars_per_sec) if chars else min_sec
    return max(min_sec, min(est, cap_sec))
