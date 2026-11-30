"""align user columns with integrated ERD

Revision ID: 0e5f6a7b8c9d
Revises: 9d4e5f6a7b8c
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa

revision = "0e5f6a7b8c9d"
down_revision = "9d4e5f6a7b8c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    op.alter_column(
        "users",
        "kakao_sub",
        existing_type=sa.String(),
        type_=sa.BigInteger(),
        postgresql_using="kakao_sub::bigint",
    )
    op.alter_column("users", "kakao_sub", new_column_name="kakao_id")
    op.drop_index("ix_users_kakao_sub", table_name="users")
    op.create_index("ix_users_kakao_id", "users", ["kakao_id"], unique=True)
    op.alter_column("users", "joined_at", new_column_name="created_at")
    op.execute("UPDATE users SET avatar_code = icon_id WHERE avatar_code IS NULL AND icon_id IS NOT NULL")
    op.add_column("users", sa.Column("invite_code", sa.String(length=12), nullable=True))
    op.create_unique_constraint("uq_users_invite_code", "users", ["invite_code"])


def downgrade() -> None:
    op.drop_constraint("uq_users_invite_code", "users", type_="unique")
    op.drop_column("users", "invite_code")
    op.alter_column("users", "created_at", new_column_name="joined_at")
    op.drop_index("ix_users_kakao_id", table_name="users")
    op.alter_column(
        "users",
        "kakao_id",
        new_column_name="kakao_sub",
        existing_type=sa.BigInteger(),
        type_=sa.String(),
        postgresql_using="kakao_id::text",
    )
    op.create_index("ix_users_kakao_sub", "users", ["kakao_sub"], unique=True)
