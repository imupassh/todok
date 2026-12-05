"""day5 개발자2 마무리: 마감 임박 알림 플래그 (F-2 음성삭제는 스키마 변경 없음)

Revision ID: b9c0d1e2f3a4
Revises: f7a8b9c0d1e2
Create Date: 2026-12-05 13:00:00.000000

12/5 개발자 2 잔여분:
 - letter_requests.expiring_notified_at: REQUEST_EXPIRING 마감 임박 알림 1회 발송 플래그
   (작업 ⑥ notify_expiring_requests 중복 발송 방지)
 - F-2 DELETE /users/me/voices 는 기존 컬럼만 사용 → 스키마 변경 없음

주의: 과거에 중복 revision id(f5a6b7c8d9e0)로 만들어졌던 것을 고유 id로 바로잡고,
개발자 1/2 Day5 단일 head(f7a8b9c0d1e2) 위에 재배치한다. 멱등하게 작성.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b9c0d1e2f3a4"
down_revision: Union[str, Sequence[str], None] = "f7a8b9c0d1e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return column in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if not _has_column("letter_requests", "expiring_notified_at"):
        op.add_column(
            "letter_requests",
            sa.Column("expiring_notified_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    if _has_column("letter_requests", "expiring_notified_at"):
        op.drop_column("letter_requests", "expiring_notified_at")
