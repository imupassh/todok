"""add API user UUID and age confirmation timestamp

Revision ID: 9d4e5f6a7b8c
Revises: 8c3d4e5f6a7b
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa

revision = "9d4e5f6a7b8c"
down_revision = "8c3d4e5f6a7b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("public_id", sa.Uuid(), nullable=False, server_default=sa.text("gen_random_uuid()")),
    )
    op.create_unique_constraint("uq_users_public_id", "users", ["public_id"])
    op.add_column("users", sa.Column("over14_confirmed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "over14_confirmed_at")
    op.drop_constraint("uq_users_public_id", "users", type_="unique")
    op.drop_column("users", "public_id")
