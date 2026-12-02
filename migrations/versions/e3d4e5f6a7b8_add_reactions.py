"""add reactions (낭독·편지 공용, dev2 선행 생성)

Revision ID: e3d4e5f6a7b8
Revises: c2d3e4f5a6b7
Create Date: 2026-12-02 09:00:00.000000

[도메인 경계] reactions 는 낭독(개발자 1)·편지(개발자 2) 공용 테이블(D-7)이다. 편지 반응이
개발자 2 Day3 분량이라 통합 스키마와 동일한 정의로 dev2가 선행 생성한다. 개발자 1은
낭독 반응 구현 시 이 테이블을 재사용(중복 생성 금지). 다형 참조 (target_type, target_id).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "c2d3e4f5a6b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if "reactions" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "reactions",
            sa.Column("id", sa.BigInteger(), nullable=False),
            sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("target_type", sa.String(length=8), nullable=False),
            sa.Column("target_id", sa.BigInteger(), nullable=False),
            sa.Column("reaction_type", sa.String(length=20), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "target_type", "target_id", name="uq_reaction_once"),
            sa.CheckConstraint("target_type IN ('READING','LETTER')", name="ck_reactions_target_type"),
        )
        op.create_index("ix_reactions_user", "reactions", ["user_id"])
        op.create_index("ix_reactions_target", "reactions", ["target_type", "target_id"])


def downgrade() -> None:
    op.drop_index("ix_reactions_target", table_name="reactions")
    op.drop_index("ix_reactions_user", table_name="reactions")
    op.drop_table("reactions")
