from sqlalchemy import BigInteger, Column, Integer, String, DateTime, Uuid, UniqueConstraint, Index, func, text
from app.database import Base


# 명세서의 users 테이블을 정의한다.
class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("public_id", name="uq_users_public_id"),
        Index("uq_users_nickname_lower", text("lower(nickname)"), unique=True),
    )

    id = Column(BigInteger, primary_key=True, index=True)
    public_id = Column(Uuid(as_uuid=True), nullable=False, server_default=text("gen_random_uuid()"))
    kakao_id = Column(BigInteger, unique=True, nullable=False, index=True)
    nickname = Column(String(10), nullable=True)
    avatar_code = Column(String(20), nullable=True)
    profile_completed_at = Column(DateTime(timezone=True), nullable=True)
    over14_confirmed_at = Column(DateTime(timezone=True), nullable=True)
    invite_code = Column(String(12), unique=True, nullable=True)
    invite_code_registered_at = Column(DateTime(timezone=True), nullable=True)
    last_login_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    role = Column(String(20), nullable=False, default="USER")
    sanction_level = Column(Integer, nullable=False, default=0)
    upload_blocked_until = Column(DateTime(timezone=True), nullable=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
