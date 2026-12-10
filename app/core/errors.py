# 공통 에러 코드 · 예외 · 핸들러
# OpenAPI v0.2 ApiError.code enum(19개) + 운영자 전용(FORBIDDEN·ALREADY_DECIDED·DUPLICATE_VERSION).
# 실패 응답 형식: { "error": { "code", "message", "details"? } }

from __future__ import annotations

from typing import Any, Optional

from fastapi import Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError


# code → HTTP status
ERROR_STATUS: dict[str, int] = {
    "AUTH_EXPIRED": 401,
    "CONSENT_REQUIRED": 422,
    "NICKNAME_BANNED": 409,
    "NICKNAME_DUPLICATE": 409,
    "SANCTIONED": 403,
    "UPDATE_REQUIRED": 426,
    "INVALID_FORMAT": 400,
    "SERVER_ERROR": 500,
    "UPLOAD_DAILY_LIMIT": 409,
    "TEXT_TOO_LONG": 400,
    "TEXT_BLOCKED": 422,
    "REQUEST_COOLDOWN": 409,
    "REQUEST_CLOSED": 409,
    "RECORDING_TOO_LONG": 400,
    "LETTER_DAILY_LIMIT": 409,
    "STAMP_REQUIRED": 400,
    "LETTER_EXPIRED": 410,
    "BOOKMARK_FULL": 409,
    "CONTENT_UNAVAILABLE": 410,
    "ALREADY_REPORTED": 409,
    "FORBIDDEN": 403,
    "ONBOARDING_REQUIRED": 403,
    # 운영자 전용 (openapi_admin_moderation v0.1)
    "ALREADY_DECIDED": 409,
    "DUPLICATE_VERSION": 409,
}

# 사용자 노출 기본 문구(MoSCoW 문구표 기준). 라우터에서 message로 덮어쓸 수 있음.
DEFAULT_MESSAGE: dict[str, str] = {
    "AUTH_EXPIRED": "다시 로그인해 주세요",
    "CONSENT_REQUIRED": "필수 약관에 동의해 주세요",
    "NICKNAME_BANNED": "다른 닉네임을 써주세요",
    "NICKNAME_DUPLICATE": "이미 있는 닉네임이에요",
    "SANCTIONED": "제한 기간에는 이용할 수 없어요",
    "UPDATE_REQUIRED": "새 버전으로 업데이트해 주세요",
    "INVALID_FORMAT": "입력 형식을 확인해 주세요",
    "SERVER_ERROR": "잠시 문제가 생겼어요. 다시 시도해 주세요",
    "UPLOAD_DAILY_LIMIT": "오늘은 충분히 읽어주셨어요. 내일 또 만나요",
    "TEXT_TOO_LONG": "글자 수를 확인해 주세요",
    "TEXT_BLOCKED": "이 내용은 보낼 수 없어요. 이름 · 계좌 · 송금 관련 내용은 적을 수 없어요",
    "REQUEST_COOLDOWN": "잠시 뒤에 다시 요청할 수 있어요",
    "REQUEST_CLOSED": "마감된 요청이에요",
    "RECORDING_TOO_LONG": "조금만 더 짧게 읽어볼까요?",
    "LETTER_DAILY_LIMIT": "오늘은 충분히 보내주셨어요",
    "STAMP_REQUIRED": "우표를 골라 붙여주세요",
    "LETTER_EXPIRED": "사라진 편지예요",
    "BOOKMARK_FULL": "가장 오래된 북마크 1개가 삭제돼요",
    "CONTENT_UNAVAILABLE": "더 이상 볼 수 없는 콘텐츠예요",
    "ALREADY_REPORTED": "이미 신고한 대상이에요",
    "FORBIDDEN": "권한이 없어요",
    "ONBOARDING_REQUIRED": "약관 동의와 프로필 설정을 먼저 완료해 주세요",
    "ALREADY_DECIDED": "이미 처리된 항목이에요",
    "DUPLICATE_VERSION": "이미 있는 버전이에요",
}


class AppError(Exception):
    """앱 공통 에러. code는 ERROR_STATUS의 키여야 한다."""

    def __init__(
        self,
        code: str,
        message: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
        status: Optional[int] = None,
    ) -> None:
        self.code = code
        self.message = message or DEFAULT_MESSAGE.get(code, code)
        self.details = details
        self.status = status or ERROR_STATUS.get(code, 400)
        super().__init__(self.message)


# Keep a single exception type across app and operator routers.
ApiError = AppError


def _error_body(code: str, message: str, details: Optional[dict[str, Any]]) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        err["details"] = details
    return {"error": err}


def register_error_handlers(app) -> None:
    @app.exception_handler(AppError)
    async def _app_error_handler(request: Request, exc: AppError):  # noqa: ANN001
        return JSONResponse(
            status_code=exc.status,
            content=_error_body(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError):  # noqa: ANN001
        # 요청 형식 오류는 공통 TEXT_TOO_LONG 류가 아닌 일반 검증 실패로 400 처리.
        return JSONResponse(
            status_code=400,
            content=_error_body("SERVER_ERROR", "요청 형식이 올바르지 않아요",
                                {"fields": [e.get("loc") for e in exc.errors()]}),
        )

    @app.exception_handler(Exception)
    async def _unhandled_handler(request: Request, exc: Exception):  # noqa: ANN001
        return JSONResponse(
            status_code=500,
            content=_error_body("SERVER_ERROR", DEFAULT_MESSAGE["SERVER_ERROR"], None),
        )
