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
