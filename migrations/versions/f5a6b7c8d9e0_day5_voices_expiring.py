"""day5 개발자2 마무리: 마감 임박 알림 플래그 (F-2 음성삭제는 스키마 변경 없음)

Revision ID: f5a6b7c8d9e0
Revises: e4f5a6b7c8d9
Create Date: 2026-12-05 12:00:00.000000

12/5 개발자 2 잔여분:
 - letter_requests.expiring_notified_at: REQUEST_EXPIRING 마감 임박 알림 1회 발송 플래그
   (작업 ⑥ notify_expiring_requests 중복 발송 방지)
 - F-2 DELETE /users/me/voices 는 기존 컬럼만 사용 → 스키마 변경 없음
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f5a6b7c8d9e0"
down_revision: Union[str, Sequence[str], None] = "e4f5a6b7c8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "letter_requests",
        sa.Column("expiring_notified_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("letter_requests", "expiring_notified_at")
