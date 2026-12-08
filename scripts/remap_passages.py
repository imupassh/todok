"""기존 passages를 앱 계약(카테고리 코드 + 난이도)으로 일괄 보정 (일회성, 멱등).

category 한글 토큰(명언/시/소설) → 코드(QUOTE/POEM/STORY)로 치환하고,
difficulty 가 비어 있으면 글자 수 기준으로 채운다. title 은 건드리지 않는다.

사용법 (컨테이너/서버 안, 마이그레이션 적용 후):
    python -m scripts.remap_passages

여러 번 실행해도 안전하다(이미 코드/난이도가 채워진 행은 변경 없음).
"""

from __future__ import annotations

from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import Passage
from app.services import passages as passages_svc

CATEGORY_CODE = {"명언": "QUOTE", "짧은 글": "QUOTE", "시": "POEM", "소설": "STORY"}


def run() -> None:
    db = SessionLocal()
    cat_fixed = diff_filled = 0
    try:
        rows = db.execute(select(Passage)).scalars().all()
        for p in rows:
            code = CATEGORY_CODE.get(p.category, p.category)
            if code != p.category:
                p.category = code
                cat_fixed += 1
            if not p.difficulty:
                p.difficulty = passages_svc.difficulty_for_text(p.text)
                diff_filled += 1
        db.commit()
        print(f"카테고리 코드화 {cat_fixed} · 난이도 보강 {diff_filled} · 전체 {len(rows)}")
        print("=== 카테고리 × 난이도 (is_active) ===")
        for category, difficulty, count in db.execute(
            select(Passage.category, Passage.difficulty, func.count())
            .where(Passage.is_active.is_(True))
            .group_by(Passage.category, Passage.difficulty)
            .order_by(Passage.category, Passage.difficulty)
        ).all():
            print(f"  {category or '(없음)':8} {difficulty or '(없음)':8} {count}")
    finally:
        db.close()


if __name__ == "__main__":
    run()
