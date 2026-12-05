# 약관/정책 본문 (PRIVACY · TERMS)

운영자 약관 교체 API(`PUT /api/v1/admin/policies/{type}`)로 반영할 **완성본 v1.1**.
현재 서버에는 임시 시드(v1.0)만 있으므로, 서버 배포 후 운영자 토큰으로 아래 두 요청을 호출해 교체한다.

| type | 본문 | 요청 바디 |
| --- | --- | --- |
| PRIVACY | `privacy_v1.1.md` | `privacy_put_body.json` |
| TERMS | `terms_v1.1.md` | `terms_put_body.json` |

## 적용 방법

```bash
curl -X PUT "{BASE_URL}/api/v1/admin/policies/PRIVACY" \
  -H "Authorization: Bearer {운영자_토큰}" \
  -H "Content-Type: application/json" \
  --data-binary @docs/policies/privacy_put_body.json

curl -X PUT "{BASE_URL}/api/v1/admin/policies/TERMS" \
  -H "Authorization: Bearer {운영자_토큰}" \
  -H "Content-Type: application/json" \
  --data-binary @docs/policies/terms_put_body.json
```

새 버전(v1.1)을 올리면 같은 type의 기존 현재본(`is_current`)이 자동 해제되고 새 버전이 현재본이 된다.
공고 2026-12-05 / 시행 2026-12-12.

## 확정값
- 운영 주체: 안무서운회사(카카오임팩트 프로젝트)
- 가입: 만 14세 이상, 무료
- 카카오 수집 범위: 회원 식별자만
- 보호책임자: 박나현 / barknahyeon03@gmail.com
- 수탁사: 주식회사 카카오 · 주식회사 리턴제로 · Amazon Web Services, Inc. · Google LLC

## 확인 필요
- STT 보유기간: 본 문서는 ERD v1.0 D-14(원본 콘텐츠 수명과 동일, 즉시 파기) 기준.
  「백엔드 결정내용」의 "STT 30일 보관(신고 대비)"과 상충 → 실제 구현 확인 후 다르면 제3조 수정.
