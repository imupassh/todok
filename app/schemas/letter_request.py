# 편지 요청 API 요청 바디 스키마
# 글자 수 제한은 TEXT_TOO_LONG 에러 코드를 주기 위해 서비스에서 검사한다(여기서 max_length 강제 안 함).

from __future__ import annotations

from pydantic import BaseModel


class LetterRequestCheckBody(BaseModel):
    title: str
    content: str


class LetterRequestCreateBody(BaseModel):
    title: str
    content: str
