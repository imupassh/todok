# STT 작업 등록 인터페이스
#
# [도메인 경계] stt_jobs 테이블과 STT Worker·인터페이스는 개발자 1 소유(Day 2 정오 인도).
# 편지 제출(POST /letters)이 음성 검수를 위해 stt_jobs에 LETTER 작업을 등록해야 하므로,
# 합의된 시그니처의 등록 함수를 둔다. stt_jobs가 아직 없으면(개발자 1 마이그레이션 전)
# to_regclass로 확인해 no-op 처리(같은 트랜잭션을 깨지 않음). 개발자 1 함수 인도 시 교체.

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session


def enqueue(db: Session, target_type: str, target_id: int) -> None:
    """target_type: 'READING' | 'LETTER'. stt_jobs에 PENDING 등록(멱등 아님, 호출자 1회)."""
    exists = db.execute(text("SELECT to_regclass('stt_jobs')")).scalar()
    if exists is None:
        # 개발자 1의 stt_jobs 미생성 환경 → no-op (실제 서버에선 마이그레이션 후 등록됨)
        return
    db.execute(
        text(
            "INSERT INTO stt_jobs (target_type, target_id, status) "
            "VALUES (:t, :i, 'PENDING')"
        ),
        {"t": target_type, "i": target_id},
    )
