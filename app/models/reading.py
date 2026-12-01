"""Passage and reading domain models (integrated ERD)."""

import uuid

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, Text, desc, func, text
from sqlalchemy.dialects.postgresql import UUID

from app.database import Base


class Passage(Base):
    __tablename__ = "passages"
    __table_args__ = (Index("idx_passages_filter", "category", "mood", "is_active"),)

    id = Column(BigInteger, primary_key=True)
    text = Column(String(500), nullable=False)
    category = Column(String(20), nullable=False)
    mood = Column(String(20), nullable=True)
    source = Column(String(255), nullable=False)
    max_record_sec = Column(Integer, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Reading(Base):
    __tablename__ = "readings"
    __table_args__ = (
        CheckConstraint("duration_sec > 0", name="ck_readings_duration_positive"),
        CheckConstraint("status IN ('REVIEWING','PUBLISHED','REJECTED','WITHDRAWN')", name="ck_readings_status"),
        Index("idx_readings_feed", "status", desc("published_at")),
        Index("idx_readings_passage", "passage_id", "status", desc("published_at")),
        Index("idx_readings_daily", "user_id", "created_at"),
    )

    id = Column(BigInteger, primary_key=True)
    public_id = Column(UUID(as_uuid=True), nullable=False, unique=True, default=uuid.uuid4)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    passage_id = Column(BigInteger, ForeignKey("passages.id"), nullable=False)
    audio_key = Column(String(255), nullable=False)
    duration_sec = Column(Integer, nullable=False)
    stt_text = Column(Text, nullable=True)
    status = Column(String(16), nullable=False, default="REVIEWING", server_default="REVIEWING")
    is_hidden = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    reject_reason_code = Column(String(32), nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    deleted_at = Column(DateTime(timezone=True), nullable=True)


class SttJob(Base):
    __tablename__ = "stt_jobs"
    __table_args__ = (
        CheckConstraint("target_type IN ('READING','LETTER')", name="ck_stt_jobs_target_type"),
        CheckConstraint("status IN ('PENDING','RUNNING','DONE','FAILED')", name="ck_stt_jobs_status"),
        CheckConstraint("attempt_count BETWEEN 0 AND 3", name="ck_stt_jobs_attempt_count"),
        Index("idx_stt_jobs_run", "status", "next_run_at"),
        Index("idx_stt_jobs_target", "target_type", "target_id"),
    )

    id = Column(BigInteger, primary_key=True)
    target_type = Column(String(8), nullable=False)
    target_id = Column(BigInteger, nullable=False)
    status = Column(String(10), nullable=False, default="PENDING", server_default="PENDING")
    attempt_count = Column(Integer, nullable=False, default=0, server_default="0")
    next_run_at = Column(DateTime(timezone=True), nullable=True)
    locked_at = Column(DateTime(timezone=True), nullable=True)
    rtzr_job_id = Column(String(128), nullable=True)
    error_code = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    finished_at = Column(DateTime(timezone=True), nullable=True)
