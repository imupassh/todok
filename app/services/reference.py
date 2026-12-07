# 참조 데이터: 응원 반응 종류 · 신고 사유 (낭독·편지 공용)
#
# 통합 스키마에 별도 테이블이 없는 정적 레퍼런스라 상수로 제공한다.
# 평가 없는 구조(C-09): 반응은 '코드'만, 개수·순위 없음.

from __future__ import annotations

# code, label, emoji, sortOrder
# L3 응원반응 바텀시트 디자인 확정본(2026-12-07) 기준.
REACTION_TYPES = [
    {"code": "WARM", "label": "목소리가 따뜻해요", "emoji": "💗", "sortOrder": 1},
    {"code": "STRENGTH", "label": "덕분에 힘이 났어요", "emoji": "🔥", "sortOrder": 2},
    {"code": "SLOW", "label": "천천히 읽어주셔서 좋아요", "emoji": "🐢", "sortOrder": 3},
    {"code": "REPLAY", "label": "또 듣고 싶어요", "emoji": "🔁", "sortOrder": 4},
]

# code, label, severity (클수록 심각)
REPORT_REASONS = [
    {"code": "PERSONAL_INFO", "label": "개인정보·연락처 노출", "severity": 3},
    {"code": "PHISHING", "label": "송금·금전 요구", "severity": 3},
    {"code": "ABUSE", "label": "욕설·비방", "severity": 2},
    {"code": "SEXUAL", "label": "성적·불쾌한 내용", "severity": 3},
    {"code": "SPAM", "label": "광고·도배", "severity": 1},
    {"code": "ETC", "label": "기타", "severity": 1},
]

_REACTION_CODES = {r["code"] for r in REACTION_TYPES}
_REPORT_CODES = {r["code"] for r in REPORT_REASONS}


def is_reaction_code(code: str) -> bool:
    return code in _REACTION_CODES


def is_report_code(code: str) -> bool:
    return code in _REPORT_CODES
