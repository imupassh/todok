"""개발 서버 초기 시드 (Day 1)

사용법: 마이그레이션 적용 후
    python -m scripts.seed

- settings 기본값(통합 ERD v1.2)
- 금지어·피싱 패턴, 편지 요청 예시 문구, 우표
- 개발/운영자 테스트 계정. 로그인은 Mock Kakao 토큰 mock:<kakao_id>를 사용한다.
멱등: 이미 있으면 건너뛴다.
"""

from __future__ import annotations

from sqlalchemy import select

from datetime import datetime, timezone

from app.database import SessionLocal
from app.models import BannedWord, Passage, Policy, RequestExample, Setting, Stamp, User
from app.services import passages as passages_svc

SETTINGS = [
    ("daily_upload_limit", "5", "INT", "H-09 하루 낭독 업로드 횟수"),
    ("daily_letter_limit", "7", "INT", "L-04 하루 편지 보내기 횟수(11/21 WF)"),
    ("request_cooldown_hours", "24", "INT", "L-02 편지 요청 쿨다운"),
    ("letter_duration_sec", "30", "INT", "편지 녹음 최대 길이(초)"),
    ("unread_letter_max", "5", "INT", "L-07 안 읽은 편지 최대 수"),
    ("letter_reply_max", "3", "INT", "E-1 편지 요청당 답장 정원"),
    ("letter_bookmark_max", "30", "INT", "L-10 편지 북마크 최대 수"),
    ("opened_letter_ttl_hours", "24", "INT", "L-06 열람 편지 소멸 시간"),
    ("request_publish_ttl_hours", "24", "INT", "요청 게시 유지 시간"),
    ("expired_request_retention_days", "7", "INT", "L-09 0통 요청 소프트 삭제 보관(D-12)"),
    ("request_closing_soon_hours", "6", "INT", "마감 임박 기준 시간(D-13)"),
    ("sanction_retention_days", "365", "INT", "제재 보존 기간(D-15)"),
    ("sanction_block_days", "7", "INT", "A-03 3회 누적 시 올리기 제한 기간(일)"),
    ("reading_chars_per_sec", "3", "INT", "A-06 낭독 속도(글자/초) — maxRecordSec 자동 계산"),
    ("passage_min_record_sec", "30", "INT", "A-06 문장 최소 제한 시간(초)"),
    ("passage_max_record_sec_cap", "300", "INT", "A-06 문장 최대 제한 시간 상한(초)"),
]

# category 코드: QUOTE(명언)/POEM(시)/STORY(소설). difficulty는 글자수로 자동 산정.
PASSAGES = [
    ("천천히 걸어도 괜찮아요. 오늘의 한 걸음이 내일을 만듭니다.", "QUOTE", "위로", "토독 개발용 창작 예문"),
    ("마음이 복잡한 날에는 숨을 고르는 것만으로도 충분해요.", "STORY", "평온", "토독 개발용 창작 예문"),
    ("누군가의 속도와 비교하지 않고 나의 리듬을 지켜도 괜찮습니다.", "STORY", "격려", "토독 개발용 창작 예문"),
]

# 임시 약관 시드 (PM이 실제 약관으로 /admin/policies/{type} 교체)
POLICIES = [
    ("TERMS", "v1.0", "서비스 이용약관", "임시 이용약관 본문입니다.", True),
    ("PRIVACY", "v1.0", "개인정보 처리방침", "임시 개인정보 처리방침 본문입니다.", True),
    ("MARKETING", "v1.0", "마케팅 정보 수신 동의", "임시 마케팅 동의 본문입니다.", False),
]

BANNED_WORDS = [
    ("계좌", "PHISHING", False),
    ("송금", "PHISHING", False),
    ("입금", "PHISHING", False),
    ("보증금", "PHISHING", False),
    (r"\d{2,3}-\d{3,4}-\d{4}", "PHISHING", True),   # 전화번호 패턴
    ("비속어예시", "WORD", False),
]

EXAMPLES = [
    ("오늘 하루도 수고했어요", 1),
    ("내일 발표 잘할 수 있다고 말해줘", 2),
    ("푹 쉬어도 괜찮아요", 3),
    ("당신은 잘하고 있어요", 4),
]

STAMPS = [
    # 이미지 키는 S3 IAM 허용 프리픽스(todok/*) 안에 둔다(그 밖이면 presigned GET이 403).
    ("기본 우표", "todok/stamps/default.png", 1),
    ("별 우표", "todok/stamps/star.png", 2),
    ("하트 우표", "todok/stamps/heart.png", 3),
]

USERS = [
    (900000000001, "개발테스터", "USER"),
    (900000000002, "운영자", "OPERATOR"),
]

def run() -> None:
    db = SessionLocal()
    try:
        for key, value, vtype, desc in SETTINGS:
            if db.get(Setting, key) is None:
                db.add(Setting(key=key, value=value, value_type=vtype, description=desc))

        for pattern, wtype, is_regex in BANNED_WORDS:
            exists = db.execute(
                select(BannedWord).where(BannedWord.pattern == pattern, BannedWord.type == wtype)
            ).scalar_one_or_none()
            if exists is None:
                db.add(BannedWord(pattern=pattern, type=wtype, is_regex=is_regex))

        for text, order in EXAMPLES:
            exists = db.execute(
                select(RequestExample).where(RequestExample.text == text)
            ).scalar_one_or_none()
            if exists is None:
                db.add(RequestExample(text=text, sort_order=order, is_active=True))

        for name, key, order in STAMPS:
            exists = db.execute(select(Stamp).where(Stamp.name == name)).scalar_one_or_none()
            if exists is None:
                db.add(Stamp(name=name, image_key=key, sort_order=order, is_active=True))

        for kakao_id, nickname, role in USERS:
            exists = db.execute(
                select(User).where(User.kakao_id == kakao_id)
            ).scalar_one_or_none()
            if exists is None:
                db.add(User(kakao_id=kakao_id, nickname=nickname, role=role))

        # settings가 먼저 들어가야 maxRecordSec 자동 계산이 올바른 값을 쓴다
        db.flush()

        for ptext, category, mood, source in PASSAGES:
            exists = db.execute(
                select(Passage).where(Passage.text == ptext)
            ).scalar_one_or_none()
            if exists is None:
                db.add(Passage(
                    title=ptext[:100],
                    text=ptext, category=category, mood=mood,
                    difficulty=passages_svc.difficulty_for_text(ptext),
                    source=source,
                    max_record_sec=passages_svc.compute_max_record_sec(db, ptext),
                    is_active=True,
                ))
            elif not exists.source:
                # Existing development seeds remain visible only with honest provenance.
                exists.source = source
            if exists is not None:
                exists.title = exists.title or ptext[:100]
                if exists.category not in passages_svc.PASSAGE_CATEGORIES:
                    exists.category = category
                exists.difficulty = exists.difficulty or passages_svc.difficulty_for_text(ptext)

        for ptype, version, title, content, required in POLICIES:
            exists = db.execute(
                select(Policy).where(Policy.type == ptype, Policy.version == version)
            ).scalar_one_or_none()
            if exists is None:
                current = db.execute(
                    select(Policy.id).where(Policy.type == ptype, Policy.is_current.is_(True))
                ).scalar_one_or_none()
                if current is None:
                    db.add(Policy(
                        type=ptype, version=version, title=title, content=content,
                        is_required=required, is_current=True,
                        effective_at=datetime.now(timezone.utc),
                    ))

        db.commit()
        print("seed 완료")
    finally:
        db.close()


if __name__ == "__main__":
    run()
