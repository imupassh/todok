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

from app.database import SessionLocal
from app.models import BannedWord, Passage, RequestExample, Setting, Stamp, User

SETTINGS = [
    ("daily_upload_limit", "5", "INT", "H-09 하루 낭독 업로드 횟수"),
    ("reading_duration_sec", "60", "INT", "낭독 최대 길이(초), 문장별 제한이 없을 때 적용"),
    ("daily_letter_limit", "10", "INT", "L-04 하루 편지 보내기 횟수"),
    ("request_cooldown_hours", "24", "INT", "L-02 편지 요청 쿨다운"),
    ("letter_duration_sec", "30", "INT", "편지 녹음 최대 길이(초)"),
    ("unread_letter_max", "5", "INT", "L-07 안 읽은 편지 최대 수"),
    ("letter_bookmark_max", "30", "INT", "L-10 편지 북마크 최대 수"),
    ("opened_letter_ttl_hours", "24", "INT", "L-06 열람 편지 소멸 시간"),
    ("request_publish_ttl_hours", "24", "INT", "요청 게시 유지 시간"),
    ("expired_request_retention_days", "7", "INT", "L-09 0통 요청 소프트 삭제 보관(D-12)"),
    ("request_closing_soon_hours", "6", "INT", "마감 임박 기준 시간(D-13)"),
    ("sanction_retention_days", "365", "INT", "제재 보존 기간(D-15)"),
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
    ("기본 우표", "stamps/default.png", 1),
    ("별 우표", "stamps/star.png", 2),
    ("하트 우표", "stamps/heart.png", 3),
]

USERS = [
    (900000000001, "개발테스터", "USER"),
    (900000000002, "운영자", "OPERATOR"),
]

PASSAGES = [
    ("천천히 가도 괜찮아요. 멈추지 않는 것이 중요해요.", "ENCOURAGEMENT", "COURAGE", "자체 제작 문장", 60),
    ("오늘의 작은 걸음이 내일의 길이 됩니다.", "ENCOURAGEMENT", "HOPE", "자체 제작 문장", 60),
    ("깊게 숨을 쉬고, 지금 이 순간에 머물러 보세요.", "MINDFULNESS", "CALM", "자체 제작 문장", 60),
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

        for passage_text, category, mood, source, max_record_sec in PASSAGES:
            exists = db.execute(select(Passage).where(Passage.text == passage_text)).scalar_one_or_none()
            if exists is None:
                db.add(Passage(text=passage_text, category=category, mood=mood, source=source,
                               max_record_sec=max_record_sec, is_active=True))

        db.commit()
        print("seed 완료")
    finally:
        db.close()


if __name__ == "__main__":
    run()
