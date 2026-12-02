"""add passages & policies (운영자 관리용, dev1 도메인 선행 생성)

Revision ID: c2d3e4f5a6b7
Revises: b1f2c3d4e5f6
Create Date: 2026-12-01 09:00:00.000000

[도메인 경계] passages·policies 는 개발자 1 도메인 테이블이지만, 운영자 콘텐츠 관리
(A-06 문장, A-11 약관)가 개발자 2 담당이라 운영자 API가 동작하도록 통합 스키마와 동일한
정의로 dev2가 선행 생성한다. 개발자 1은 낭독/약관 구현 시 이 테이블을 재사용(중복 생성 금지).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c2d3e4f5a6b7"
down_revision: Union[str, Sequence[str], None] = "b1f2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # These tables can already be present from the parallel developer 1 history.
    if "policies" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "policies",
            sa.Column("id", sa.BigInteger(), nullable=False),
            sa.Column("type", sa.String(length=16), nullable=False),
            sa.Column("version", sa.String(length=20), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("type", "version", name="uq_policies_type_version"),
            sa.CheckConstraint("type IN ('TERMS','PRIVACY','MARKETING')", name="ck_policies_type"),
        )
        op.create_index("ix_policies_type", "policies", ["type"])
        op.create_index(
            "uq_policies_current", "policies", ["type"],
            unique=True, postgresql_where=sa.text("is_current"),
        )

    # ---- passages ----
    # passages may already have been created by the sibling developer 1 branch.
    if "passages" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "passages",
            sa.Column("id", sa.BigInteger(), nullable=False),
            sa.Column("text", sa.String(length=500), nullable=False),
            sa.Column("category", sa.String(length=20), nullable=False),
            sa.Column("mood", sa.String(length=20), nullable=True),
            sa.Column("max_record_sec", sa.Integer(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_passages_filter", "passages", ["category", "mood", "is_active"])


def downgrade() -> None:
    # Both domain tables are shared with developer 1; retain them on downgrade.
    pass
