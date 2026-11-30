# 운영자 API 요청 바디 스키마 (banned-words · request-examples · settings)

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class BannedWordCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    pattern: str
    type: str  # WORD / PHISHING
    is_regex: bool = Field(default=False, alias="isRegex")


class RequestExampleCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    text: str
    sort_order: int = Field(default=0, alias="sortOrder")


class RequestExampleUpdate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    text: Optional[str] = None
    sort_order: Optional[int] = Field(default=None, alias="sortOrder")


class SettingItem(BaseModel):
    key: str
    value: str


class SettingsUpdate(BaseModel):
    items: list[SettingItem]
