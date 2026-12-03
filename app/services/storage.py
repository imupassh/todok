"""Shared private-S3 helpers used by reading and letter flows."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone

from app.config import get_setting, is_development

MAX_AUDIO_BYTES = 25 * 1024 * 1024
_KEY_RE = re.compile(r"^todok/(readings|letters)/([0-9]+)/([0-9a-f-]{36})$")


def validate_audio_key(key: str, kind: str, user_id: int) -> bool:
    match = _KEY_RE.fullmatch(key)
    if not match or match.group(1) != kind or int(match.group(2)) != user_id:
        return False
    try:
        return str(uuid.UUID(match.group(3))) == match.group(3)
    except ValueError:
        return False


def build_object_key(kind: str, user_id: int) -> str:
    if kind not in {"readings", "letters"} or user_id < 1:
        raise ValueError("unsupported audio owner")
    return f"todok/{kind}/{user_id}/{uuid.uuid4()}"


new_audio_key = build_object_key


def validate_upload_metadata(content_type: str | None, file_size: int | None) -> None:
    allowed = {
        item.strip()
        for item in get_setting("READING_ALLOWED_CONTENT_TYPES", "audio/mp4").split(",")
        if item.strip()
    }
    maximum = int(get_setting("READING_MAX_FILE_SIZE_BYTES", str(MAX_AUDIO_BYTES)))
    if content_type and content_type not in allowed:
        raise ValueError("unsupported audio content type")
    if file_size is not None and (file_size < 1 or file_size > maximum):
        raise ValueError("audio file size is outside the allowed range")


def _mock_enabled() -> bool:
    value = get_setting("S3_MOCK")
    if value is not None:
        return value.lower() == "true"
    return is_development()


def _bucket() -> str:
    bucket = get_setting("S3_BUCKET")
    if not bucket:
        raise RuntimeError("S3_BUCKET must be configured")
    return bucket


def _client():
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError("boto3 dependency is required for S3 mode") from exc
    return boto3.client("s3", region_name=get_setting("AWS_REGION", "ap-northeast-2"))


def presigned_put(key: str, content_type: str | None = None, ttl: int | None = None) -> dict:
    ttl = ttl or int(get_setting("S3_UPLOAD_URL_TTL_SECONDS", "900"))
    headers = {"Content-Type": content_type} if content_type else {}
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=ttl)).isoformat()
    if _mock_enabled():
        url = f"https://s3-mock.invalid/{key}?expires={int((datetime.now(timezone.utc) + timedelta(seconds=ttl)).timestamp())}"
    else:
        params = {"Bucket": _bucket(), "Key": key}
        if content_type:
            params["ContentType"] = content_type
        url = _client().generate_presigned_url("put_object", Params=params, ExpiresIn=ttl)
    return {"uploadUrl": url, "audioKey": key, "method": "PUT", "headers": headers, "expiresAt": expires_at}


def presigned_get(key: str, ttl: int = 300) -> str:
    if _mock_enabled():
        return f"https://s3-mock.invalid/{key}?read=1&ttl={ttl}"
    return _client().generate_presigned_url(
        "get_object", Params={"Bucket": _bucket(), "Key": key}, ExpiresIn=ttl
    )


def verify_uploaded_audio(key: str, content_type: str | None, file_size: int | None) -> None:
    if _mock_enabled():
        return
    try:
        metadata = _client().head_object(Bucket=_bucket(), Key=key)
    except Exception as exc:
        response = getattr(exc, "response", {})
        code = str(response.get("Error", {}).get("Code", ""))
        status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if code in {"404", "NoSuchKey", "NotFound"} or status == 404:
            raise ValueError("uploaded audio object does not exist") from exc
        raise RuntimeError("S3 object metadata could not be checked") from exc
    actual_size = int(metadata.get("ContentLength", 0))
    actual_type = metadata.get("ContentType")
    validate_upload_metadata(actual_type, actual_size)
    if content_type and actual_type != content_type:
        raise ValueError("uploaded content type differs from request")
    if file_size is not None and actual_size != file_size:
        raise ValueError("uploaded size differs from request")


def read_audio(key: str) -> bytes:
    """Load an uploaded object for batch transcription. Mock objects have no bytes."""
    if _mock_enabled():
        return b""
    result = _client().get_object(Bucket=_bucket(), Key=key)
    return result["Body"].read()


def delete_audio(key: str) -> None:
    if _mock_enabled():
        return
    _client().delete_object(Bucket=_bucket(), Key=key)


def list_audio_objects(prefix: str, continuation_token: str | None = None) -> dict:
    if _mock_enabled():
        return {"Contents": [], "IsTruncated": False}
    params = {"Bucket": _bucket(), "Prefix": prefix}
    if continuation_token:
        params["ContinuationToken"] = continuation_token
    return _client().list_objects_v2(**params)
