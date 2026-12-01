"""Notification preferences, device tokens and asynchronous job queue."""

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB

from app.database import Base


class NotificationSettings(Base):
    __tablename__ = "notification_settings"

    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    reaction_enabled = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    letter_enabled = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    notice_enabled = Column(Boolean, nullable=False, default=True, server_default=text("true"))


class PushToken(Base):
    __tablename__ = "push_tokens"
    __table_args__ = (UniqueConstraint("token", name="uq_push_tokens_token"),)

    id = Column(BigInteger, primary_key=True)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token = Column(String(255), nullable=False)
    platform = Column(String(10), nullable=False, default="ANDROID")
    device_id = Column(String(100), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class JobQueue(Base):
    __tablename__ = "job_queue"
    __table_args__ = (
        CheckConstraint("status IN ('PENDING','RUNNING','DONE','FAILED')", name="ck_job_queue_status"),
        CheckConstraint("attempts >= 0", name="ck_job_queue_attempts"),
        Index("idx_job_queue_run", "status", "run_at"),
    )

    id = Column(BigInteger, primary_key=True)
    job_type = Column(String(40), nullable=False)
    payload = Column(JSONB, nullable=True)
    status = Column(String(10), nullable=False, default="PENDING", server_default="PENDING")
    run_at = Column(DateTime(timezone=True), server_default=func.now())
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    locked_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
