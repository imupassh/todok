from sqlalchemy import BigInteger, Column, DateTime, String, func

from app.database import Base


class WithdrawnUser(Base):
    __tablename__ = "withdrawn_users"

    id = Column(BigInteger, primary_key=True)
    kakao_hash = Column(String(64), nullable=False, unique=True)
    withdrawn_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    retain_until = Column(DateTime(timezone=True), nullable=True)
