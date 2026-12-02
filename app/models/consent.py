
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    func,
)
from app.database import Base
from app.models.policy import Policy


# 사용자의 약관 동의 내역을 저장한다.
class Consent(Base):
    __tablename__ = "consents"
    __table_args__ = (UniqueConstraint("user_id", "policy_id", name="uq_consents_user_policy"),)

    id = Column(BigInteger, primary_key=True)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    policy_id = Column(BigInteger, ForeignKey("policies.id"), nullable=False)
    agreed = Column(Boolean, nullable=False)
    agreed_at = Column(DateTime(timezone=True), server_default=func.now())
