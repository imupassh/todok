"""외부 낭독 데이터셋 → passages JSON 변환기 (A-06, 개발자 2).

import_passages.py 가 먹는 형식(배열 of {text, category, mood, source})으로 변환한다.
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
DEFAULT_MAX = {"시": 240, "소설": 450, "명언": 200}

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
    for text, extra_source in records:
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
            rec = {"text": piece, "category": category, "source": src[:255]}
            rec["mood"] = args.mood or None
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


def load_koconovel(path, args):
    """JSONL 또는 JSON 배열. 각 레코드의 text를 소설 구절로."""
    raw = _read_text(path)
    docs = []
    try:
        data = json.loads(raw)
        docs = data if isinstance(data, list) else [data]
    except json.JSONDecodeError:
        for line in raw.splitlines():
            line = line.strip()
            if line:
                docs.append(json.loads(line))
    tf = None
    for d in docs:
        if not isinstance(d, dict):
            continue
        tf = tf or _pick(d, ["text", "content", "body", "sentence"], args.text_field)
        if tf is None or tf not in d:
            continue
        af = _pick(d, ["title", "작품", "author", "저자"], args.title_field)
        extra = str(d.get(af)) if af else (str(d.get("doc_id")) if d.get("doc_id") else "")
        yield str(d[tf]), extra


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
        bits = []
        if af and row.get(af):
            bits.append(str(row[af]))
        if ttf and row.get(ttf):
            bits.append(f"「{row[ttf]}」")
        yield str(row[tf]), " ".join(bits)


def load_kadvice(path, args):
    """JSON 배열 또는 .ts/.js 안의 배열 리터럴. {author, message} 형태 가정."""
    raw = _read_text(path)
    data = _loads_loose(raw)
    if not isinstance(data, list):
        raise SystemExit("kadvice: 배열을 찾지 못했습니다. --text-field/--author-field로 지정하거나 JSON으로 변환해 주세요.")
    for d in data:
        if not isinstance(d, dict):
            if isinstance(d, str):
                yield d, ""
            continue
        tf = _pick(d, ["message", "content", "quote", "text", "명언", "글귀"], args.text_field)
        af = _pick(d, ["author", "authorProfile", "저자", "작가", "출처"], args.author_field)
        if tf is None or not d.get(tf):
            continue
        yield str(d[tf]), (str(d.get(af)) if af and d.get(af) else "")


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
    "koconovel": (load_koconovel, "소설", "KoCoNovel (CC BY-SA 4.0)"),
    "kpoem": (load_kpoem, "시", "KPoEM (위키문헌 공개 도메인 · 라이선스 확인요)"),
    "kadvice": (load_kadvice, "명언", "kadvice (라이선스 확인요)"),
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
