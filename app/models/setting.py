# 운영 설정(서비스 수치) 모델 (개발자 2, A-09)

from sqlalchemy import BigInteger, Column, String, DateTime, func

from app.database import Base


class Setting(Base):
    __tablename__ = "settings"

    key = Column(String(64), primary_key=True)
    value = Column(String(255), nullable=False)
    value_type = Column(String(8), nullable=False)   # INT / STRING / BOOL / JSON
    description = Column(String(255), nullable=True)
    updated_by = Column(BigInteger, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
