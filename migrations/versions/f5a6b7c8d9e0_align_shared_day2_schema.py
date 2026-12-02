"""Align shared tables with the integrated ERD and add Passage provenance.

The provenance column stays nullable while existing catalog sources are collected.
Revision ID: f5a6b7c8d9e0
Revises: f4a5b6c7d8e9
"""

from alembic import op
import sqlalchemy as sa

revision = "f5a6b7c8d9e0"
down_revision = "f4a5b6c7d8e9"
branch_labels = None
depends_on = None

WIDEN_COLUMNS = {
    "passages": ("id",),
    "policies": ("id",),
    "consents": ("policy_id",),
    "reactions": ("id", "user_id", "target_id"),
    "readings": ("passage_id",),
}
FK_TABLES = ("consents", "readings", "reactions")


def _alter_to_bigint(table: str, column_name: str, inspector) -> None:
    columns = {column["name"]: column for column in inspector.get_columns(table)}
    column = columns.get(column_name)
    if column is None or isinstance(column["type"], sa.BigInteger):
        return
    op.alter_column(table, column_name, existing_type=column["type"], type_=sa.BigInteger())


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "passages" in tables:
        passage_columns = {c["name"]: c for c in inspector.get_columns("passages")}
        source_column = passage_columns.get("source")
        if source_column is None:
            op.add_column("passages", sa.Column("source", sa.String(255), nullable=True))
        elif not source_column["nullable"]:
            op.alter_column("passages", "source", existing_type=source_column["type"], nullable=True)

    saved_fks = []
    for table in FK_TABLES:
        if table not in tables:
            continue
        for fk in inspector.get_foreign_keys(table):
            if fk.get("name"):
                saved_fks.append((table, fk))
                op.drop_constraint(fk["name"], table, type_="foreignkey")

    for table, columns in WIDEN_COLUMNS.items():
        if table not in tables:
            continue
        for column_name in columns:
            _alter_to_bigint(table, column_name, sa.inspect(bind))

    # Widen serial sequences too, so their range matches BIGINT primary keys.
    for table in ("passages", "policies", "reactions"):
        if table not in tables:
            continue
        statement = bind.execute(
            sa.text("SELECT format('ALTER SEQUENCE %s AS bigint', pg_get_serial_sequence(:table_name, 'id'))"),
            {"table_name": table},
        ).scalar_one_or_none()
        if statement:
            bind.exec_driver_sql(statement)

    for table, fk in saved_fks:
        options = fk.get("options") or {}
        op.create_foreign_key(
            fk["name"], table, fk["referred_table"], fk["constrained_columns"], fk["referred_columns"],
            source_schema=fk.get("schema"), referent_schema=fk.get("referred_schema"),
            onupdate=options.get("onupdate"), ondelete=options.get("ondelete"),
            deferrable=fk.get("deferrable"), initially=fk.get("initially"), match=fk.get("match"),
        )

    if "reactions" in tables:
        current = sa.inspect(bind)
        if "ix_reactions_user" not in {idx["name"] for idx in current.get_indexes("reactions")}:
            op.create_index("ix_reactions_user", "reactions", ["user_id"])
        if "ix_reactions_target" not in {idx["name"] for idx in current.get_indexes("reactions")}:
            op.create_index("ix_reactions_target", "reactions", ["target_type", "target_id"])
        if "ck_reactions_target_type" not in {c["name"] for c in current.get_check_constraints("reactions")}:
            op.create_check_constraint(
                "ck_reactions_target_type", "reactions", "target_type IN ('READING','LETTER')"
            )
        if not any(
            fk.get("referred_table") == "users" and fk.get("constrained_columns") == ["user_id"]
            for fk in current.get_foreign_keys("reactions")
        ):
            op.create_foreign_key(
                "reactions_user_id_fkey", "reactions", "users", ["user_id"], ["id"], ondelete="CASCADE"
            )

    if "policies" in tables:
        current = sa.inspect(bind)
        if "ix_policies_type" not in {idx["name"] for idx in current.get_indexes("policies")}:
            op.create_index("ix_policies_type", "policies", ["type"])


def downgrade() -> None:
    # Keep widened identifiers and source metadata; narrowing/removing either can lose data.
    pass
