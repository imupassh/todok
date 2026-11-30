"""Small HS256 JWT and refresh-token helpers using only the standard library."""

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from app.config import get_required_setting


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def create_access_token(user_id: int, expires_in: int = 1800) -> str:
    header = _b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64encode(
        json.dumps({"sub": str(user_id), "iat": int(time.time()), "exp": int(time.time()) + expires_in}, separators=(",", ":")).encode()
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    signature = hmac.new(get_required_setting("JWT_SECRET_KEY").encode(), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64encode(signature)}"


def decode_access_token(token: str) -> dict[str, Any]:
    try:
        header, payload, signature = token.split(".")
        signing_input = f"{header}.{payload}".encode("ascii")
        expected = hmac.new(get_required_setting("JWT_SECRET_KEY").encode(), signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64decode(signature)):
            raise ValueError("bad signature")
        claims = json.loads(_b64decode(payload))
        if claims.get("exp", 0) <= int(time.time()):
            raise ValueError("expired")
        return claims
    except Exception as exc:
        raise ValueError("invalid token") from exc


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
