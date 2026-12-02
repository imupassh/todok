"""add policy consent model and profile fields

Revision ID: 7b2c3d4e5f6a
Revises: 6a1b2c3d4e5f
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa

revision = "7b2c3d4e5f6a"
down_revision = "6a1b2c3d4e5f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("avatar_code", sa.String(length=20), nullable=True))
    op.add_column("users", sa.Column("profile_completed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "users",
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
    )
    op.alter_column("users", "nickname", type_=sa.String(length=10), existing_type=sa.String(length=20))
    op.create_index("uq_users_nickname_lower", "users", [sa.text("lower(nickname)")], unique=True)

    if "policies" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "policies",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("type", sa.String(length=16), nullable=False),
            sa.Column("version", sa.String(length=20), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.UniqueConstraint("type", "version", name="uq_policies_type_version"),
            sa.CheckConstraint("type IN ('TERMS','PRIVACY','MARKETING')", name="ck_policies_type"),
        )
        op.create_index("uq_policies_current", "policies", ["type"], unique=True, postgresql_where=sa.text("is_current"))

    # Preserve existing combined consent history before introducing per-policy rows.
    op.rename_table("consents", "consents_legacy")
    op.create_table(
        "consents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("policy_id", sa.Integer(), sa.ForeignKey("policies.id"), nullable=False),
        sa.Column("agreed", sa.Boolean(), nullable=False),
        sa.Column("agreed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("user_id", "policy_id", name="uq_consents_user_policy"),
    )
    op.execute("""
        INSERT INTO policies (type, version, title, content, is_required, is_current, effective_at)
        SELECT DISTINCT 'TERMS', terms_version, '서비스 이용약관', '', TRUE, FALSE, now()
        FROM consents_legacy
        UNION
        SELECT DISTINCT 'PRIVACY', privacy_version, '개인정보 처리방침', '', TRUE, FALSE, now()
        FROM consents_legacy
    """)
    op.execute("""
        INSERT INTO consents (user_id, policy_id, agreed, agreed_at)
        SELECT legacy.user_id, policy.id, TRUE, legacy.agreed_at
        FROM consents_legacy AS legacy
        JOIN policies AS policy ON policy.type = 'TERMS' AND policy.version = legacy.terms_version
        UNION ALL
        SELECT legacy.user_id, policy.id, TRUE, legacy.agreed_at
        FROM consents_legacy AS legacy
        JOIN policies AS policy ON policy.type = 'PRIVACY' AND policy.version = legacy.privacy_version
    """)


def downgrade() -> None:
    op.drop_table("consents")
    op.rename_table("consents_legacy", "consents")
    # policies is also created by the shared develop migration; keep it on downgrade.
    op.drop_index("uq_users_nickname_lower", table_name="users")
    op.alter_column("users", "nickname", type_=sa.String(length=20), existing_type=sa.String(length=10))
    op.drop_column("users", "updated_at")
    op.drop_column("users", "last_login_at")
    op.drop_column("users", "profile_completed_at")
    op.drop_column("users", "avatar_code")
