"""Align internal identifiers with the integrated ERD BIGINT contract.

Revision ID: d3e4f5a6b7c8
Revises: c2a3b4c5d6e7
"""

from alembic import op
import sqlalchemy as sa


revision: str = "d3e4f5a6b7c8"
down_revision: str = "c2a3b4c5d6e7"
branch_labels = None
depends_on = None


ID_COLUMNS: dict[str, tuple[str, ...]] = {
    "users": ("id",),
    "policies": ("id",),
    "consents": ("id", "user_id", "policy_id"),
    # Retained by the existing policy migration as the pre-normalized archive.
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
}


def _convert_id_width(to_bigint: bool) -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    widths = {table: columns for table, columns in ID_COLUMNS.items() if table in tables}

    # PostgreSQL will not change referenced key types while foreign keys exist.
    foreign_keys: list[tuple[str, dict]] = []
    for table in widths:
        for fk in inspector.get_foreign_keys(table):
            if fk.get("name"):
                foreign_keys.append((table, fk))
                op.drop_constraint(fk["name"], table, type_="foreignkey")

    for table, columns in widths.items():
        existing_columns = {column["name"]: column for column in inspector.get_columns(table)}
        for column_name in columns:
            column = existing_columns.get(column_name)
            if column is None:
                continue
            target_type = sa.BigInteger() if to_bigint else sa.Integer()
            if to_bigint and isinstance(column["type"], sa.BigInteger):
                continue
            if not to_bigint and isinstance(column["type"], sa.Integer) and not isinstance(column["type"], sa.BigInteger):
                continue
            op.alter_column(
                table,
                column_name,
                existing_type=column["type"],
                type_=target_type,
            )

    # SERIAL sequences retain their original 32-bit range unless widened too.
    sequence_type = "bigint" if to_bigint else "integer"
    for table in widths:
        if "id" not in widths[table]:
            continue
        statement = bind.execute(
            sa.text(
                "SELECT format('ALTER SEQUENCE %s AS "
                + sequence_type
                + "', pg_get_serial_sequence(:table_name, 'id'))"
            ),
            {"table_name": table},
        ).scalar_one_or_none()
        if statement:
            bind.exec_driver_sql(statement)

    for table, fk in foreign_keys:
        options = fk.get("options") or {}
        op.create_foreign_key(
            fk["name"],
            table,
            fk["referred_table"],
            fk["constrained_columns"],
            fk["referred_columns"],
            source_schema=fk.get("schema"),
            referent_schema=fk.get("referred_schema"),
            onupdate=options.get("onupdate"),
            ondelete=options.get("ondelete"),
            deferrable=fk.get("deferrable"),
            initially=fk.get("initially"),
            match=fk.get("match"),
        )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "users" in inspector.get_table_names():
        # The ERD specifies case-insensitive uniqueness via lower(nickname).
        for constraint in inspector.get_unique_constraints("users"):
            if constraint.get("column_names") == ["nickname"] and constraint.get("name"):
                op.drop_constraint(constraint["name"], "users", type_="unique")
    _convert_id_width(to_bigint=True)


def downgrade() -> None:
    _convert_id_width(to_bigint=False)
    op.create_unique_constraint("users_nickname_key", "users", ["nickname"])
