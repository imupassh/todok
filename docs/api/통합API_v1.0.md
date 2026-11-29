# 토독(Todok) 백엔드 API 명세서 v1.0

- 기준: 통합 API 설계 및 ERD v1.0
- Base Path: `/api/v1`
- 인증 방식: Bearer JWT
- 담당: 개발자 1(회원·인증·낭독), 개발자 2(편지·우체통·북마크)

---

## 1. 문서 목적

토독 서비스의 앱 API 규격을 정의한다.

프론트엔드와 백엔드가 동일한 URL, 요청 데이터, 응답 데이터, 인증 및 오류 규칙을 기준으로 개발할 수 있도록 한다.

## 2. 공통 규칙

### 2-1. API 기본 규칙

| 항목 | 규칙 |
|---|---|
| Base Path | `/api/v1` |
| 데이터 형식 | JSON |
| 인증 | Bearer JWT |
| 문자 인코딩 | UTF-8 |
| 시간 형식 | ISO-8601 UTC |
| 외부 자원 ID | UUID (`public_id`) |
| 내부 DB ID | BIGINT |
| 목록 조회 | Cursor Pagination |

모든 앱 API는 로그인이 필요한 것을 기본으로 한다. 공개 접근이 필요한 API가 추가되면 별도로 명시한다.

### 2-2. 성공 응답

모든 성공 응답은 `data` 객체로 감싼다.

```json
{
  "data": {
    "id": "uuid",
    "nickname": "사용자"
  }
}
```

목록 응답은 `meta`를 포함한다.

```json
{
  "data": {
    "items": [],
    "meta": {
      "nextCursor": null
    }
  }
}
```

### 2-3. 오류 응답

```json
{
  "error": {
    "code": "AUTH_EXPIRED",
    "message": "다시 로그인해 주세요",
    "details": {}
  }
}
```

`details`는 오류 상황에 따라 선택적으로 제공한다.

### 2-4. 페이지네이션

| 파라미터 | 설명 | 기본값 |
|---|---|---|
| `cursor` | 다음 페이지 조회 기준값 | 생략 |
| `limit` | 조회 개수 | 20 |
| 최대 limit | 한 번에 조회할 수 있는 최대 개수 | 50 |

응답의 `meta.nextCursor`가 `null`이면 마지막 페이지다.

### 2-5. 시간 규칙

- DB에는 `TIMESTAMPTZ`로 저장한다.
- 서버는 UTC를 기준으로 처리한다.
- API 응답은 ISO-8601 UTC 형식으로 전달한다.
- 화면에 표시할 때는 앱에서 한국 시간(Asia/Seoul)으로 변환한다.

### 2-6. 음성 파일 처리

음성 파일은 백엔드 서버를 거치지 않고 S3와 직접 주고받는다.

1. 백엔드에 업로드 URL 요청
2. 백엔드가 S3 Presigned URL 발급
3. 앱에서 S3로 직접 업로드
4. 업로드 완료 후 백엔드 제출 API 호출
5. 재생 시 백엔드에서 짧은 만료 시간의 스트리밍 URL 발급

업로드 URL 유효시간은 15분으로 한다.

---

## 3. 개발자 1 — 회원 · 인증 · 낭독 API

### 3-1. 인증 및 회원

| Method | Endpoint | 설명 |
|---|---|---|
| POST | `/auth/kakao` | 카카오 로그인 |
| POST | `/auth/refresh` | Access Token 재발급 |
| POST | `/auth/logout` | 로그아웃 |
| GET | `/policies/{type}` | 약관 조회 |
| POST | `/users/me/consents` | 약관 동의 저장 |
| GET | `/nicknames/availability` | 닉네임 중복 확인 |
| PATCH | `/users/me/profile` | 프로필 등록 및 수정 |
| GET | `/users/me` | 내 정보 조회 |
| DELETE | `/users/me` | 회원 탈퇴 |
| GET | `/users/me/notification-settings` | 알림 설정 조회 |
| PATCH | `/users/me/notification-settings` | 알림 설정 변경 |
| PUT | `/users/me/push-token` | 푸시 토큰 등록 및 갱신 |
| DELETE | `/users/me/push-token` | 푸시 토큰 해제 |
| GET | `/users/me/invite-code` | 초대 코드 조회 |
| POST | `/auth/kakao/unlink` | 카카오 연결 해제 처리 |

### 3-2. 낭독

| Method | Endpoint | 설명 |
|---|---|---|
| GET | `/meta/filters` | 낭독 필터 조회 |
| GET | `/passages` | 낭독 문장 목록 조회 |
| POST | `/readings/upload-url` | 낭독 음성 업로드 URL 발급 |
| POST | `/readings` | 낭독 제출 |
| GET | `/readings/feed` | 낭독 피드 조회 |
| GET | `/passages/{id}/readings` | 특정 문장의 낭독 목록 |
| GET | `/readings/{id}/stream-url` | 낭독 재생 URL 발급 |
| PUT | `/readings/{id}/reactions` | 응원 반응 등록 및 변경 |
| DELETE | `/readings/{id}/reactions` | 응원 반응 취소 |
| PUT | `/readings/{id}/bookmark` | 낭독 북마크 등록 |
| DELETE | `/readings/{id}/bookmark` | 낭독 북마크 해제 |
| GET | `/users/me/bookmarks` | 내 낭독 북마크 조회 |
| GET | `/users/me/readings` | 내 낭독 목록 조회 |
| GET | `/users/me/readings/{id}` | 내 낭독 상세 조회 |
| POST | `/users/me/readings/{id}/withdraw` | 낭독 게시 철회 |
| DELETE | `/users/me/readings/{id}` | 내 낭독 삭제 |

---

## 4. 개발자 2 — 편지 · 우체통 · 북마크 API

### 4-1. 편지 요청

| Method | Endpoint | 설명 |
|---|---|---|
| POST | `/letter-requests/check` | 편지 요청 내용 사전 검사 |
| POST | `/letter-requests` | 편지 요청 제출 |
| GET | `/letter-requests` | 읽어줄 편지 요청 목록 |
| GET | `/letter-requests/{id}` | 편지 요청 상세 조회 |
| GET | `/users/me/letter-requests` | 내가 작성한 요청 목록 |

### 4-2. 편지 보내기 및 우체통

| Method | Endpoint | 설명 |
|---|---|---|
| GET | `/stamps` | 우표 목록 조회 |
| POST | `/letters/upload-url` | 편지 음성 업로드 URL 발급 |
| POST | `/letters` | 편지 제출 |
| GET | `/mailbox` | 우체통 조회 |
| POST | `/letters/{id}/open` | 편지 열기 |
| GET | `/letters/{id}/stream-url` | 편지 재생 URL 발급 |
| POST | `/letters/{id}/reactions` | 편지 응원 반응 등록 |

### 4-3. 보낸 편지 및 북마크

| Method | Endpoint | 설명 |
|---|---|---|
| GET | `/users/me/sent-letters` | 보낸 편지 목록 |
| DELETE | `/users/me/sent-letters/{id}` | 보낸 편지 회수 및 삭제 |
| GET | `/users/me/bookmarks` | 편지 북마크 목록 |
| PUT | `/letters/{id}/bookmark` | 편지 북마크 등록 |
| DELETE | `/letters/{id}/bookmark` | 편지 북마크 해제 |

---

## 5. 주요 비즈니스 규칙

### 5-1. 인증

- Access Token 만료 시 `401 AUTH_EXPIRED`를 반환한다.
- 앱은 `/auth/refresh`를 통해 Access Token을 재발급한다.
- Refresh Token은 원문이 아닌 SHA-256 해시로 저장한다.
- Refresh Token 재사용이 감지되면 해당 family 전체를 폐기한다.

### 5-2. 낭독

- 하루 녹음 제출 횟수는 기본 5회다.
- 음성은 S3 비공개 버킷에 저장한다.
- 낭독 제출 후 STT 및 검수 작업을 진행한다.
- 검수 결과에 따라 게시 또는 반려 처리한다.
- 신고자 3명 도달 시 대상 콘텐츠를 임시 비공개 처리한다.

### 5-3. 편지

- 편지 요청 제목은 최대 10자, 내용은 최대 50자다.
- 편지 요청 등록은 24시간 쿨다운을 적용한다.
- 편지 녹음은 최대 30초다.
- 편지 발송은 하루 최대 10통이다.
- 편지 요청은 게시 후 24시간이 지나면 마감 절차를 진행한다.
- 편지를 처음 열면 24시간의 열람 가능 시간이 시작된다.
- 안 읽은 편지는 최대 5개까지 보관한다.
- 편지 북마크는 받은 편지와 보낸 편지를 합산해 최대 30개다.

### 5-4. STT 및 검수

- 낭독과 편지는 공용 `stt_jobs`를 사용한다.
- STT 결과는 각 콘텐츠 테이블의 `stt_text`에 저장한다.
- STT 재시도는 최대 3회로 제한한다.
- 검수 큐에는 STT 결과를 중복 저장하지 않는다.

---

## 6. 주요 오류 코드

| HTTP | Code | 설명 |
|---|---|---|
| 400 | `TEXT_TOO_LONG` | 입력 글자 수 초과 |
| 401 | `AUTH_EXPIRED` | 인증 만료 또는 누락 |
| 403 | `SANCTIONED` | 이용 제재 중 |
| 404 | `NOT_FOUND` | 대상 없음 |
| 409 | `NICKNAME_DUPLICATE` | 닉네임 중복 |
| 409 | `REQUEST_COOLDOWN` | 요청 쿨다운 |
| 409 | `REQUEST_CLOSED` | 마감된 편지 요청 |
| 409 | `LETTER_DAILY_LIMIT` | 편지 발송 횟수 초과 |
| 409 | `BOOKMARK_FULL` | 북마크 저장 한도 초과 |
| 410 | `LETTER_EXPIRED` | 편지 만료 |
| 410 | `CONTENT_UNAVAILABLE` | 콘텐츠 이용 불가 |
| 422 | `TEXT_BLOCKED` | 금지어 또는 피싱 패턴 |
| 422 | `RECORDING_TOO_LONG` | 녹음 시간 초과 |
| 429 | `UPLOAD_DAILY_LIMIT` | 낭독 업로드 횟수 초과 |
| 426 | `UPDATE_REQUIRED` | 앱 업데이트 필요 |
| 500 | `SERVER_ERROR` | 서버 내부 오류 |


