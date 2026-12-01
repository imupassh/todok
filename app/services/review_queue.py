# 검수 큐 등록 (개발자 2 공통 모듈)
# 개발자 1의 STT Worker가 음성 검수를 등록할 때도 이 함수를 쓴다.
# 커밋은 호출자가 수행한다(같은 트랜잭션에 묶기 위함).

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.models import ReviewQueue


def enqueue(
    db: Session,
    target_type: str,   # REQUEST / READING / LETTER
    target_id: int,
    queue_type: str,    # TEXT / VOICE
    filter_result: Optional[dict] = None,
) -> ReviewQueue:
    item = ReviewQueue(
        target_type=target_type,
        target_id=target_id,
        queue_type=queue_type,
        status="PENDING",
        filter_result=filter_result,
    )
    db.add(item)
    db.flush()
    return item
