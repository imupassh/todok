"""Shared RTZR/STT adapter and registration helpers for readings and letters."""

from __future__ import annotations

from functools import lru_cache
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import SttJob


class SttProvider(Protocol):
    def transcribe(self, audio_url: str) -> str: ...


class PermanentSttError(Exception):
    pass


def _urlopen(request, timeout: int):
    import urllib.error
    import urllib.request

    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code in {400, 401, 403, 404, 415, 422}:
            raise PermanentSttError(f"RTZR_HTTP_{exc.code}") from exc
        raise


class MockSttProvider:
    def transcribe(self, audio_url: str) -> str:
        return ""


class RTZRProvider:
    """Small stdlib client for RTZR batch transcription (submit and poll)."""

    base_url = "https://openapi.vito.ai"

    def __init__(self) -> None:
        import os
        self.client_id = os.getenv("RTZR_CLIENT_ID")
        self.client_secret = os.getenv("RTZR_CLIENT_SECRET")
        self._token: str | None = None
        self._token_expires = 0

    def _auth_token(self) -> str:
        import json
        import time
        import urllib.parse
        import urllib.request

        if not self.client_id or not self.client_secret:
            raise RuntimeError("RTZR_CLIENT_ID and RTZR_CLIENT_SECRET are required")
        if self._token and time.time() < self._token_expires - 1800:
            return self._token
        data = urllib.parse.urlencode({
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }).encode()
        request = urllib.request.Request(
            f"{self.base_url}/v1/authenticate", data=data,
            headers={"Accept": "application/json"}, method="POST",
        )
        with _urlopen(request, timeout=20) as response:
            payload = json.loads(response.read())
        self._token = payload["access_token"]
        self._token_expires = int(payload.get("expire_at", time.time() + 21600))
        return self._token

    def submit(self, audio: bytes, content_type: str = "audio/mp4") -> str:
        import json
        import uuid
        import urllib.request

        boundary = f"todok-{uuid.uuid4().hex}"
        parts = [
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"reading.mp4\"\r\nContent-Type: {content_type}\r\n\r\n".encode(),
            audio,
            f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"config\"\r\nContent-Type: application/json\r\n\r\n".encode(),
            json.dumps({"model_name": "sommers", "domain": "GENERAL"}).encode(),
            f"\r\n--{boundary}--\r\n".encode(),
        ]
        request = urllib.request.Request(
            f"{self.base_url}/v1/transcribe", data=b"".join(parts),
            headers={"Authorization": f"Bearer {self._auth_token()}",
                     "Content-Type": f"multipart/form-data; boundary={boundary}",
                     "Accept": "application/json"}, method="POST",
        )
        with _urlopen(request, timeout=60) as response:
            payload = json.loads(response.read())
        return payload["id"]

    def result(self, job_id: str) -> dict:
        import json
        import urllib.request

        request = urllib.request.Request(
            f"{self.base_url}/v1/transcribe/{job_id}",
            headers={"Authorization": f"Bearer {self._auth_token()}",
                     "Accept": "application/json"},
        )
        with _urlopen(request, timeout=30) as response:
            return json.loads(response.read())


@lru_cache(maxsize=1)
def get_provider():
    import os
    from app.config import is_development
    if os.getenv("RTZR_MOCK", "true" if is_development() else "false").lower() == "true":
        return MockSttProvider()
    return RTZRProvider()


def register_stt_job(db: Session, target_type: str, target_id: int) -> SttJob:
    if target_type not in {"READING", "LETTER"}:
        raise ValueError("target_type must be READING or LETTER")
    job = SttJob(target_type=target_type, target_id=target_id, status="PENDING", attempt_count=0)
    db.add(job)
    db.flush()
    return job


def enqueue(db: Session, target_type: str, target_id: int) -> SttJob | None:
    """Develop-compatible alias for the shared job registration interface."""
    if target_type not in {"READING", "LETTER"}:
        raise ValueError("target_type must be READING or LETTER")
    if db.execute(text("SELECT to_regclass('stt_jobs')")).scalar() is None:
        return None
    return register_stt_job(db, target_type, target_id)
