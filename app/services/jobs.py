# 재시도성 작업 큐(job_queue) 등록 인터페이스
#
# [도메인 경계] job_queue 테이블과 S3 정리 Worker(작업 ②)는 개발자 1 소유.
# 개발자 2는 편지 회수·만료 시 S3 삭제가 필요할 때 S3_DELETE 작업을 등록한다(D-18).
# 개발자 1의 공용 job_queue 인터페이스로 위임한다.
# job_type 표준은 S3_DELETE (ERD D-18). 호출자가 commit 한다.

from __future__ import annotations

from sqlalchemy.orm import Session

from app.services.job_queue import enqueue_job, enqueue_s3_delete as enqueue_audio_delete


def enqueue(db: Session, job_type: str, payload: dict):
    # Keep the developer 2 service interface while using the shared D1 queue/model.
    normalized = dict(payload)
    if "key" in normalized and "audio_key" not in normalized:
        normalized["audio_key"] = normalized.pop("key")
    return enqueue_job(db, job_type, normalized)


def enqueue_s3_delete(db: Session, audio_key: str) -> None:
    """참조가 없어진 음성 파일 삭제 요청(멱등은 Worker가 보장)."""
    if audio_key:
        enqueue_audio_delete(db, audio_key)
