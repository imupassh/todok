# 응원 반응(reactions) 모델 — 낭독·편지 공용 (D-7)
#
# [도메인 경계] reactions 는 낭독(개발자 1)·편지(개발자 2) 공용 테이블이다. 편지 반응
# (PUT·DELETE /letters/{id}/reactions)이 개발자 2 Day3 분량이라, 통합 스키마와 동일한
# 정의로 dev2가 선행 생성한다. 개발자 1은 낭독 반응(/readings/{id}/reactions, Day4)에서
# 이 모델을 재사용(중복 생성 금지). 다형 참조 (target_type, target_id).

from sqlalchemy import BigInteger, CheckConstraint, Column, String, DateTime, ForeignKey, Index, UniqueConstraint, func

from app.database import Base


class Reaction(Base):
    __tablename__ = "reactions"
    __table_args__ = (
        UniqueConstraint("user_id", "target_type", "target_id", name="uq_reaction_once"),
        CheckConstraint("target_type IN ('READING','LETTER')", name="ck_reactions_target_type"),
        Index("ix_reactions_user", "user_id"),
        Index("ix_reactions_target", "target_type", "target_id"),
    )

    id = Column(BigInteger, primary_key=True)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    target_type = Column(String(8), nullable=False)    # READING / LETTER
    target_id = Column(BigInteger, nullable=False)
    reaction_type = Column(String(20), nullable=False)  # /reaction-types 코드
    created_at = Column(DateTime(timezone=True), server_default=func.now())
