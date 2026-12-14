# 토독(Todok) 백엔드

낭독과 편지를 주고받는 모바일 앱 **토독**의 백엔드 API 서버입니다.
사용자는 글귀를 **낭독**해 목소리로 공유하고, 서로에게 음성 **편지**를 요청·전달하며,
운영자는 신고·검수를 처리합니다. FastAPI + PostgreSQL 기반이며 Docker 한 벌로 기동됩니다.

- **Framework**: FastAPI (Starlette / Uvicorn)
- **DB**: PostgreSQL 13+ (`UUID`, `JSONB`, `gen_random_uuid()` 사용)
- **ORM / 마이그레이션**: SQLAlchemy 2.x + Alembic
- **런타임**: Python 3.12
- **외부 연동**: 카카오 로그인 · AWS S3(음성 저장) · RTZR(STT) · FCM(푸시) — 모두 Mock 모드 지원

---

## 주요 기능

| 도메인 | 설명 | 라우터 |
| --- | --- | --- |
| 인증 | 카카오 로그인, JWT 발급·갱신(refresh token), 로그아웃 | `auth` |
| 사용자 | 프로필·닉네임, 약관 동의, 알림 설정, 탈퇴 | `users` |
| 낭독 | 글귀 낭독 녹음 업로드(S3) → STT 검수 → 피드 공개·북마크·응원 | `readings` |
| 표지(커버) | 낭독/편지 표지 이미지 | `covers` |
| 편지 요청 | 음성 편지 요청 생성, 마감(24h)·마감 임박·쿨다운·0통 처리 | `letter-requests` |
| 편지 | 요청에 대한 음성 편지 녹음·제출·STT 문안 검수·전달, 우편함 | `letters` |
| 신고/검수 | 콘텐츠 신고, 공용 검수 큐(금지어·원문 대조·무음) | `moderation` |
| 알림 | FCM 푸시, 알림 조회·보관 정책 | `notifications` |
| 운영자 | 콘텐츠·검수·신고 관리, 약관(policy) 관리 | `admin*` |

모든 앱 API는 `/api/v1/` 하위에 있으며, 외부 노출 자원(`readings`·`letters`·`letter_requests`)은
순번 id가 아닌 `public_id(UUID)`로 식별합니다.

### 설계 참고

백그라운드 처리는 두 갈래로 나뉩니다.

- **재시도성 작업 큐**(`job_queue`): 탈퇴 처리, S3 삭제, FCM 발송 등
- **주기성 스케줄러**(`background` 워커): 편지 마감·0통 소프트 삭제·열람 24h 소멸 등

상세 설계(ERD, 교차 리뷰 확정 사항 D-1~D-19, API 명세)는 [`docs/`](docs/)를 참고하세요.

- API 명세: [`docs/api/통합API_v1.0.md`](docs/api/통합API_v1.0.md), OpenAPI YAML
- ERD / 스키마: [`docs/erd/`](docs/erd/)
- 배포 가이드: [`docs/deploy/README.md`](docs/deploy/README.md)

---

## 빠른 시작 (Docker)

가장 간단한 방법이며, DB 마이그레이션·시드까지 자동으로 수행됩니다.

```bash
# 1) 환경변수 준비 (실제 키가 없으면 Mock으로 기동됨)
cp .env.example .env     # JWT_SECRET_KEY, S3/카카오/RTZR/FCM 키 등 채우기(선택)

# 2) 빌드 + 기동 (DB 헬스체크 → 마이그레이션 → 시드 → 서버 순)
docker compose up --build -d

# 3) 상태 확인
curl http://localhost:8000/health/db     # {"database":"connected"}
```

- Swagger UI: <http://localhost:8000/docs>
- `KAKAO_AUTH_MODE=mock`, `S3_MOCK/RTZR_MOCK/FCM_MOCK=true`가 기본이라 **외부 키 없이도 기동**됩니다.
- `RUN_SEED=true`(기본)면 최초 기동 시 settings·금지어·우표·샘플 글·테스트 계정이 들어갑니다(멱등).
- DB 데이터는 `pgdata` 볼륨에 유지됩니다.

## 로컬 실행 (Docker 없이)

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env            # DATABASE_URL을 로컬 PostgreSQL에 맞게 수정
alembic upgrade head            # 마이그레이션 적용
python -m scripts.seed          # (선택) 초기 데이터 시드

uvicorn main:app --reload       # http://localhost:8000
```

> 참고: `requirements.txt`의 `uvloop`는 Linux에서만 빌드됩니다. Windows 로컬에서 설치 이슈가 있으면 해당 패키지를 제외하거나 Docker/WSL을 사용하세요.

---

## 환경변수

`.env.example`를 복사해 사용합니다. 주요 항목:

| 변수 | 필수 | 설명 |
| --- | --- | --- |
| `DATABASE_URL` | ✅ | `postgresql+psycopg://user:pass@host:5432/db` |
| `APP_ENV` | - | `development` / `production` |
| `JWT_SECRET_KEY` | ✅(운영) | **운영 배포 시 반드시 변경** (32바이트 이상 랜덤) |
| `KAKAO_AUTH_MODE` | - | `mock` 또는 실연동 |
| `KAKAO_REST_API_KEY` / `KAKAO_ADMIN_KEY` / `KAKAO_APP_ID` | 실연동 시 | 카카오 로그인 |
| `S3_MOCK`, `S3_BUCKET`, `AWS_*`, `AWS_REGION` | 음성 업로드 시 | S3 비공개 버킷 |
| `RTZR_MOCK`, `RTZR_CLIENT_ID`, `RTZR_CLIENT_SECRET` | STT 실연동 시 | RTZR STT |
| `FCM_MOCK`, `FCM_CREDENTIALS_JSON` | 푸시 실발송 시 | FCM 푸시 |
| `ENABLE_BACKGROUND_WORKERS`, `BACKGROUND_WORKER_INTERVAL_SECONDS` | - | 주기성 배치 실행 |
| `READING_MAX_FILE_SIZE_BYTES`, `READING_ALLOWED_CONTENT_TYPES` | - | 녹음 업로드 제약 |
| `INSTITUTION_INVITE_CODES` | - | 기관 초대 코드 |

전체 목록은 [`.env.example`](.env.example)를 참고하세요.

---

## 프로젝트 구조

```
.
├── main.py                 # FastAPI 앱 진입점, 라우터 등록, 미들웨어/에러 핸들러
├── app/
│   ├── api.py, config.py    # 공통 API 유틸, 설정
│   ├── core/                # 에러, 페이지네이션, 응답, 보안, 시간 유틸
│   ├── database.py          # 엔진/세션
│   ├── models/              # SQLAlchemy 모델 (users, readings, letters, ...)
│   ├── routers/             # API 엔드포인트 (auth, users, readings, letters, admin, ...)
│   ├── schemas/             # Pydantic 스키마
│   └── services/            # 도메인 로직 (STT, 저장소, 알림, 검수, 쿨다운, 배치 등)
├── migrations/             # Alembic 마이그레이션
├── scripts/                # seed, 글귀 임포트 등
├── tests/                  # pytest
├── docs/                   # API 명세 · ERD · 배포 가이드 · 약관
├── Dockerfile, docker-compose.yml, docker-entrypoint.sh
└── requirements.txt, alembic.ini
```

---

## 테스트

```bash
pytest
```

---

## 배포 (AWS EC2 요약)

1. EC2(Ubuntu) 생성 → 보안그룹 8000(또는 80/443) 오픈
2. Docker/Compose 설치 → 레포 clone
3. `.env`에 운영 값 주입 (**`JWT_SECRET_KEY` 필수 변경**, S3/카카오/RTZR/FCM 키)
4. `docker compose up --build -d`
5. (권장) 앞단에 Nginx/ALB + 도메인 + HTTPS 연결
6. 운영자 토큰으로 완성본 약관(policy) 반영 — 상세는 [`docs/deploy/README.md`](docs/deploy/README.md)

---

## 헬스 체크

| 엔드포인트 | 설명 |
| --- | --- |
| `GET /` | 서버 생존 확인 |
| `GET /health/db` | DB 연결 확인 |
| `GET /docs` | Swagger UI |
