# 토독 개발 서버 배포 런북 (AWS EC2 서울)

복붙 위주 절차. `{...}`는 본인 값으로 교체. 담당: 개발자 2(나현).
사전조건: PR #6까지 머지된 `develop`(단일 alembic head), AWS 계정, 도메인(선택).

---

## 1. EC2 인스턴스 생성 (AWS 콘솔)

- 리전: **ap-northeast-2 (서울)**
- AMI: **Ubuntu Server 24.04 LTS**
- 타입: **t3.small** 이상 권장(빌드 메모리)
- 키페어: 새로 생성 후 `.pem` 다운로드(SSH용)
- **보안 그룹(인바운드)**:
  - SSH `22` ← 내 IP
  - HTTP `80` ← 0.0.0.0/0
  - HTTPS `443` ← 0.0.0.0/0
  - (임시 직접 접속 시) `8000` ← 내 IP — HTTPS 붙이면 닫기
- 스토리지: 20GB 이상

> (선택) **user-data**에 `deploy/ec2-bootstrap.sh` 내용을 붙여 넣으면 부팅 시 Docker가 자동 설치됩니다.

## 2. 접속 & Docker 설치

```bash
chmod 400 {키페어}.pem
ssh -i {키페어}.pem ubuntu@{EC2_PUBLIC_IP}

# 레포 클론 (private면 PAT 또는 deploy key 사용)
git clone -b develop https://github.com/imupassh/todok.git
cd todok

# Docker 설치 (user-data로 이미 했으면 생략)
sudo sh deploy/ec2-bootstrap.sh
exit            # docker 그룹 적용 위해 재접속
ssh -i {키페어}.pem ubuntu@{EC2_PUBLIC_IP}
cd todok
```

## 3. 환경변수(.env) 작성

```bash
cp .env.example .env
nano .env
```
최소 설정(변수명은 `.env.example`·코드와 동일해야 함):
- `JWT_SECRET_KEY` → **반드시 임의의 긴 값으로 변경**(예: `openssl rand -hex 32`)
- 카카오 실연동: `KAKAO_AUTH_MODE=real` + `KAKAO_REST_API_KEY`, `KAKAO_ADMIN_KEY`, `KAKAO_APP_ID` (준비 전이면 `mock` 유지)
- S3 업로드: `S3_MOCK=false` + `S3_BUCKET`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`
- STT 실연동: `RTZR_MOCK=false` + `RTZR_CLIENT_ID`, `RTZR_CLIENT_SECRET` (준비 전이면 `true` 유지)
- 푸시 실연동: `FCM_MOCK=false` + `FCM_CREDENTIALS_JSON` (준비 전이면 `true` 유지)

> `DATABASE_URL`은 compose가 자동 주입하므로 .env에서 비워둬도 됨(컨테이너 내부 postgres 사용).
> 외부 RDS를 쓰려면 .env의 `DATABASE_URL`을 RDS 주소로 지정(compose가 그 값을 우선 사용).

## 4. 기동

```bash
docker compose up --build -d
docker compose logs -f app      # alembic upgrade head → uvicorn 로그 확인(Ctrl+C로 빠져나옴)

# 상태 확인
curl http://localhost:8000/health/db     # {"database":"connected"}
```
- 최초 기동 시 `RUN_SEED=true`(기본)로 settings·우표·샘플 글·테스트 계정이 들어감.
- 외부에서 임시 확인: `http://{EC2_PUBLIC_IP}:8000/docs`

## 5. (권장) 도메인 + Nginx + HTTPS

```bash
sudo apt-get install -y nginx
sudo cp deploy/nginx-todok.conf /etc/nginx/sites-available/todok
sudo ln -sf /etc/nginx/sites-available/todok /etc/nginx/sites-enabled/todok
sudo nano /etc/nginx/sites-available/todok   # server_name 을 내 도메인으로
sudo nginx -t && sudo systemctl reload nginx

# 도메인 A레코드 → EC2 퍼블릭 IP 연결 후:
sudo apt-get install -y certbot python3-certbot-nginx
sudo certbot --nginx -d {내도메인}
```
HTTPS 적용 후 보안그룹에서 `8000` 인바운드는 닫는다.

## 6. 팀 공유 (A-1)

- base URL: `https://{내도메인}` (또는 임시 `http://{EC2_IP}:8000`)
- Swagger: `{base}/docs` · OpenAPI: `{base}/openapi.json`

## 7. 약관 반영

운영자 토큰 확보 후(운영자 계정 로그인 → access token):
```bash
sh deploy/apply_policies.sh https://{내도메인} {운영자_토큰}
```
→ 개인정보처리방침·이용약관이 임시본(v1.0) → 완성본(v1.1)으로 교체됨.

---

## 운영 명령 모음

```bash
docker compose ps                 # 상태
docker compose logs -f app        # 로그
docker compose restart app        # 앱만 재시작
git pull && docker compose up --build -d   # 새 버전 배포(마이그레이션 자동 적용)
docker compose down               # 중지(데이터 볼륨 pgdata는 유지)
```

## 문제 해결

- **`alembic upgrade head` 실패(multiple heads)**: develop이 PR #6 이후 상태인지 확인(`alembic heads`가 1개여야 함).
- **DB 연결 실패**: `docker compose logs db`로 postgres 기동 확인, healthcheck 통과 대기.
- **카카오 로그인 401**: `KAKAO_MOCK`/키 확인. 키 없으면 `KAKAO_MOCK=true`로 Mock 로그인.
- **음성 업로드 실패**: S3 버킷/권한/리전(ap-northeast-2) 확인.

---

## 부록 A. passages 스키마 재정합 (⚠️ 1회성, 다음 배포 전 필수)

> **대상**: dev2가 먼저 올린 passage title/difficulty(마이그레이션 id `c0d1e2f3a4b5`, 구버전 DDL)가
> **이미 적용된 개발 서버**에, dev1 정본(`c0d1e2f3a4b5_add_passage_catalog_fields`, 같은 id·다른 DDL)이 담긴
> develop/nahyeon을 **처음 배포할 때 딱 한 번**. 이미 정합을 마친 서버/새로 만든 서버에는 불필요.
>
> **왜 필요한가**: alembic은 revision id로 적용 여부를 판단한다. 서버의 `alembic_version`에 `c0d1e2f3a4b5`가
> *dev2 구버전 DDL*로 기록돼 있으면, 그냥 `alembic upgrade head`를 돌려도 같은 id인 dev1 DDL을 **건너뛴다**.
> 그 결과 `difficulty_is_custom`·`summary`·`cover_image_url` 컬럼, title/difficulty `NOT NULL`,
> 인덱스 `ix_passages_difficulty`가 **생성되지 않아** dev1 ORM 쿼리가 500을 낸다.
>
> **원리**: dev1 마이그레이션은 전부 멱등(컬럼/인덱스 존재 검사)이므로, `alembic stamp`로 기록만 부모
> (`b9c0d1e2f3a4`)로 되돌린 뒤 재실행하면 **누락분만** 보강된다(이미 있는 title/difficulty는 건너뜀).

```bash
cd ~/todok

# 0) 안전 백업 (dev이라도 권장)
sudo docker compose exec -T db pg_dump -U todok todok > ~/todok-pre-reconcile-$(date +%Y%m%d-%H%M).sql

# 1) 재정합 '전'의 현재 기록 확인 (예상: c0d1e2f3a4b5)
sudo docker compose exec -T db psql -U todok -d todok -c "SELECT version_num FROM alembic_version;"

# 2) 최신 코드로 전환 + 앱 이미지 재빌드 (아직 새 앱 기동 안 함 → 구버전 앱이 계속 서빙)
git fetch origin
git checkout nahyeon            # PR #10 머지 후라면: git checkout develop
git pull --ff-only origin nahyeon
sudo docker compose build app

# 3) DB 보장 (이미 떠 있으면 no-op)
sudo docker compose up -d db

# 4) 핵심: alembic 기록을 부모로 되돌린 뒤 멱등 마이그레이션 재실행
#    (엔트리포인트를 우회해 alembic만 실행 — 새 이미지의 검증된 마이그레이션 코드 사용)
sudo docker compose run --rm --entrypoint sh app -c "alembic stamp b9c0d1e2f3a4 && alembic upgrade head"

# 5) 앱 정상 기동 (엔트리포인트의 upgrade는 이미 head라 no-op, seed는 멱등)
sudo docker compose up -d app
sudo docker compose logs -f app   # 기동 로그 확인(Ctrl+C)
```

**검증 (아래가 모두 맞아야 완료)**

```bash
# alembic head = d1e2f3a4b5c6
sudo docker compose exec -T db psql -U todok -d todok -c "SELECT version_num FROM alembic_version;"

# 컬럼: title(NOT NULL)·difficulty(NOT NULL)·difficulty_is_custom·summary·cover_image_url 존재
sudo docker compose exec -T db psql -U todok -d todok -c \
  "SELECT column_name,is_nullable,data_type FROM information_schema.columns WHERE table_name='passages' ORDER BY ordinal_position;"

# 인덱스 ix_passages_difficulty 존재
sudo docker compose exec -T db psql -U todok -d todok -c "SELECT indexname FROM pg_indexes WHERE tablename='passages';"

# API 계약 (운영자 토큰 필요)
curl -s https://todok-dev.duckdns.org/api/v1/meta/filters \
  -H "Authorization: Bearer {운영자_토큰}"
```

**주의 / 한계**
- **난이도 값은 재계산되지 않는다.** dev1 백필은 `difficulty IS NULL`인 행만 채운다. 기존 행은 dev2가
  넣은 난이도 기준(공백제외 EASY<60/NORMAL<120/HARD≥120)을 **그대로 유지**한다(dev1 기준 ≤80/≤160와 다름).
  dev1 기준으로 통일하려면 별도 재태깅 스크립트가 필요(현재 `remap_passages.py`는 빈 값만 채움).
- `difficulty_is_custom`은 기존 전 행이 `false`로 채워진다. 시연 G1~G9의 운영자 지정 난이도도 `false`가 되므로,
  이후 운영자 화면에서 그 글을 수정할 때 자동 난이도로 덮일 수 있음(시연엔 영향 거의 없음).
- **롤백**: 문제 시 `~/todok-pre-reconcile-*.sql`로 복원하고, 직전 커밋으로 `git checkout` 후 구버전 이미지로 재기동.

**대안(멱등 DDL 수동 적용)** — stamp가 꺼려지면, 새 앱 기동 전에 아래를 직접 실행해도 동일 결과(그 뒤 `alembic stamp d1e2f3a4b5c6`로 head 고정):
```sql
ALTER TABLE passages ADD COLUMN IF NOT EXISTS difficulty_is_custom boolean NOT NULL DEFAULT false;
ALTER TABLE passages ADD COLUMN IF NOT EXISTS summary varchar(255);
ALTER TABLE passages ADD COLUMN IF NOT EXISTS cover_image_url varchar(2048);
UPDATE passages SET title = left(text,100) WHERE title IS NULL OR btrim(title)='';
ALTER TABLE passages ALTER COLUMN title SET NOT NULL;
ALTER TABLE passages ALTER COLUMN difficulty SET NOT NULL;
CREATE INDEX IF NOT EXISTS ix_passages_difficulty ON passages (difficulty, is_active);
ALTER TABLE users ADD COLUMN IF NOT EXISTS invite_code_registered_at timestamptz;
```
