# 신고 요청 바디 (공용)

from __future__ import annotations

from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field


class ReportCreateRequest(BaseModel):
    target_type: str = Field(alias="targetType")   # READING / LETTER / REQUEST(B-12)
    target_id: UUID = Field(alias="targetId")
    reason_code: str = Field(alias="reasonCode")
    detail: Optional[str] = Field(default=None, max_length=60, alias="detail")  # B-12 ETC 자유 입력

    model_config = {"populate_by_name": True}
