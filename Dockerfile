# 토독 백엔드 컨테이너 이미지 (개발/운영 공용)
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 의존성 먼저 설치(레이어 캐시)
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 앱 소스
COPY . .
RUN chmod +x docker-entrypoint.sh

EXPOSE 8000

# 마이그레이션 적용 후 서버 기동
ENTRYPOINT ["./docker-entrypoint.sh"]
