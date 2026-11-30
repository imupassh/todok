"""cascade refresh token deletion with user deletion

Revision ID: 1f0a2b3c4d5e
Revises: 0e5f6a7b8c9d
Create Date: 2026-11-30
"""

from alembic import op

revision = "1f0a2b3c4d5e"
down_revision = "0e5f6a7b8c9d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("refresh_tokens_user_id_fkey", "refresh_tokens", type_="foreignkey")
    op.create_foreign_key(
        "refresh_tokens_user_id_fkey",
        "refresh_tokens",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("refresh_tokens_user_id_fkey", "refresh_tokens", type_="foreignkey")
    op.create_foreign_key(
        "refresh_tokens_user_id_fkey",
        "refresh_tokens",
        "users",
        ["user_id"],
        ["id"],
    )
