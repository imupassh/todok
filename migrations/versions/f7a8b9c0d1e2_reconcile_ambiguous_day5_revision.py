"""Reconcile schemas for databases that recorded the historical duplicate e4 revision.

The developer 1 and developer 2 branches both used e4f5a6b7c8d9 for different
migrations. This idempotent revision ensures the developer 2 Day 5 additions
exist even if that revision was already recorded for the developer 1 migration.
It also aligns the notifications identifiers with the integrated BIGINT ERD.

Revision ID: f7a8b9c0d1e2
Revises: f6a7b8c9d0e2
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f7a8b9c0d1e2"
down_revision = "f6a7b8c9d0e2"
branch_labels = None
depends_on = None

ID_COLUMNS = {
    "users": ("id",),
    "policies": ("id",),
    "consents": ("id", "user_id", "policy_id"),
    "consents_legacy": ("id", "user_id"),
    "refresh_tokens": ("id", "user_id"),
    "stamps": ("id",),
    "request_examples": ("id",),
    "letter_requests": ("id", "requester_id"),
    "letters": ("id", "sender_id", "request_id", "stamp_id"),
    "mailbox": ("id", "recipient_id", "letter_id"),
    "letter_bookmarks": ("id", "user_id", "letter_id"),
    "reports": ("id", "reporter_id", "target_id", "resolved_by"),
    "sanctions": ("id", "user_id", "report_id", "created_by"),
    "banned_words": ("id", "created_by"),
    "settings": ("updated_by",),
    "review_queue": ("id", "target_id", "assigned_admin_id", "decided_by"),
    "passages": ("id",),
    "readings": ("id", "user_id", "passage_id"),
    "reactions": ("id", "user_id", "target_id"),
    "stt_jobs": ("id", "target_id"),
    "push_tokens": ("id", "user_id"),
    "notification_settings": ("user_id",),
    "job_queue": ("id",),
    "withdrawn_users": ("id",),
    "notifications": ("id", "user_id"),
}


def _columns(table: str) -> dict:
    return {item["name"]: item for item in sa.inspect(op.get_bind()).get_columns(table)}


def _add_column(table: str, name: str, column: sa.Column) -> None:
    if name not in _columns(table):
        op.add_column(table, column)


def _widen_integrated_ids() -> None:
    """Repair a legacy database where the duplicate d3 revision hid D1 ID widening."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    widths = {table: names for table, names in ID_COLUMNS.items() if table in tables}
    foreign_keys = []
    for table in widths:
        for fk in inspector.get_foreign_keys(table):
            if fk.get("name"):
                foreign_keys.append((table, fk))

    for table, fk in foreign_keys:
        op.drop_constraint(fk["name"], table, type_="foreignkey")

    for table, names in widths.items():
        existing = {column["name"]: column for column in sa.inspect(bind).get_columns(table)}
        for name in names:
            column = existing.get(name)
            if column is not None and not isinstance(column["type"], sa.BigInteger):
                op.alter_column(
                    table, name, existing_type=column["type"], type_=sa.BigInteger(),
                )

    for table, names in widths.items():
        if "id" not in names:
            continue
        statement = bind.execute(
            sa.text(
                "SELECT format('ALTER SEQUENCE %s AS bigint', "
                "pg_get_serial_sequence(:table_name, 'id'))"
            ),
            {"table_name": table},
        ).scalar_one_or_none()
        if statement:
            bind.exec_driver_sql(statement)

    for table, fk in foreign_keys:
        options = fk.get("options") or {}
        op.create_foreign_key(
            fk["name"], table, fk["referred_table"], fk["constrained_columns"],
            fk["referred_columns"], source_schema=fk.get("schema"),
            referent_schema=fk.get("referred_schema"), onupdate=options.get("onupdate"),
            ondelete=options.get("ondelete"), deferrable=fk.get("deferrable"),
            initially=fk.get("initially"), match=fk.get("match"),
        )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "completed_at" not in _columns("letter_requests"):
        op.add_column("letter_requests", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))
    if "completion_acknowledged" not in _columns("letter_requests"):
        op.add_column(
            "letter_requests",
            sa.Column("completion_acknowledged", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    if "reject_reason_code" not in _columns("letters"):
        op.add_column("letters", sa.Column("reject_reason_code", sa.String(32), nullable=True))
    if "sender_pruned_at" not in _columns("letters"):
        op.add_column("letters", sa.Column("sender_pruned_at", sa.DateTime(timezone=True), nullable=True))

    report_columns = _columns("reports")
    if "public_id" not in report_columns:
        op.add_column(
            "reports",
            sa.Column(
                "public_id", postgresql.UUID(as_uuid=True), nullable=False,
                server_default=sa.text("gen_random_uuid()"),
            ),
        )
    unique_names = {item.get("name") for item in sa.inspect(bind).get_unique_constraints("reports")}
    unique_indexes = {
        item.get("name") for item in sa.inspect(bind).get_indexes("reports") if item.get("unique")
    }
    if "uq_reports_public_id" not in unique_names | unique_indexes:
        op.create_unique_constraint("uq_reports_public_id", "reports", ["public_id"])
    if "detail" not in _columns("reports"):
        op.add_column("reports", sa.Column("detail", sa.String(100), nullable=True))

    if "notifications" not in tables:
        op.create_table(
            "notifications",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column(
                "public_id", postgresql.UUID(as_uuid=True), nullable=False,
                server_default=sa.text("gen_random_uuid()"),
            ),
            sa.Column("user_id", sa.BigInteger(), nullable=False),
            sa.Column("type", sa.String(32), nullable=False),
            sa.Column("title", sa.String(100), nullable=False),
            sa.Column("message", sa.String(255), nullable=False),
            sa.Column("target_id", sa.String(64), nullable=True),
            sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_notifications_user_id_users"),
            sa.UniqueConstraint("public_id", name="uq_notifications_public_id"),
        )
        tables.add("notifications")
    else:
        for name, column in (
            ("public_id", sa.Column("public_id", postgresql.UUID(as_uuid=True), nullable=True,
                                     server_default=sa.text("gen_random_uuid()"))),
            ("type", sa.Column("type", sa.String(32), nullable=True)),
            ("title", sa.Column("title", sa.String(100), nullable=True)),
            ("message", sa.Column("message", sa.String(255), nullable=True)),
            ("target_id", sa.Column("target_id", sa.String(64), nullable=True)),
            ("is_read", sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false())),
            ("created_at", sa.Column("created_at", sa.DateTime(timezone=True), nullable=True,
                                      server_default=sa.func.now())),
        ):
            _add_column("notifications", name, column)

        # Older Day 5 migration used INTEGER although the integrated ERD uses BIGINT.
        inspector = sa.inspect(bind)
        existing = _columns("notifications")
        user_fks = [fk for fk in inspector.get_foreign_keys("notifications")
                    if fk.get("constrained_columns") == ["user_id"]]
        needs_user_widen = not isinstance(existing["user_id"]["type"], sa.BigInteger)
        if needs_user_widen:
            for fk in user_fks:
                if fk.get("name"):
                    op.drop_constraint(fk["name"], "notifications", type_="foreignkey")
            op.alter_column(
                "notifications", "user_id", existing_type=existing["user_id"]["type"],
                type_=sa.BigInteger(), postgresql_using="user_id::bigint",
            )
            op.create_foreign_key(
                "fk_notifications_user_id_users", "notifications", "users", ["user_id"], ["id"],
            )
        existing = _columns("notifications")
        if not isinstance(existing["id"]["type"], sa.BigInteger):
            op.alter_column(
                "notifications", "id", existing_type=existing["id"]["type"],
                type_=sa.BigInteger(), postgresql_using="id::bigint",
            )
            sequence = bind.execute(
                sa.text("SELECT pg_get_serial_sequence('notifications', 'id')")
            ).scalar_one_or_none()
            if sequence:
                bind.exec_driver_sql(f"ALTER SEQUENCE {sequence} AS bigint")

    inspector = sa.inspect(bind)
    unique_names = {item.get("name") for item in inspector.get_unique_constraints("notifications")}
    unique_indexes = {
        item.get("name") for item in inspector.get_indexes("notifications") if item.get("unique")
    }
    if "uq_notifications_public_id" not in unique_names | unique_indexes:
        op.create_unique_constraint("uq_notifications_public_id", "notifications", ["public_id"])
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("notifications")}
    if "ix_notifications_user" not in indexes:
        op.create_index("ix_notifications_user", "notifications", ["user_id"])
    if "ix_notifications_created" not in indexes:
        op.create_index("ix_notifications_created", "notifications", ["created_at"])

    # d3e4f5a6b7c8 was also used by the old D2 reactions migration. This
    # idempotent final pass makes either previously recorded schema converge.
    _widen_integrated_ids()


def downgrade() -> None:
    # This repair must be non-destructive for databases from either legacy branch.
    pass
