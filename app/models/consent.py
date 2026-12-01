
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from app.database import Base


# 사용자의 약관 동의 내역을 저장한다.
class Consent(Base):
    __tablename__ = "consents"
    __table_args__ = (UniqueConstraint("user_id", "policy_id", name="uq_consents_user_policy"),)

    id = Column(BigInteger, primary_key=True)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    policy_id = Column(BigInteger, ForeignKey("policies.id"), nullable=False)
    agreed = Column(Boolean, nullable=False)
    agreed_at = Column(DateTime(timezone=True), server_default=func.now())


class Policy(Base):
    __tablename__ = "policies"
    __table_args__ = (
        UniqueConstraint("type", "version", name="uq_policies_type_version"),
        CheckConstraint("type IN ('TERMS','PRIVACY','MARKETING')", name="ck_policies_type"),
        Index("uq_policies_current", "type", unique=True, postgresql_where=text("is_current")),
    )

    id = Column(BigInteger, primary_key=True, index=True)
    type = Column(String(16), nullable=False)
    version = Column(String(20), nullable=False)
    title = Column(String(255), nullable=False)
    content = Column(String, nullable=False)
    is_required = Column(Boolean, nullable=False, default=True)
    is_current = Column(Boolean, nullable=False, default=False)
    effective_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
