# 운영자 API 요청 바디 스키마 (banned-words · request-examples · settings)

from __future__ import annotations

from datetime import datetime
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


# ---------------- Day 2 ----------------
class ReviewRejectBody(BaseModel):
    reason_code: str = Field(alias="reasonCode")
    memo: Optional[str] = None
    model_config = ConfigDict(populate_by_name=True)


class PassageUpsert(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    text: str
    category: str
    title: Optional[str] = Field(default=None, max_length=100)
    mood: Optional[str] = None
    difficulty: Optional[str] = Field(default=None, max_length=16)
    summary: Optional[str] = Field(default=None, max_length=255)
    cover_image_url: Optional[str] = Field(default=None, alias="coverImageUrl", max_length=2048)
    # Optional additive field: keeps the existing admin contract compatible while
    # allowing the app's required passage provenance to be managed.
    source: Optional[str] = Field(default=None, max_length=255)
    is_active: bool = Field(default=True, alias="isActive")


class StampUpsert(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    name: str
    image_key: str = Field(alias="imageKey")
    is_active: bool = Field(default=True, alias="isActive")
    sort_order: int = Field(default=0, alias="sortOrder")


class PolicyUpsert(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    version: str
    title: str
    content: str
    is_required: bool = Field(alias="isRequired")
    effective_at: datetime = Field(alias="effectiveAt")


class ReportDecisionBody(BaseModel):
    decision: str   # NO_ISSUE / ACTIONED
    memo: Optional[str] = None
