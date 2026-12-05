# 신고 · 제재 · 금지어 · 검수 큐 모델 (개발자 2)
# 다형 참조는 (target_type, target_id) 패턴(D-6), DB FK 없이 앱 레벨 무결성.

import uuid

from sqlalchemy import (
    BigInteger, Column, String, Boolean, DateTime, Text,
    ForeignKey, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.database import Base


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        UniqueConstraint("reporter_id", "target_type", "target_id", name="uq_report_once"),
    )

    id = Column(BigInteger, primary_key=True, index=True)
    public_id = Column(UUID(as_uuid=True), unique=True, nullable=False, default=uuid.uuid4)  # B-12 reportId(UUID)
    reporter_id = Column(BigInteger, ForeignKey("users.id"), nullable=False, index=True)
    target_type = Column(String(8), nullable=False)   # READING / LETTER / REQUEST(B-12)
    target_id = Column(BigInteger, nullable=False)
    reason_code = Column(String(32), nullable=False)
    detail = Column(String(100), nullable=True)        # B-12 신고 상세(ETC 자유 입력, 앱 ≤60자)
    status = Column(String(10), nullable=False, default="PENDING")   # PENDING / RESOLVED
    resolution = Column(String(10), nullable=True)                   # NO_ISSUE / ACTIONED
    resolved_by = Column(BigInteger, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    resolved_at = Column(DateTime(timezone=True), nullable=True)


class Sanction(Base):
    # D-8: 탈퇴해도 보존 → users에 FK/cascade 걸지 않음(논리 참조).
    __tablename__ = "sanctions"

    id = Column(BigInteger, primary_key=True, index=True)
    user_id = Column(BigInteger, nullable=False, index=True)
    level = Column(String(16), nullable=False)   # WITHDRAW / WARNING / UPLOAD_BLOCK
    report_id = Column(BigInteger, ForeignKey("reports.id"), nullable=True)
    reason = Column(String(255), nullable=True)
    starts_at = Column(DateTime(timezone=True), server_default=func.now())
    ends_at = Column(DateTime(timezone=True), nullable=True)   # UPLOAD_BLOCK 해제 일시
    created_by = Column(BigInteger, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class BannedWord(Base):
    __tablename__ = "banned_words"

    id = Column(BigInteger, primary_key=True, index=True)
    pattern = Column(String(255), nullable=False)
    type = Column(String(10), nullable=False)   # WORD / PHISHING
    is_regex = Column(Boolean, nullable=False, default=False)
    created_by = Column(BigInteger, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ReviewQueue(Base):
    # D-5: STT 글자는 대상(readings/letters)의 stt_text 조인, 여기 저장 안 함.
    __tablename__ = "review_queue"

    id = Column(BigInteger, primary_key=True, index=True)
    target_type = Column(String(8), nullable=False)   # REQUEST / READING / LETTER
    target_id = Column(BigInteger, nullable=False)
    queue_type = Column(String(6), nullable=False)    # TEXT / VOICE
    status = Column(String(10), nullable=False, default="PENDING")  # PENDING/APPROVED/REJECTED
    filter_result = Column(JSONB, nullable=True)       # 금지어·원문대조·무음 결과
    assigned_admin_id = Column(BigInteger, nullable=True)
    decided_by = Column(BigInteger, nullable=True)
    reject_reason = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())  # 대기시간 지표
    decided_at = Column(DateTime(timezone=True), nullable=True)
