"""day5 개발자2: 답장 정원·완료·반려코드·보관 + 신고 상세/UUID + 알림 테이블

Revision ID: e4f5a6b7c8d9
Revises: d3e4f5a6b7c8
Create Date: 2026-12-05 09:00:00.000000

12/5 백엔드 결정 반영(편지·운영자 도메인):
 - letter_requests: completed_at, completion_acknowledged (B-4·B-5·C-4·E-1)
 - letters: reject_reason_code(B-9), sender_pruned_at(E-2 보낸편지 30개 보관)
 - reports: public_id(B-12 reportId UUID), detail(B-12 신고 상세)
 - notifications: 인앱 알림 목록(C-2·C-3·E-3)
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy import BigInteger


revision: str = "e4f5a6b7c8d9"
down_revision: Union[str, Sequence[str], None] = "d3e4f5a6b7c8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # letter_requests (B-4·B-5·C-4·E-1)
    op.add_column("letter_requests", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "letter_requests",
        sa.Column("completion_acknowledged", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )

    # letters (B-9·E-2)
    op.add_column("letters", sa.Column("reject_reason_code", sa.String(length=32), nullable=True))
    op.add_column("letters", sa.Column("sender_pruned_at", sa.DateTime(timezone=True), nullable=True))

    # reports (B-12)
    op.add_column(
        "reports",
        sa.Column(
            "public_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
    )
    op.create_unique_constraint("uq_reports_public_id", "reports", ["public_id"])
    op.add_column("reports", sa.Column("detail", sa.String(length=100), nullable=True))

    # notifications (C-2·C-3·E-3)
    op.create_table(
        "notifications",
        sa.Column("id", BigInteger(), nullable=False),
        sa.Column(
            "public_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("user_id", BigInteger(), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=100), nullable=False),
        sa.Column("message", sa.String(length=255), nullable=False),
        sa.Column("target_id", sa.String(length=64), nullable=True),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("public_id", name="uq_notifications_public_id"),
    )
    op.create_index("ix_notifications_user", "notifications", ["user_id"])
    op.create_index("ix_notifications_created", "notifications", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_notifications_created", table_name="notifications")
    op.drop_index("ix_notifications_user", table_name="notifications")
    op.drop_table("notifications")

    op.drop_column("reports", "detail")
    op.drop_constraint("uq_reports_public_id", "reports", type_="unique")
    op.drop_column("reports", "public_id")

    op.drop_column("letters", "sender_pruned_at")
    op.drop_column("letters", "reject_reason_code")

    op.drop_column("letter_requests", "completion_acknowledged")
    op.drop_column("letter_requests", "completed_at")
