"""Add the retained Kakao hash used by account withdrawal retries."""

from alembic import op
import sqlalchemy as sa

revision = "f6a7b8c9d0e1"
down_revision = "f5a6b7c8d9e0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "withdrawn_users",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("kakao_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("retain_until", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    op.drop_table("withdrawn_users")
