"""Merge the developer 1 Day 2 and developer 2 histories.

Revision ID: f4a5b6c7d8e9
Revises: e4f5a6b7c8d9, e3d4e5f6a7b8
"""

from typing import Sequence

revision = "f4a5b6c7d8e9"
down_revision: Sequence[str] = ("e4f5a6b7c8d9", "e3d4e5f6a7b8")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
