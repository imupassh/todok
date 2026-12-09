# 낭독 문장 표지 이미지 중계 (Q3-2)
# 비공개 S3(todok/public/covers/*.png)를 앱이 읽어 **영구·공개 URL**로 내려준다.
# passages.coverImageUrl = https://<host>/api/v1/passages/covers/<name>.png
# 인증 불필요(이미지 태그가 호출). 장기 캐시.

from __future__ import annotations

import re

from fastapi import APIRouter, Response

from app.api import ApiError
from app.services import storage

router = APIRouter(prefix="/api/v1")

_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,40}\.png$")


@router.get("/passages/covers/{name}")
def get_passage_cover(name: str):
    if not _NAME.match(name):
        raise ApiError("CONTENT_UNAVAILABLE", "표지를 찾을 수 없습니다.", status=404)
    key = f"todok/public/covers/{name}"
    try:
        data = storage.read_audio(key)  # 임의 객체 bytes 로드
    except Exception as exc:  # noqa: BLE001
        raise ApiError("CONTENT_UNAVAILABLE", "표지를 찾을 수 없습니다.", status=404) from exc
    if not data:
        raise ApiError("CONTENT_UNAVAILABLE", "표지를 찾을 수 없습니다.", status=404)
    return Response(
        content=data,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )
