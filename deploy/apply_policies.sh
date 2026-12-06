#!/bin/sh
# 약관(개인정보처리방침·이용약관) 완성본을 서버에 반영.
# 토큰은 커밋 금지 — 실행 시 인자로만 전달.
#
# 사용: sh deploy/apply_policies.sh <BASE_URL> <운영자_토큰>
#   예: sh deploy/apply_policies.sh https://api.todok.example.com eyJhbGciOi...
set -e

BASE_URL="${1:?사용법: apply_policies.sh <BASE_URL> <운영자_토큰>}"
TOKEN="${2:?운영자 토큰이 필요합니다}"
DIR="$(CDPATH= cd "$(dirname "$0")/../docs/policies" && pwd)"

for TYPE in PRIVACY TERMS; do
  LOWER=$(echo "$TYPE" | tr 'A-Z' 'a-z')
  FILE="$DIR/${LOWER}_put_body.json"
  echo "[policies] PUT $TYPE  <-  $FILE"
  curl -fsS -X PUT "$BASE_URL/api/v1/admin/policies/$TYPE" \
    -H "Authorization: Bearer $TOKEN" \
    -H "Content-Type: application/json" \
    --data-binary @"$FILE"
  echo "  -> OK"
done
echo "[policies] 완료. 앱에서 현재본(is_current) 교체 확인."
