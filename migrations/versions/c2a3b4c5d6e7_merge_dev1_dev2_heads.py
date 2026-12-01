"""Merge the developer 1 and developer 2 schema histories.

Revision ID: c2a3b4c5d6e7
Revises: 1f0a2b3c4d5e, b1f2c3d4e5f6
"""

from typing import Sequence, Union


revision: str = "c2a3b4c5d6e7"
down_revision: Union[str, Sequence[str], None] = (
    "1f0a2b3c4d5e",
    "b1f2c3d4e5f6",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
