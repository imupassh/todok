"""Add Day 2 reading, STT, notification and background queue tables.

Revision ID: a1d2e4f5b7c9
Revises: d3e4f5a6b7c8
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "a1d2e4f5b7c9"
down_revision = "d3e4f5a6b7c8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    def has_table(name: str) -> bool:
        return name in sa.inspect(op.get_bind()).get_table_names()

    def has_index(table: str, name: str) -> bool:
        if not has_table(table):
            return False
        return name in {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table)}

    if "passages" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "passages",
            sa.Column("id", sa.BigInteger(), primary_key=True),
            sa.Column("text", sa.String(500), nullable=False),
            sa.Column("category", sa.String(20), nullable=False),
            sa.Column("mood", sa.String(20)),
            sa.Column("max_record_sec", sa.Integer()),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index("idx_passages_filter", "passages", ["category", "mood", "is_active"])
    elif not has_index("passages", "idx_passages_filter"):
        op.create_index("idx_passages_filter", "passages", ["category", "mood", "is_active"])

    passage_columns = {c["name"]: c for c in sa.inspect(op.get_bind()).get_columns("passages")}
    if "source" not in passage_columns:
        op.add_column("passages", sa.Column("source", sa.String(255), nullable=True))
    if not isinstance(passage_columns["id"]["type"], sa.BigInteger):
        op.alter_column("passages", "id", existing_type=passage_columns["id"]["type"], type_=sa.BigInteger())

    if not has_table("readings"):
        op.create_table(
        "readings",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("public_id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("passage_id", sa.BigInteger(), sa.ForeignKey("passages.id"), nullable=False),
        sa.Column("audio_key", sa.String(255), nullable=False),
        sa.Column("duration_sec", sa.Integer(), nullable=False),
        sa.Column("stt_text", sa.Text()),
        sa.Column("status", sa.String(16), nullable=False, server_default="REVIEWING"),
        sa.Column("is_hidden", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("reject_reason_code", sa.String(32)),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("duration_sec > 0", name="ck_readings_duration_positive"),
        sa.CheckConstraint("status IN ('REVIEWING','PUBLISHED','REJECTED','WITHDRAWN')", name="ck_readings_status"),
        sa.UniqueConstraint("public_id", name="uq_readings_public_id"),
        )
    if not has_index("readings", "idx_readings_feed"):
        op.create_index("idx_readings_feed", "readings", ["status", sa.text("published_at DESC")])
    if not has_index("readings", "idx_readings_passage"):
        op.create_index("idx_readings_passage", "readings", ["passage_id", "status", sa.text("published_at DESC")])
    if not has_index("readings", "idx_readings_daily"):
        op.create_index("idx_readings_daily", "readings", ["user_id", "created_at"])

    if not has_table("stt_jobs"):
        op.create_table(
        "stt_jobs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("target_type", sa.String(8), nullable=False),
        sa.Column("target_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="PENDING"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_run_at", sa.DateTime(timezone=True)),
        sa.Column("locked_at", sa.DateTime(timezone=True)),
        sa.Column("rtzr_job_id", sa.String(100)),
        sa.Column("error_code", sa.String(32)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("target_type IN ('READING','LETTER')", name="ck_stt_jobs_target_type"),
        sa.CheckConstraint("status IN ('PENDING','RUNNING','DONE','FAILED')", name="ck_stt_jobs_status"),
        sa.CheckConstraint("attempt_count BETWEEN 0 AND 3", name="ck_stt_jobs_attempt_count"),
        )
    if not has_index("stt_jobs", "idx_stt_jobs_run"):
        op.create_index("idx_stt_jobs_run", "stt_jobs", ["status", "next_run_at"])
    if not has_index("stt_jobs", "idx_stt_jobs_target"):
        op.create_index("idx_stt_jobs_target", "stt_jobs", ["target_type", "target_id"])

    if not has_table("push_tokens"):
        op.create_table(
        "push_tokens",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token", sa.String(255), nullable=False),
        sa.Column("platform", sa.String(10), nullable=False, server_default="ANDROID"),
        sa.Column("device_id", sa.String(100)),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("token", name="uq_push_tokens_token"),
        )
    if not has_index("push_tokens", "ix_push_tokens_user_id"):
        op.create_index("ix_push_tokens_user_id", "push_tokens", ["user_id"])
    if not has_table("notification_settings"):
        op.create_table(
        "notification_settings",
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("reaction_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("letter_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notice_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
    if not has_table("job_queue"):
        op.create_table(
        "job_queue",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("job_type", sa.String(40), nullable=False),
        sa.Column("payload", postgresql.JSONB()),
        sa.Column("status", sa.String(10), nullable=False, server_default="PENDING"),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("locked_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(255)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('PENDING','RUNNING','DONE','FAILED')", name="ck_job_queue_status"),
        sa.CheckConstraint("attempts >= 0", name="ck_job_queue_attempts"),
        )
    if not has_index("job_queue", "idx_job_queue_run"):
        op.create_index("idx_job_queue_run", "job_queue", ["status", "run_at"])


def downgrade() -> None:
    # This integration revision may have adopted tables created by the older
    # duplicate revision. A downgrade must not delete data it did not create.
    pass
