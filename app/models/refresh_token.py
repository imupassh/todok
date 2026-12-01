
from sqlalchemy import BigInteger, Column, String, DateTime, ForeignKey, Uuid
from app.database import Base


# 사용자의 Refresh Token 관리 정보를 저장한다.
class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id = Column(BigInteger, primary_key=True, index=True)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash = Column(String(64), unique=True, nullable=False)
    family_id = Column(Uuid(as_uuid=True), nullable=False, index=True)
    device_id = Column(String(100), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
