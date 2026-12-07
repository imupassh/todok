"""낭독 문장(passages) 일괄 적재 (A-06 운영자 콘텐츠 관리, 개발자 2).

사용법 (마이그레이션 적용 후, 컨테이너/서버 안에서):
    python scripts/import_passages.py data/passages_dev.json
    cat data/passages_dev.json | python scripts/import_passages.py -

입력: JSON 배열. 각 원소는 아래 형태.
    {"text": "...", "category": "시|소설|명언|...", "mood": "평온", "source": "출처"}
  - text: 필수. 낭독 본문(최대 500자, DB 컬럼 제약).
  - category: 필수. 한글 토큰(기존 시드 컨벤션: 명언/시/소설/짧은 글 ...).
  - mood: 선택. 한글 토큰(위로/평온/격려/희망/용기 ...). 없으면 null.
  - source: 권장. 출처/라이선스 표기(저작권 추적용). 비면 앱 노출에서 제외됨.

규칙:
  - 멱등: 같은 text가 이미 있으면 건너뜀(있는데 source가 비어 있으면 source만 보강).
  - max_record_sec: 글자 수 기반 자동 계산(settings 값 사용).
  - 외부 데이터셋을 넣을 때는 반드시 라이선스를 확인하고 source에 표기할 것.

멱등하므로 여러 번 실행해도 안전하다.
"""

from __future__ import annotations

import json
import sys

from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import Passage
from app.services import passages as passages_svc

MAX_TEXT_LEN = 500


def _load(path: str) -> list[dict]:
    if path == "-":
        raw = sys.stdin.read()
    else:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
    data = json.loads(raw)
    if not isinstance(data, list):
        raise SystemExit("입력 JSON은 배열이어야 합니다.")
    return data


def run(path: str) -> None:
    rows = _load(path)
    db = SessionLocal()
    added = skipped = backfilled = 0
    errors: list[str] = []
    try:
        for i, row in enumerate(rows):
            text = (row.get("text") or "").strip()
            category = (row.get("category") or "").strip()
            mood = (row.get("mood") or None)
            source = (row.get("source") or None)
            if not text or not category:
                errors.append(f"[{i}] text/category 필수 누락")
                continue
            if len(text) > MAX_TEXT_LEN:
                errors.append(f"[{i}] text가 {MAX_TEXT_LEN}자를 초과({len(text)}자)")
                continue
            existing = db.execute(
                select(Passage).where(Passage.text == text)
            ).scalar_one_or_none()
            if existing is None:
                db.add(Passage(
                    text=text, category=category, mood=mood, source=source,
                    max_record_sec=passages_svc.compute_max_record_sec(db, text),
                    is_active=True,
                ))
                added += 1
            elif not existing.source and source:
                existing.source = source
                backfilled += 1
            else:
                skipped += 1
        db.commit()
    finally:
        pass

    print(f"추가 {added} · 건너뜀 {skipped} · source 보강 {backfilled} · 오류 {len(errors)}")
    for e in errors:
        print("  -", e)
    print("=== 카테고리별 현황(is_active) ===")
    for category, count in db.execute(
        select(Passage.category, func.count())
        .where(Passage.is_active.is_(True))
        .group_by(Passage.category)
        .order_by(Passage.category)
    ).all():
        print(f"  {category}: {count}")
    db.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("사용법: python scripts/import_passages.py <passages.json|->")
    run(sys.argv[1])
