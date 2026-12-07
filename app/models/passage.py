# 낭독 문장(passages) 모델
#
# [도메인 경계] passages 테이블은 본래 개발자 1(낭독) 소유다. 다만 운영자 콘텐츠 관리
# (A-06: 문장 등록·수정·삭제)가 개발자 2 담당이라, 운영자 API가 동작하도록 통합 스키마
# (docs/erd 통합schema v1.1)와 동일한 정의로 dev2가 선행 생성한다.
# 개발자 1은 앱 GET /passages·/meta/filters 구현 시 이 모델을 재사용(중복 생성 금지).

from sqlalchemy import BigInteger, Column, Integer, String, Boolean, DateTime, func

from app.database import Base


class Passage(Base):
    __tablename__ = "passages"

    id = Column(BigInteger, primary_key=True)   # 정수 id 예외, BIGINT per ERD
    text = Column(String(500), nullable=False)
    title = Column(String(100), nullable=False)
    category = Column(String(20), nullable=False)        # 명언/시/소설 등
    mood = Column(String(20), nullable=True)             # 난이도/분위기 축
    difficulty = Column(String(16), nullable=False, default="EASY")
    difficulty_is_custom = Column(Boolean, nullable=False, default=False)
    summary = Column(String(255), nullable=True)
    cover_image_url = Column(String(2048), nullable=True)
    source = Column(String(255), nullable=True)           # 기존 문장 출처 확인 후 채움
    max_record_sec = Column(Integer, nullable=True)      # 글자수 기반 자동 계산(없으면 settings 기본값)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
