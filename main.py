# 서버 실행 및 API 등록

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.database import engine
from app.services.background import lifespan
from app.api import ApiError, error_body
from app.core.errors import register_error_handlers
from app.routers import letter_requests as letter_requests_router
from app.routers import letters as letters_router
from app.routers import moderation as moderation_router
from app.routers import notifications as notifications_router
from app.routers import admin as admin_router
from app.routers import admin_reviews as admin_reviews_router
from app.routers import admin_content as admin_content_router
from app.routers import admin_reports as admin_reports_router
from app.routers.auth import router as auth_router
from app.routers.users import router as users_router
from app.routers.readings import router as readings_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("todok")

app = FastAPI(
    title="토독 API",
    description="토독 백엔드 API 문서",
    version="1.0.0",
    lifespan=lifespan,
)
register_error_handlers(app)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(readings_router)
app.include_router(letter_requests_router.router)
app.include_router(letters_router.router)
app.include_router(moderation_router.router)
app.include_router(notifications_router.router)
app.include_router(admin_router.router)
app.include_router(admin_reviews_router.router)
app.include_router(admin_content_router.router)
app.include_router(admin_reports_router.router)


@app.exception_handler(ApiError)
async def handle_api_error(_request: Request, exc: ApiError):
    return JSONResponse(status_code=exc.status, content=error_body(exc))


@app.exception_handler(Exception)
async def handle_unexpected_error(_request: Request, exc: Exception):
    logger.error(
        "Unhandled API error",
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "SERVER_ERROR",
                "message": "요청을 처리하지 못했습니다.",
            }
        },
    )


@app.exception_handler(RequestValidationError)
async def handle_request_validation(request: Request, _exc: RequestValidationError):
    path = request.url.path
    method = request.method
    if path in {"/api/v1/auth/kakao", "/api/v1/auth/refresh", "/api/v1/auth/logout"}:
        error = ApiError("AUTH_EXPIRED", "다시 로그인해 주세요.", status=401)
    elif path == "/api/v1/users/me/consents":
        error = ApiError("CONSENT_REQUIRED", "필수 약관에 동의해 주세요.", status=422)
    elif path == "/api/v1/nicknames/availability" and method == "GET":
        return JSONResponse(
            status_code=200,
            content={"data": {"available": False, "reason": "BANNED"}},
        )
    elif path == "/api/v1/users/me/profile" and method == "PATCH":
        error = ApiError("NICKNAME_BANNED", "입력한 프로필 정보를 확인해 주세요.", status=409)
    elif path.startswith("/api/v1/policies/") and method == "GET":
        error = ApiError("CONTENT_UNAVAILABLE", "현재 제공 중인 약관이 없습니다.", status=404)
    else:
        # OpenAPI has no INVALID_REQUEST code. Preserve the common error
        # envelope and include field locations using an existing code.
        error = ApiError(
            "SERVER_ERROR",
            "요청 형식이 올바르지 않습니다.",
            details={"fields": [e.get("loc") for e in _exc.errors()]},
            status=400,
        )
    return JSONResponse(status_code=error.status, content=error_body(error))

@app.get("/")
def read_root():
    return {"message": "토독 백엔드 서버 정상 작동"}


@app.get("/health/db")
def check_db():
    # 데이터베이스 연결 상태 확인
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"database": "connected"}
