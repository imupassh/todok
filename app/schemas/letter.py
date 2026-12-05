# 편지 보내기 관련 요청 바디 (개발자 2 앱 API)

from __future__ import annotations

from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field


class LetterUploadUrlRequest(BaseModel):
    request_id: UUID = Field(alias="requestId")
    duration_sec: int = Field(alias="durationSec")          # 최대 30(서비스에서 검증)
    content_type: Optional[str] = Field(default="audio/mp4", alias="contentType")
    file_size: Optional[int] = Field(default=None, alias="fileSize")

    model_config = {"populate_by_name": True}


class LetterCreateRequest(BaseModel):
    request_id: UUID = Field(alias="requestId")
    audio_key: str = Field(alias="audioKey")
    stamp_id: UUID = Field(alias="stampId")
    duration_sec: int = Field(alias="durationSec")

    model_config = {"populate_by_name": True}


class LetterReactionBody(BaseModel):
    reaction_type: str = Field(alias="reactionType")

    model_config = {"populate_by_name": True}


class LetterBookmarkBody(BaseModel):
    replace_oldest: bool = Field(default=False, alias="replaceOldest")

    model_config = {"populate_by_name": True}
