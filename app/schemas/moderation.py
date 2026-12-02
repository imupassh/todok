# 신고 요청 바디 (공용)

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field


class ReportCreateRequest(BaseModel):
    target_type: str = Field(alias="targetType")   # READING / LETTER
    target_id: UUID = Field(alias="targetId")
    reason_code: str = Field(alias="reasonCode")

    model_config = {"populate_by_name": True}
