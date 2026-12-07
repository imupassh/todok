"""외부 낭독 데이터셋 → passages JSON 변환기 (A-06, 개발자 2).

import_passages.py 가 먹는 형식(배열 of {text, category, title, difficulty, mood, source})으로
변환한다. category는 코드 토큰 QUOTE/POEM/STORY, difficulty는 글자수로 자동 산정한다.
의존성 없음(표준 라이브러리만). 다운로드한 데이터셋은 '신뢰할 수 없는 입력'이므로
반드시 격리 실행할 것:

    python -I scripts/parse_datasets.py koconovel <input.jsonl> -o novel.json
    python -I scripts/parse_datasets.py kpoem     <input.csv>   -o poem.json
    python -I scripts/parse_datasets.py kadvice   <input.json>  -o quote.json

그 다음 (컨테이너/서버 안, 앱 의존성 필요):
    python -m scripts.import_passages novel.json

공통 옵션:
    -o/--output      출력 JSON 경로(없으면 stdout)
    --limit N        최대 건수
    --min-chars N    이보다 짧은 구절 제외(기본 12)
    --max-chars N    이보다 길면 분할/제외(기본 카테고리별: 시 240, 그 외 450; DB 상한 500)
    --mood M         mood 고정값(선택; KPoEM 감정 레이블은 UI 금지 원칙상 기본 미사용)
    --source-prefix  출처 접두(라이선스 표기). 미지정 시 데이터셋 기본값.
    --text-field 등  열/필드명 자동탐지 실패 시 직접 지정.

⚠️ 라이선스: KoCoNovel=CC BY-SA 4.0(출처+동일조건), KPoEM/kadvice=미확인(🟡).
   반드시 원본 라이선스를 확인하고 source에 정확히 표기한 뒤 적재할 것.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
import unicodedata

DB_TEXT_CAP = 500  # passages.text 컬럼 제약
# category 코드별 권장 상한(앱 계약: QUOTE/POEM/STORY)
DEFAULT_MAX = {"POEM": 240, "STORY": 450, "QUOTE": 200}
# 난이도(공백 제외 글자수 기준) — 서버 passages.difficulty_for 와 동일 규칙
DIFF_NORMAL_MIN = 60
DIFF_HARD_MIN = 120


def _char_count(t: str) -> int:
    return len(t.replace(" ", "").replace("\n", ""))


def _difficulty(t: str) -> str:
    c = _char_count(t)
    return "HARD" if c >= DIFF_HARD_MIN else ("NORMAL" if c >= DIFF_NORMAL_MIN else "EASY")

_SENT_END = re.compile(r'(?<=[.!?…。」』”’])\s+')
_WS = re.compile(r'[ \t]+')


def clean(text: str) -> str:
    text = html.unescape(unicodedata.normalize("NFC", text))
    text = text.replace("\\n", "\n").replace("\r\n", "\n").replace("\r", "\n")
    # 줄 끝 공백 제거, 과도한 빈 줄 축소
    lines = [_WS.sub(" ", ln).strip() for ln in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def split_sentences(text: str) -> list[str]:
    out: list[str] = []
    for block in text.split("\n"):
        block = block.strip()
        if not block:
            continue
        out.extend(s.strip() for s in _SENT_END.split(block) if s.strip())
    return out


def pack(sentences: list[str], max_chars: int) -> list[str]:
    """문장을 끊지 않고 max_chars 이하로 묶는다. 한 문장이 너무 길면 건너뛴다."""
    chunks: list[str] = []
    cur = ""
    for s in sentences:
        if len(s) > max_chars:
            if cur:
                chunks.append(cur); cur = ""
            continue  # 단일 문장이 상한 초과 → 임의 절단하지 않고 제외
        candidate = f"{cur} {s}".strip() if cur else s
        if len(candidate) <= max_chars:
            cur = candidate
        else:
            chunks.append(cur); cur = s
    if cur:
        chunks.append(cur)
    return chunks


def emit(records, args, category: str, default_source: str):
    max_chars = args.max_chars or DEFAULT_MAX.get(category, 450)
    max_chars = min(max_chars, DB_TEXT_CAP)
    prefix = args.source_prefix or default_source
    seen: set[str] = set()
    out: list[dict] = []
    for text, extra_source, title in records:
        text = clean(text)
        if not text:
            continue
        pieces = pack(split_sentences(text), max_chars) if len(text) > max_chars else [text]
        for piece in pieces:
            if len(piece) < args.min_chars or len(piece) > DB_TEXT_CAP:
                continue
            if piece in seen:
                continue
            seen.add(piece)
            src = f"{prefix} · {extra_source}" if extra_source else prefix
            rec = {
                "text": piece,
                "category": category,
                "title": (clean(title)[:255] or None) if title else None,
                "difficulty": _difficulty(piece),
                "source": src[:255],
                "mood": args.mood or None,
            }
            out.append(rec)
            if args.limit and len(out) >= args.limit:
                _write(out, args); return
    _write(out, args)


def _write(out: list[dict], args):
    payload = json.dumps(out, ensure_ascii=False, indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(payload + "\n")
    else:
        sys.stdout.write(payload + "\n")
    lens = [len(r["text"]) for r in out] or [0]
    sys.stderr.write(
        f"[parse] {len(out)}건 생성 (길이 min={min(lens)} max={max(lens)}) "
        f"-> {args.output or 'stdout'}\n"
    )


# ---------------- 데이터셋별 로더 ----------------
def _read_text(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _pick(d: dict, candidates, override):
    if override and override in d:
        return override
    lower = {k.lower(): k for k in d.keys() if k}
    for c in candidates:
        if c.lower() in lower:
            return lower[c.lower()]
    return None


def _koconovel_title_map(root: str) -> dict:
    """KoCoNovel 루트(data/jsonl)의 ../../list_of_novels.csv 에서 ID→한글 제목 매핑."""
    import os
    mapping: dict[str, str] = {}
    candidates = [
        os.path.join(root, "..", "..", "list_of_novels.csv"),
        os.path.join(root, "..", "list_of_novels.csv"),
        os.path.join(root, "list_of_novels.csv"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            with open(c, encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    key = _pick(row, ["ID", "id"], None)
                    tt = _pick(row, ["Korean Title", "korean title", "제목"], None)
                    if key and tt and row.get(key):
                        mapping[str(row[key]).strip()] = str(row[tt]).strip()
            break
    return mapping


def _iter_jsonl_docs(path: str):
    """단일 JSON/JSONL 파일, 또는 하위에 text.jsonl 들을 품은 디렉터리를 순회."""
    import os
    files = []
    if os.path.isdir(path):
        for base, _dirs, names in os.walk(path):
            for n in names:
                if n == "text.jsonl" or (n.endswith(".jsonl") and "coref" not in n):
                    files.append(os.path.join(base, n))
        files.sort()
    else:
        files = [path]
    for fp in files:
        raw = _read_text(fp)
        try:
            data = json.loads(raw)
            for d in (data if isinstance(data, list) else [data]):
                yield d
            continue
        except json.JSONDecodeError:
            pass
        for line in raw.splitlines():
            line = line.strip()
            if line:
                yield json.loads(line)


def load_koconovel(path, args):
    """text.jsonl 레코드({doc_id, text})를 소설 구절로. 디렉터리를 주면 전체를 순회한다.
    doc_id 앞자리(작품 ID)를 list_of_novels.csv 로 한글 제목에 매핑한다."""
    title_map = _koconovel_title_map(path)
    tf = None
    for d in _iter_jsonl_docs(path):
        if not isinstance(d, dict):
            continue
        tf = tf or _pick(d, ["text", "content", "body", "sentence"], args.text_field)
        if tf is None or tf not in d:
            continue
        doc_id = str(d.get("doc_id") or "")
        novel_id = doc_id.split("_")[0] if doc_id else ""
        title = title_map.get(novel_id, "")
        yield str(d[tf]), (title or doc_id), title


def load_kpoem(path, args):
    """CSV/TSV. 시 본문 열 + 시인/제목 열 자동탐지."""
    raw = _read_text(path)
    # 확장자로 구분자 결정(시 본문에 쉼표가 많아 Sniffer 오탐 방지). 여분 컬럼은 버림.
    if path.lower().endswith(".tsv"):
        delimiter = "\t"
    elif path.lower().endswith(".csv"):
        delimiter = ","
    else:
        delimiter = "\t" if "\t" in raw[:4096] else ","
    reader = csv.DictReader(raw.splitlines(), delimiter=delimiter, restkey="_extra")
    tf = af = ttf = None
    for row in reader:
        tf = tf or _pick(row, ["text", "line", "verse", "poem", "sentence", "구절", "시", "원문"], args.text_field)
        af = af or _pick(row, ["poet", "author", "시인", "저자"], args.author_field)
        ttf = ttf or _pick(row, ["title", "제목", "작품"], args.title_field)
        if tf is None or not row.get(tf):
            continue
        title = str(row[ttf]) if ttf and row.get(ttf) else ""
        extra = str(row[af]) if af and row.get(af) else ""
        yield str(row[tf]), extra, title


def load_kadvice(path, args):
    """JSON 배열 또는 .ts/.js 안의 배열 리터럴. {author, message} 형태 가정."""
    raw = _read_text(path)
    data = _loads_loose(raw)
    if not isinstance(data, list):
        raise SystemExit("kadvice: 배열을 찾지 못했습니다. --text-field/--author-field로 지정하거나 JSON으로 변환해 주세요.")
    for d in data:
        if not isinstance(d, dict):
            if isinstance(d, str):
                yield d, "", ""
            continue
        tf = _pick(d, ["message", "content", "quote", "text", "명언", "글귀"], args.text_field)
        af = _pick(d, ["author", "authorProfile", "저자", "작가", "출처"], args.author_field)
        if tf is None or not d.get(tf):
            continue
        author = str(d[af]) if af and d.get(af) else ""
        # 명언은 '저자'를 title로(목록 카드 보조 정보), source에도 동일 표기
        yield str(d[tf]), author, author


def _loads_loose(raw: str):
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    start, end = raw.find("["), raw.rfind("]")
    if start == -1 or end == -1 or end <= start:
        raise SystemExit("배열 리터럴([ ... ])을 찾지 못했습니다.")
    body = raw[start:end + 1]
    body = re.sub(r'([{,]\s*)([A-Za-z_][A-Za-z0-9_]*)(\s*:)', r'\1"\2"\3', body)  # 키 따옴표
    body = re.sub(r',(\s*[}\]])', r'\1', body)  # 트레일링 콤마 제거
    return json.loads(body)


LOADERS = {
    "koconovel": (load_koconovel, "STORY", "KoCoNovel (CC BY-SA 4.0)"),
    "kpoem": (load_kpoem, "POEM", "KPoEM (위키문헌 공개 도메인 · 라이선스 확인요)"),
    "kadvice": (load_kadvice, "QUOTE", "kadvice (라이선스 확인요)"),
}


def main(argv=None):
    p = argparse.ArgumentParser(description="외부 데이터셋 → passages JSON 변환")
    p.add_argument("dataset", choices=list(LOADERS))
    p.add_argument("input")
    p.add_argument("-o", "--output")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--min-chars", type=int, default=12)
    p.add_argument("--max-chars", type=int, default=0)
    p.add_argument("--mood", default=None)
    p.add_argument("--source-prefix", default=None)
    p.add_argument("--text-field", default=None)
    p.add_argument("--author-field", default=None)
    p.add_argument("--title-field", default=None)
    args = p.parse_args(argv)
    loader, category, default_source = LOADERS[args.dataset]
    emit(loader(args.input, args), args, category, default_source)


if __name__ == "__main__":
    main()
