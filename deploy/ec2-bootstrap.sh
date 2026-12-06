#!/bin/sh
# EC2(Ubuntu) 부트스트랩: Docker + Compose 플러그인 + git 설치.
# 사용: EC2 user-data 에 붙이거나, SSH 접속 후 `sudo sh deploy/ec2-bootstrap.sh` 실행.
# (비밀키는 여기 넣지 않는다. .env 는 배포 런북 참고.)
set -e

# t3.micro(1GB) 등 저메모리에서 Docker 빌드 OOM 방지용 2GB swap
if [ ! -f /swapfile ]; then
  echo "[bootstrap] 2GB swap 생성"
  fallocate -l 2G /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=2048
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "[bootstrap] apt 업데이트 및 기본 패키지"
apt-get update
apt-get install -y ca-certificates curl git gnupg

echo "[bootstrap] Docker 공식 저장소 등록"
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
chmod a+r /etc/apt/keyrings/docker.gpg
. /etc/os-release
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
  > /etc/apt/sources.list.d/docker.list

echo "[bootstrap] Docker 엔진 + compose 플러그인 설치"
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

# 기본 사용자(ubuntu)를 docker 그룹에 추가 — sudo 없이 docker 사용
TARGET_USER="${SUDO_USER:-ubuntu}"
usermod -aG docker "$TARGET_USER" || true

systemctl enable --now docker

echo "[bootstrap] 완료. docker 그룹 적용을 위해 한 번 재로그인(exit 후 재접속) 하세요."
echo "[bootstrap] 버전: $(docker --version) / $(docker compose version)"
