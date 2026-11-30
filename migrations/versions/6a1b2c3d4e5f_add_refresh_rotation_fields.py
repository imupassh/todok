"""add refresh token rotation fields

Revision ID: 6a1b2c3d4e5f
Revises: d5ce3c9a5d07
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa

revision = "6a1b2c3d4e5f"
down_revision = "d5ce3c9a5d07"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    op.add_column("refresh_tokens", sa.Column("family_id", sa.Uuid(), nullable=True))
    op.add_column("refresh_tokens", sa.Column("device_id", sa.String(length=100), nullable=True))
    op.add_column("refresh_tokens", sa.Column("used_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE refresh_tokens SET family_id = gen_random_uuid() WHERE family_id IS NULL")
    op.alter_column("refresh_tokens", "family_id", nullable=False)
    op.alter_column("refresh_tokens", "token_hash", type_=sa.String(length=64), existing_type=sa.String(length=255))
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"], unique=False)


def downgrade() -> None:
    op.alter_column("refresh_tokens", "token_hash", type_=sa.String(length=255), existing_type=sa.String(length=64))
    op.drop_index("ix_refresh_tokens_family_id", table_name="refresh_tokens")
    op.drop_column("refresh_tokens", "used_at")
    op.drop_column("refresh_tokens", "device_id")
    op.drop_column("refresh_tokens", "family_id")
