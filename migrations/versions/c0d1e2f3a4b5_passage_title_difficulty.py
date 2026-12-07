"""passages: title·difficulty 컬럼 추가 (A-06, 프론트 낭독 글 계약 정합)

Revision ID: c0d1e2f3a4b5
Revises: b9c0d1e2f3a4
Create Date: 2026-12-08 00:00:00.000000

프론트(안드로이드) 낭독 글 목록이 title(제목)·difficulty(난이도)를 요구함.
 - passages.title: 작품/출처 제목(선택)
 - passages.difficulty: EASY/NORMAL/HARD (공백 제외 글자수 기준 자동 산정, 운영자 수정 가능)
category는 한글값에서 QUOTE/POEM/STORY 코드로 전환하나, 컬럼 타입(varchar)은 동일해
스키마 변경 없이 데이터 재매핑으로 처리한다(별도 데이터 스크립트). 멱등하게 작성.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c0d1e2f3a4b5"
down_revision: Union[str, Sequence[str], None] = "b9c0d1e2f3a4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return column in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if not _has_column("passages", "title"):
        op.add_column("passages", sa.Column("title", sa.String(length=255), nullable=True))
    if not _has_column("passages", "difficulty"):
        op.add_column("passages", sa.Column("difficulty", sa.String(length=20), nullable=True))


def downgrade() -> None:
    if _has_column("passages", "difficulty"):
        op.drop_column("passages", "difficulty")
    if _has_column("passages", "title"):
        op.drop_column("passages", "title")
