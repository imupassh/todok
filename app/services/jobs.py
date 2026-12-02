# 재시도성 작업 큐(job_queue) 등록 인터페이스
#
# [도메인 경계] job_queue 테이블과 S3 정리 Worker(작업 ②)는 개발자 1 소유.
# 개발자 2는 편지 회수·만료 시 S3 삭제가 필요할 때 S3_DELETE 작업을 등록한다(D-18).
# job_queue 미생성 시 to_regclass로 확인해 no-op(트랜잭션 보존). 개발자 1 함수 인도 시 교체.
# job_type 표준은 S3_DELETE (ERD D-18). 호출자가 commit 한다.

from __future__ import annotations

import json

from sqlalchemy import text
from sqlalchemy.orm import Session


def enqueue(db: Session, job_type: str, payload: dict) -> None:
    exists = db.execute(text("SELECT to_regclass('job_queue')")).scalar()
    if exists is None:
        return
    db.execute(
        text("INSERT INTO job_queue (job_type, payload, status) VALUES (:t, :p, 'PENDING')"),
        {"t": job_type, "p": json.dumps(payload)},
    )


def enqueue_s3_delete(db: Session, audio_key: str) -> None:
    """참조가 없어진 음성 파일 삭제 요청(멱등은 Worker가 보장)."""
    if audio_key:
        enqueue(db, "S3_DELETE", {"key": audio_key})
