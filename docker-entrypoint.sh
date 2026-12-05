#!/bin/sh
# 컨테이너 기동: DB 마이그레이션 적용 → (선택) 시드 → uvicorn 실행
set -e

echo "[entrypoint] alembic upgrade head"
alembic upgrade head

if [ "${RUN_SEED:-false}" = "true" ]; then
  echo "[entrypoint] seeding initial data"
  python -m scripts.seed
fi

echo "[entrypoint] starting uvicorn on :${PORT:-8000}"
exec uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}"
