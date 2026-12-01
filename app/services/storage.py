"""Private S3 audio storage and signed URL helpers."""

import re
import uuid
from datetime import datetime, timedelta, timezone

from app.config import get_setting, is_development

MAX_AUDIO_BYTES = 25 * 1024 * 1024
ALLOWED_AUDIO_TYPES = {"audio/mp4"}
_KEY_RE = re.compile(r"^todok/(readings|letters)/([0-9]+)/([0-9a-f-]{36})$")


def new_audio_key(kind: str, user_id: int) -> str:
    if kind not in {"readings", "letters"}:
        raise ValueError("unsupported audio domain")
    return f"todok/{kind}/{user_id}/{uuid.uuid4()}"


def validate_audio_key(key: str, kind: str, user_id: int) -> bool:
    match = _KEY_RE.fullmatch(key)
    if not match or match.group(1) != kind or int(match.group(2)) != user_id:
        return False
    try:
        return str(uuid.UUID(match.group(3))) == match.group(3)
    except ValueError:
        return False


def validate_upload_metadata(content_type: str | None, file_size: int | None) -> None:
    allowed = {value.strip() for value in get_setting("READING_ALLOWED_CONTENT_TYPES", "audio/mp4").split(",") if value.strip()}
    max_bytes = int(get_setting("READING_MAX_FILE_SIZE_BYTES", str(MAX_AUDIO_BYTES)))
    if content_type is not None and content_type not in allowed:
        raise ValueError("unsupported audio content type")
    if file_size is not None and (file_size < 1 or file_size > max_bytes):
        raise ValueError("audio file size is outside the allowed range")


def _s3_client():
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError("boto3 dependency is required for S3 mode") from exc
    return boto3.client("s3", region_name=get_setting("AWS_REGION", "ap-northeast-2"))


def _mock_enabled() -> bool:
    return get_setting("S3_MOCK", "true" if is_development() else "false").lower() == "true"


def presigned_put(key: str, content_type: str = "audio/mp4") -> tuple[str, dict[str, str], datetime]:
    ttl = int(get_setting("S3_UPLOAD_URL_TTL_SECONDS", "900"))
    expires = datetime.now(timezone.utc) + timedelta(seconds=ttl)
    bucket = get_setting("S3_BUCKET")
    if _mock_enabled():
        return f"https://s3-mock.invalid/{key}?expires={int(expires.timestamp())}", {"Content-Type": content_type}, expires
    if not bucket:
        raise RuntimeError("S3_BUCKET must be configured")
    client = _s3_client()
    url = client.generate_presigned_url(
        "put_object", Params={"Bucket": bucket, "Key": key, "ContentType": content_type}, ExpiresIn=ttl
    )
    return url, {"Content-Type": content_type}, expires


def presigned_get(key: str, expires_in: int = 300) -> str:
    bucket = get_setting("S3_BUCKET")
    if _mock_enabled():
        return f"https://s3-mock.invalid/{key}?read=1"
    if not bucket:
        raise RuntimeError("S3_BUCKET must be configured")
    return _s3_client().generate_presigned_url(
        "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=expires_in
    )


def verify_uploaded_audio(key: str, content_type: str | None, file_size: int | None) -> None:
    """Validate actual uploaded object metadata; local mock skips external S3."""
    if _mock_enabled():
        return
    bucket = get_setting("S3_BUCKET")
    if not bucket:
        raise RuntimeError("S3_BUCKET must be configured")
    try:
        metadata = _s3_client().head_object(Bucket=bucket, Key=key)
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
    if file_size and actual_size != file_size:
        raise ValueError("uploaded size differs from request")
