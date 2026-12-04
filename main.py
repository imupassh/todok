# 서버 실행 및 API 등록

from fastapi import FastAPI
from sqlalchemy import text

from app.database import engine
from app.core.errors import register_error_handlers
from app.routers import letter_requests as letter_requests_router
from app.routers import letters as letters_router
from app.routers import moderation as moderation_router
from app.routers import notifications as notifications_router
from app.routers import admin as admin_router
from app.routers import admin_reviews as admin_reviews_router
from app.routers import admin_content as admin_content_router
from app.routers import admin_reports as admin_reports_router

app = FastAPI(
    title="토독 API",
    description="토독 백엔드 API 문서",
    version="1.0.0",
)

# 공통 에러 핸들러 (성공 {data} / 실패 {error:{code,message,details}})
register_error_handlers(app)

# 라우터 등록 (경로 접두사 /api/v1 은 각 라우터에 포함)
app.include_router(letter_requests_router.router)
app.include_router(letters_router.router)
app.include_router(moderation_router.router)
app.include_router(notifications_router.router)
app.include_router(admin_router.router)
app.include_router(admin_reviews_router.router)
app.include_router(admin_content_router.router)
app.include_router(admin_reports_router.router)


@app.get("/")
def read_root():
    return {"message": "토독 백엔드 서버 정상 작동"}


@app.get("/health/db")
def check_db():
    # 데이터베이스 연결 상태 확인
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"database": "connected"}
