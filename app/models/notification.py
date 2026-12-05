# 인앱 알림(notifications) 모델 — C-2·C-3·E-3
#
# 알림 목록은 설정과 무관하게 항상 저장(E-4). FCM 실발송은 설정으로 제어(개발자 1 전송 계층).
# type 값은 12/5 백엔드 결정표(REPLY_ARRIVED / REQUEST_COMPLETED / ... / NOTICE) 기준.
# targetId 는 앱 화면 이동용 대상의 공개 UUID 문자열(없으면 null).

import uuid

from sqlalchemy import BigInteger, Column, String, Boolean, DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID

from app.database import Base


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(BigInteger, primary_key=True, index=True)
    public_id = Column(UUID(as_uuid=True), unique=True, nullable=False, default=uuid.uuid4)
    user_id = Column(BigInteger, ForeignKey("users.id"), nullable=False, index=True)
    type = Column(String(32), nullable=False)
    title = Column(String(100), nullable=False)
    message = Column(String(255), nullable=False)
    target_id = Column(String(64), nullable=True)   # 대상 공개 UUID 문자열
    is_read = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
