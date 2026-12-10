# 편지 도메인 모델 (개발자 2)
# 통합 ERD v1.2 기준. 공개 식별자는 public_id(UUID, D-2), 내부 ID/FK는 BIGINT.

import uuid

from sqlalchemy import (
    BigInteger, Column, Integer, String, Boolean, DateTime, Text,
    ForeignKey, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import UUID

from app.database import Base


class Stamp(Base):
    __tablename__ = "stamps"

    id = Column(BigInteger, primary_key=True, index=True)
    public_id = Column(UUID(as_uuid=True), unique=True, nullable=False, default=uuid.uuid4)
    name = Column(String(50), nullable=False)
    image_key = Column(String(255), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class RequestExample(Base):
    # 편지 요청 예시 문구 칩 (운영자 A-10 관리 / 앱 ExampleChip 노출)
    __tablename__ = "request_examples"

    id = Column(BigInteger, primary_key=True, index=True)
    public_id = Column(UUID(as_uuid=True), unique=True, nullable=False, default=uuid.uuid4)
    text = Column(String(100), nullable=False)
    sort_order = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class LetterRequest(Base):
    __tablename__ = "letter_requests"

    id = Column(BigInteger, primary_key=True, index=True)
    public_id = Column(UUID(as_uuid=True), unique=True, nullable=False, default=uuid.uuid4)
    requester_id = Column(BigInteger, ForeignKey("users.id"), nullable=False, index=True)
    title = Column(String(10), nullable=False)
    content = Column(String(100), nullable=False)  # 2026-12-11 50→100(팀 결정)
    # REVIEWING / PUBLISHED / REJECTED / CLOSING / CLOSED / EXPIRED / COMPLETED(B-5)
    status = Column(String(16), nullable=False, default="REVIEWING", index=True)
    letter_count = Column(Integer, nullable=False, default=0)  # 전달 완료 답장 수(B-4 replyCount)
    reject_reason = Column(String(255), nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    # E-1 답장 정원(3명) 충족 시각 + 완료 팝업 확인 여부(C-4)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    completion_acknowledged = Column(Boolean, nullable=False, default=False)
    # REQUEST_EXPIRING 마감 임박 알림 1회 발송 플래그(작업 ⑥ notify_expiring_requests)
    expiring_notified_at = Column(DateTime(timezone=True), nullable=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Letter(Base):
    __tablename__ = "letters"

    id = Column(BigInteger, primary_key=True, index=True)
    public_id = Column(UUID(as_uuid=True), unique=True, nullable=False, default=uuid.uuid4)
    sender_id = Column(BigInteger, ForeignKey("users.id"), nullable=False, index=True)
    request_id = Column(BigInteger, ForeignKey("letter_requests.id"), nullable=False, index=True)
    stamp_id = Column(BigInteger, ForeignKey("stamps.id"), nullable=False)
    audio_key = Column(String(255), nullable=False)
    duration_sec = Column(Integer, nullable=False)
    stt_text = Column(Text, nullable=True)
    # REVIEWING / PUBLISHED / REJECTED / WITHDRAWN
    status = Column(String(16), nullable=False, default="REVIEWING", index=True)
    reject_reason_code = Column(String(32), nullable=True)  # B-9 반려 사유 코드(발신자 노출)
    submitted_at = Column(DateTime(timezone=True), server_default=func.now())  # L-04 마감 비교
    delivered_at = Column(DateTime(timezone=True), nullable=True)
    # E-2 보낸 편지 30개 보관: 넘친 오래된 편지는 발신자 목록에서 내림(soft)
    sender_pruned_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Mailbox(Base):
    __tablename__ = "mailbox"

    id = Column(BigInteger, primary_key=True, index=True)
    recipient_id = Column(BigInteger, ForeignKey("users.id"), nullable=False, index=True)
    letter_id = Column(BigInteger, ForeignKey("letters.id"), nullable=False, unique=True)
    # UNREAD / READ / BURNED / EXPIRED
    status = Column(String(12), nullable=False, default="UNREAD")
    opened_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)  # opened_at + 24h
    created_at = Column(DateTime(timezone=True), server_default=func.now())  # 도착 시각
    deleted_at = Column(DateTime(timezone=True), nullable=True)


class LetterBookmark(Base):
    __tablename__ = "letter_bookmarks"
    __table_args__ = (UniqueConstraint("user_id", "letter_id", name="uq_letter_bookmark"),)

    id = Column(BigInteger, primary_key=True, index=True)
    user_id = Column(BigInteger, ForeignKey("users.id"), nullable=False, index=True)
    letter_id = Column(BigInteger, ForeignKey("letters.id"), nullable=False)
    direction = Column(String(8), nullable=False)  # RECEIVED / SENT
    created_at = Column(DateTime(timezone=True), server_default=func.now())
