# 서버 실행 및 API 등록

import logging
import re
import time
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.database import SessionLocal, engine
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
from app.routers import covers as covers_router
from app.models import Setting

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
app.include_router(covers_router.router)
app.include_router(letter_requests_router.router)
app.include_router(letters_router.router)
app.include_router(moderation_router.router)
app.include_router(notifications_router.router)
app.include_router(admin_router.router)
app.include_router(admin_reviews_router.router)
app.include_router(admin_content_router.router)
app.include_router(admin_reports_router.router)

_SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)
_min_app_version_lock = Lock()
_min_app_version_value: str | None = None
_min_app_version_expires_at = 0.0


def _semver_parts(value: str):
    match = _SEMVER_RE.fullmatch(value)
    if not match:
        return None
    core = tuple(int(match.group(i)) for i in (1, 2, 3))
    prerelease = match.group(4)
    return core, prerelease


def _semver_lt(left: str, right: str) -> bool:
    left_parts = _semver_parts(left)
    right_parts = _semver_parts(right)
    if left_parts is None or right_parts is None:
        raise ValueError("Invalid semantic version")
    if left_parts[0] != right_parts[0]:
        return left_parts[0] < right_parts[0]
    left_pre, right_pre = left_parts[1], right_parts[1]
    if left_pre is None:
        return False
    if right_pre is None:
        return True
    left_ids, right_ids = left_pre.split("."), right_pre.split(".")
    for a, b in zip(left_ids, right_ids):
        if a == b:
            continue
        a_num, b_num = a.isdigit(), b.isdigit()
        if a_num and b_num:
            return int(a) < int(b)
        if a_num != b_num:
            return a_num
        return a < b
    return len(left_ids) < len(right_ids)


def _minimum_app_version() -> str | None:
    global _min_app_version_value, _min_app_version_expires_at
    now = time.monotonic()
    if now < _min_app_version_expires_at:
        return _min_app_version_value
    with _min_app_version_lock:
        now = time.monotonic()
        if now < _min_app_version_expires_at:
            return _min_app_version_value
        with SessionLocal() as db:
            row = db.get(Setting, "min_app_version")
            _min_app_version_value = row.value.strip() if row is not None and row.value.strip() else None
        _min_app_version_expires_at = now + 60
        return _min_app_version_value


@app.middleware("http")
async def enforce_minimum_app_version(request: Request, call_next):
    if not request.url.path.startswith("/api/v1/"):
        return await call_next(request)
    app_version = request.headers.get("X-App-Version")
    # Header rollout is additive: clients that do not send it remain compatible.
    if app_version is None:
        return await call_next(request)
    if _semver_parts(app_version) is None:
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "INVALID_FORMAT", "message": "X-App-Version은 semver 형식이어야 합니다."}},
        )
    minimum = _minimum_app_version()
    if minimum is not None:
        if _semver_parts(minimum) is None:
            logger.error("Invalid min_app_version setting")
        elif _semver_lt(app_version, minimum):
            return JSONResponse(
                status_code=426,
                content={"error": {"code": "UPDATE_REQUIRED", "message": "새 버전으로 업데이트해 주세요"}},
            )
    return await call_next(request)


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
            content={"data": {"available": False, "reason": "INVALID_FORMAT"}},
        )
    elif path == "/api/v1/users/me/profile" and method == "PATCH":
        error = ApiError("INVALID_FORMAT", "입력한 프로필 정보를 확인해 주세요.", status=400)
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
