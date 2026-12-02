# 약관·방침(policies) 모델
#
# [도메인 경계] policies 테이블은 본래 개발자 1(회원·인증) 소유다. 운영자 약관 관리
# (A-11: PUT /admin/policies/{type}, is_current 전환)가 개발자 2 담당이라, 운영자 API가
# 동작하도록 통합 스키마와 동일한 정의로 dev2가 선행 생성한다.
# 개발자 1은 앱 GET /policies/{type}·동의 처리 구현 시 이 모델을 재사용(중복 생성 금지).

from sqlalchemy import BigInteger, CheckConstraint, Column, Index, String, Boolean, DateTime, Text, UniqueConstraint, func, text

from app.database import Base


class Policy(Base):
    __tablename__ = "policies"
    __table_args__ = (
        UniqueConstraint("type", "version", name="uq_policies_type_version"),
        CheckConstraint("type IN ('TERMS','PRIVACY','MARKETING')", name="ck_policies_type"),
        Index("uq_policies_current", "type", unique=True, postgresql_where=text("is_current")),
    )

    id = Column(BigInteger, primary_key=True)
    type = Column(String(16), nullable=False, index=True)   # TERMS / PRIVACY / MARKETING
    version = Column(String(20), nullable=False)
    title = Column(String(255), nullable=False)
    content = Column(Text, nullable=False)
    is_required = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    is_current = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    effective_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
