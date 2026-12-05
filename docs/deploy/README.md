# 배포 가이드 (개발 서버)

토독 백엔드를 **Docker 한 벌로 PostgreSQL과 함께** 띄우는 최소 구성이다.
단일 VM(예: AWS EC2 서울 리전)에서 그대로 동작한다. 담당: 개발자 2(나현).

## 구성 요소

| 파일 | 역할 |
| --- | --- |
| `Dockerfile` | 앱 이미지(python:3.12-slim, 의존성 설치 → entrypoint) |
| `docker-entrypoint.sh` | 기동 시 `alembic upgrade head` → (선택)시드 → `uvicorn` |
| `docker-compose.yml` | `db`(postgres:16) + `app` 한 번에 기동 |
| `.dockerignore` | 이미지에서 제외할 파일 |

## 로컬/개발 서버 기동

```bash
# 1) (선택) 실제 키가 있으면 .env 작성 — 없으면 Mock으로 뜬다
cp .env.example .env   # JWT_SECRET, S3/카카오/RTZR 키 등 채우기(선택)

# 2) 빌드 + 기동 (DB 헬스체크 후 앱이 마이그레이션→시드→서버 순으로 시작)
docker compose up --build -d

# 3) 상태 확인
curl http://localhost:8000/health/db     # {"database":"connected"}
# Swagger: http://localhost:8000/docs
```

- 기본값으로 `KAKAO_MOCK=true`, `RTZR_MOCK=true`라 **카카오·STT 실연동 전에도 기동**된다.
- `RUN_SEED=true`(기본)면 최초 기동 시 `scripts.seed`가 돌아 settings·금지어·우표·샘플 글·테스트 계정이 들어간다(멱등).
- DB 데이터는 `pgdata` 볼륨에 유지된다.

## AWS EC2(서울) 배포 요약

1. EC2(Ubuntu) 생성 → 보안그룹 8000(또는 80/443) 오픈
2. Docker/Compose 설치 → 레포 clone
3. `.env`에 운영 값 주입(**JWT_SECRET 필수 변경**, S3/카카오/RTZR 키)
4. `docker compose up --build -d`
5. (권장) 앞단에 Nginx/ALB + 도메인 + HTTPS 연결
6. base URL + `/docs`(Swagger) 링크를 팀에 공유(A-1)

## 환경변수 체크리스트

| 변수 | 필수 | 비고 |
| --- | --- | --- |
| `DATABASE_URL` | ✅ | compose가 자동 주입(`...@db:5432/todok`). 외부 DB 쓰면 교체 |
| `JWT_SECRET` | ✅(운영) | 운영 배포 시 반드시 변경 |
| `KAKAO_MOCK` / `RTZR_MOCK` | - | 실연동 시 `false` + 키 입력(개발자 1) |
| `KAKAO_REST_API_KEY` 등 | 실연동 시 | 카카오 로그인 |
| `AWS_*` / `S3_BUCKET` | 음성 업로드 시 | S3 비공개 버킷(개발자 2) |
| `FCM_CREDENTIALS_JSON` | 푸시 실발송 시 | 개발자 1 전송 계층 |
| `RUN_SEED` | - | 최초 1회 외에는 `false`로 둬도 무방(멱등) |

## 배포 후: 약관 반영

서버 기동 후 운영자 토큰으로 완성본 약관을 교체한다(`docs/policies/` 참조).

```bash
curl -X PUT "{BASE_URL}/api/v1/admin/policies/PRIVACY" -H "Authorization: Bearer {운영자_토큰}" \
  -H "Content-Type: application/json" --data-binary @docs/policies/privacy_put_body.json
curl -X PUT "{BASE_URL}/api/v1/admin/policies/TERMS" -H "Authorization: Bearer {운영자_토큰}" \
  -H "Content-Type: application/json" --data-binary @docs/policies/terms_put_body.json
```

## 참고
- 마이그레이션이 `gen_random_uuid()`·`UUID`·`JSONB`를 사용 → PostgreSQL 13+ 필요(이미지 postgres:16은 코어 내장, 별도 확장 불필요).
- `requirements.txt`의 `uvloop`는 Linux 컨테이너에서 정상 설치된다(Windows 로컬에서만 빌드 이슈).
