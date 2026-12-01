# S3 스토리지 모듈 (서명 URL · Object Key)
#
# [도메인 경계] S3 모듈은 본래 개발자 1이 Day 2 정오에 인도한다. 개발자 2의
# POST /letters/upload-url·검수용 재생 URL이 그 전부터 동작하도록, 합의된 시그니처로
# 얇은 인터페이스를 둔다. boto3·AWS 자격증명이 있으면 실제 presigned URL을 만들고,
# 없으면(개발 초기/테스트) Mock URL을 돌려준다. 개발자 1의 실제 모듈이 들어오면 내부만 교체.
#
# Object Key 규칙 (합의): todok/{readings|letters}/{user_id}/{uuid}

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

_REGION = os.getenv("AWS_REGION", "ap-northeast-2")
_BUCKET = os.getenv("S3_BUCKET", "todok-dev")
_PUT_TTL = int(os.getenv("S3_UPLOAD_URL_TTL_SECONDS", "900"))  # 15분


def _client():
    """자격증명이 있을 때만 boto3 클라이언트. 없으면 None(Mock)."""
    if not os.getenv("AWS_ACCESS_KEY_ID"):
        return None
    try:
        import boto3  # 지연 import: 미설치 환경에서도 Mock로 동작
    except ImportError:
        return None
    return boto3.client("s3", region_name=_REGION)


def build_object_key(kind: str, user_id: int) -> str:
    """kind: 'readings' | 'letters'. 예: todok/letters/12/<uuid>"""
    return f"todok/{kind}/{user_id}/{uuid.uuid4()}"


def presigned_put(key: str, content_type: Optional[str] = None, ttl: int = _PUT_TTL) -> dict:
    """업로드용 PUT 서명 URL. 반환: uploadUrl·audioKey·method·headers·expiresAt."""
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=ttl)).isoformat()
    headers = {"Content-Type": content_type} if content_type else {}
    client = _client()
    if client is None:
        url = f"https://{_BUCKET}.s3.{_REGION}.amazonaws.com/{key}?mock=put"
    else:
        params = {"Bucket": _BUCKET, "Key": key}
        if content_type:
            params["ContentType"] = content_type
        url = client.generate_presigned_url("put_object", Params=params, ExpiresIn=ttl)
    return {
        "uploadUrl": url,
        "audioKey": key,
        "method": "PUT",
        "headers": headers,
        "expiresAt": expires_at,
    }


def presigned_get(key: str, ttl: int = 300) -> str:
    """재생·검수용 GET 서명 URL. 기본 만료 음성 길이+여유 상당(호출자가 ttl 지정)."""
    client = _client()
    if client is None:
        return f"https://{_BUCKET}.s3.{_REGION}.amazonaws.com/{key}?mock=get"
    return client.generate_presigned_url(
        "get_object", Params={"Bucket": _BUCKET, "Key": key}, ExpiresIn=ttl
    )
