"""Add app-facing passage metadata and difficulty filters.

Revision ID: c0d1e2f3a4b5
Revises: b9c0d1e2f3a4
Create Date: 2026-12-06 12:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c0d1e2f3a4b5"
down_revision: Union[str, Sequence[str], None] = "b9c0d1e2f3a4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns() -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns("passages")}


def upgrade() -> None:
    columns = _columns()
    if "title" not in columns:
        op.add_column("passages", sa.Column("title", sa.String(100), nullable=True))
    if "difficulty" not in columns:
        op.add_column("passages", sa.Column("difficulty", sa.String(16), nullable=True))
    if "difficulty_is_custom" not in columns:
        op.add_column(
            "passages", sa.Column("difficulty_is_custom", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    if "summary" not in columns:
        op.add_column("passages", sa.Column("summary", sa.String(255), nullable=True))
    if "cover_image_url" not in columns:
        op.add_column("passages", sa.Column("cover_image_url", sa.String(2048), nullable=True))

    op.execute("UPDATE passages SET title = left(text, 100) WHERE title IS NULL OR btrim(title) = ''")
    op.execute(
        "UPDATE passages SET difficulty = CASE "
        "WHEN length(regexp_replace(text, '[[:space:]]', '', 'g')) <= 80 THEN 'EASY' "
        "WHEN length(regexp_replace(text, '[[:space:]]', '', 'g')) <= 160 THEN 'NORMAL' "
        "ELSE 'HARD' END WHERE difficulty IS NULL OR btrim(difficulty) = ''"
    )
    op.execute(
        "UPDATE passages SET category = CASE category "
        "WHEN '명언' THEN 'QUOTE' WHEN 'ENCOURAGEMENT' THEN 'QUOTE' "
        "WHEN '시' THEN 'POEM' WHEN '짧은 글' THEN 'STORY' "
        "WHEN '소설' THEN 'STORY' WHEN 'MINDFULNESS' THEN 'STORY' "
        "ELSE category END"
    )
    op.alter_column("passages", "title", existing_type=sa.String(100), nullable=False)
    op.alter_column("passages", "difficulty", existing_type=sa.String(16), nullable=False)
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("passages")}
    if "ix_passages_difficulty" not in indexes:
        op.create_index("ix_passages_difficulty", "passages", ["difficulty", "is_active"])


def downgrade() -> None:
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("passages")}
    if "ix_passages_difficulty" in indexes:
        op.drop_index("ix_passages_difficulty", table_name="passages")
    columns = _columns()
    for name in ("cover_image_url", "summary", "difficulty_is_custom", "difficulty", "title"):
        if name in columns:
            op.drop_column("passages", name)
