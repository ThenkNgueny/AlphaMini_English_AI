"""Convert QueryResult → natural-language response (Tiếng Việt).

Pure functions, deterministic, no LLM. Template-based để trả lời user
trong giao diện Chat NLP.

Hỗ trợ pattern values (từ parse_and_query):
    empty, nomatch, raw, list_grades, list_units_grade, unit_grade,
    vocab_grade, book_grade, topic, <name>:error:<e>
"""
from __future__ import annotations

from .query_engine import QueryResult


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _shorten(value: str, limit: int = 80) -> str:
    """Trim value để hiển thị ngắn gọn. URIs → local name."""
    if not value:
        return ""
    if value.startswith(("https://", "http://", "urn:", "file:")):
        return value.rsplit("/", 1)[-1].rsplit("#", 1)[-1].replace("-", " ")
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _grade_label(slug_or_n: str | int) -> str:
    """'gs-g3' / 3 → 'Lớp 3'."""
    if isinstance(slug_or_n, int):
        return f"Lớp {slug_or_n}"
    s = str(slug_or_n).lower()
    if "gs-g" in s:
        n = s.split("gs-g", 1)[1].split("-", 1)[0].split("/")[0].strip()
        if n.isdigit():
            return f"Lớp {n}"
    if s.isdigit():
        return f"Lớp {s}"
    return s


def _plural_vi(n: int, singular: str, plural: str | None = None) -> str:
    """Tiếng Việt ít chia số nhiều; helper in '1 đơn vị' / 'N đơn vị'."""
    word = singular if n == 1 else (plural or singular)
    return f"{n} {word}"


# ---------------------------------------------------------------------------
# Per-pattern builders
# ---------------------------------------------------------------------------

def _response_list_grades(r: QueryResult) -> str:
    if not r.rows:
        return "Hiện chưa có lớp nào trong KB. Anh đã ingest TongHop chưa?"
    items: list[str] = []
    for row in r.rows:
        slug = row.get("slug", "")
        if not slug:
            uri = row.get("grade", "")
            slug = uri.rsplit("/", 1)[-1]
        items.append(_grade_label(slug))
    if len(items) == 1:
        return f"KB hiện có **{items[0]}**."
    head = ", ".join(items[:-1])
    return f"KB hiện có {len(items)} lớp: {head} và {items[-1]}."


def _response_list_units_grade(r: QueryResult) -> str:
    grade_n = _extract_grade_from_query(r)
    if not r.rows:
        if grade_n:
            return f"Lớp {grade_n} hiện chưa có đơn vị nào trong KB."
        return "Không tìm thấy đơn vị nào."
    # Group theo book (nếu có nhiều book)
    by_book: dict[str, list[tuple[str, str]]] = {}
    for row in r.rows:
        book = _shorten(row.get("book", ""))
        unit_num = row.get("unitNumber", "")
        title = _shorten(row.get("title", ""))
        by_book.setdefault(book, []).append((unit_num, title))
    head = f"Lớp {grade_n} có " if grade_n else "Có "
    total = sum(len(v) for v in by_book.values())
    lines = [f"{head}{_plural_vi(total, 'đơn vị')}:"]
    if len(by_book) == 1:
        book = next(iter(by_book))
        units = by_book[book]
        # Compact list nếu quá nhiều
        if len(units) <= 20:
            lines.append("")
            for num, title in sorted(units, key=lambda x: _safe_int(x[0])):
                if title:
                    lines.append(f"  • **Unit {num}** — {title}")
                else:
                    lines.append(f"  • **Unit {num}**")
        else:
            lines.append(f"  ({len(units)} đơn vị; bấm vào chi tiết để xem đầy đủ)")
    else:
        lines.append("")
        for book, units in by_book.items():
            lines.append(f"📘 **{book}** ({len(units)} đơn vị)")
    return "\n".join(lines)


def _response_unit_grade(r: QueryResult) -> str:
    if not r.rows:
        return "Không tìm thấy đơn vị này. Anh kiểm tra lại số bài / lớp nhé."
    parts = []
    for row in r.rows:
        unit = _shorten(row.get("unit", ""))
        title = _shorten(row.get("title", ""))
        book = _shorten(row.get("book", ""))
        if title:
            parts.append(f"**{title}** ({unit})")
        else:
            parts.append(unit)
    if len(parts) == 1:
        return f"Tìm thấy đơn vị: {parts[0]}."
    return "Tìm thấy các đơn vị: " + ", ".join(parts) + "."


def _response_vocab_grade(r: QueryResult) -> str:
    grade_n = _extract_grade_from_query(r)
    head = f"Từ vựng lớp {grade_n}: " if grade_n else "Từ vựng: "
    if not r.rows:
        return f"{head}chưa có trong KB."
    # Group theo unit
    by_unit: dict[str, list[str]] = {}
    for row in r.rows:
        unit = _shorten(row.get("unit", ""))
        lemma = _shorten(row.get("lemma", ""))
        pos = row.get("pos", "")
        item = f"{lemma} ({pos})" if pos else lemma
        by_unit.setdefault(unit, []).append(item)
    total = sum(len(v) for v in by_unit.values())
    lines = [f"{head}{_plural_vi(total, 'từ', 'từ')} qua {len(by_unit)} đơn vị."]
    # Chỉ show tối đa 10 từ đầu để không quá dài
    sample = []
    for unit, words in list(by_unit.items())[:3]:
        sample.append(f"  • {unit}: {', '.join(words[:5])}")
    if len(by_unit) > 3 or total > sum(len(v[:5]) for v in list(by_unit.values())[:3]):
        lines.append("  (rút gọn — bấm chi tiết để xem tất cả)")
    return "\n".join(lines + sample)


def _response_book_grade(r: QueryResult) -> str:
    grade_n = _extract_grade_from_query(r)
    head = f"Sách lớp {grade_n}: " if grade_n else "Sách: "
    if not r.rows:
        return f"{head}chưa có trong KB."
    books = [_shorten(row.get("slug", row.get("book", ""))) for row in r.rows]
    if len(books) == 1:
        return f"{head}**{books[0]}**."
    return f"{head}{len(books)} cuốn — " + ", ".join(books) + "."


def _response_topic(r: QueryResult) -> str:
    if not r.rows:
        return "Không tìm thấy chủ đề nào khớp. Anh thử từ khóa khác nhé."
    items = []
    for row in r.rows:
        label = _shorten(row.get("label", ""))
        topic = _shorten(row.get("topic", ""))
        if label and label != topic:
            items.append(f"**{label}** ({topic})")
        else:
            items.append(label or topic)
    if len(items) == 1:
        return f"Tìm thấy chủ đề: {items[0]}."
    return f"Tìm thấy {len(items)} chủ đề: " + ", ".join(items) + "."


def _response_raw(r: QueryResult) -> str:
    if not r.rows:
        return "Query chạy thành công nhưng không có kết quả."
    # Compact text representation
    lines = [f"Có {len(r.rows)} dòng:"]
    for i, row in enumerate(r.rows[:8], 1):
        cells = " | ".join(
            f"{k}={_shorten(v, 40)}" for k, v in row.items()
        )
        lines.append(f"  {i}. {cells}")
    if len(r.rows) > 8:
        lines.append(f"  … (còn {len(r.rows) - 8} dòng)")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Fallbacks
# ---------------------------------------------------------------------------

def _response_search(r: QueryResult) -> str:
    """Answer a free-text search inside the ingested dataset.

    Every row carries the page it was found on, so the answer can be
    traced back to the PDF.
    """
    if r.count == 0:
        return (
            "Em chưa tìm thấy nội dung phù hợp trong dữ liệu vừa nạp.\n"
            "Anh thử một từ khoá khác, ví dụ: **search break time**."
        )
    lines = [f"🔎 Tìm thấy **{r.count}** kết quả trong dữ liệu vừa nạp:"]
    for row in r.rows:
        kind = row.get("kind", "other")
        label = row.get("label", "").strip()
        page = row.get("pageNumber", "").strip()
        unit = row.get("unit", "").strip()
        line = f"  • **{label}**"
        if kind and kind != "other":
            line += f" _({kind})_"
        if page:
            line += f" — trang {page}"
        if unit:
            unit_name = unit.rsplit("/", 1)[-1]
            line += f" — {unit_name}"
        lines.append(line)
    return "\n".join(lines)


def _response_unit_sentences(r: QueryResult) -> str:
    """Answer "sentences of unit N" with the page each sentence is on."""
    if r.count == 0:
        return "Em chưa tìm thấy câu nào thuộc unit này trong dữ liệu vừa nạp."
    lines = [f"📘 Em tìm thấy **{r.count}** mục thuộc unit này:"]
    for row in r.rows:
        kind = row.get("kind", "example")
        label = row.get("label", "").strip()
        page = row.get("pageNumber", "").strip()
        line = f"  • **{label}**"
        if kind and kind != "example":
            line += f" _({kind})_"
        if page:
            line += f" — trang {page}"
        lines.append(line)
    return "\n".join(lines)


def _response_nomatch(_r: QueryResult) -> str:
    return (
        "Em chưa hiểu câu này. Anh thử một trong các mẫu sau:\n"
        "  • **danh sách lớp** / list grades\n"
        "  • **đơn vị lớp 3** / list units grade 3\n"
        "  • **bài 5 lớp 3** / unit 5 grade 3\n"
        "  • **từ vựng lớp 3** / vocabulary grade 3\n"
        "  • **sách lớp 3** / book grade 3\n"
        "  • **chủ đề family** / topic family\n"
        "  • **search break time** (tìm trong dữ liệu vừa nạp)\n"
        "  • **sentences unit 10** (câu của unit)\n"
        "  • **raw sparql: SELECT ...** (escape hatch)"
    )


def _response_empty(_r: QueryResult) -> str:
    return "Anh nhập câu hỏi giúp em nhé."


def _response_error(r: QueryResult) -> str:
    # pattern format: "<name>:error:<message>"
    parts = r.pattern.split(":", 2)
    err = parts[2] if len(parts) > 2 else "unknown"
    return f"⚠️ Lỗi khi truy vấn KB ({parts[0] if parts else 'query'}): {err}"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_DISPATCH = {
    "list_grades": _response_list_grades,
    "list_units_grade": _response_list_units_grade,
    "unit_grade": _response_unit_grade,
    "vocab_grade": _response_vocab_grade,
    "book_grade": _response_book_grade,
    "topic": _response_topic,
    "search": _response_search,
    "unit_sentences": _response_unit_sentences,
    "raw": _response_raw,
    "nomatch": _response_nomatch,
    "empty": _response_empty,
}


def build_response(result: QueryResult) -> str:
    """Convert QueryResult → natural-language Vietnamese response.

    Args:
        result: QueryResult từ parse_and_query().

    Returns:
        Chuỗi NL tiếng Việt (markdown đơn giản: **bold**, • bullet, 📘 emoji).
    """
    pattern = result.pattern or "nomatch"
    if pattern.endswith(":error") or ":error:" in pattern:
        return _response_error(result)
    if pattern.startswith("qa:"):
        return _response_qa(result)
    handler = _DISPATCH.get(pattern, _response_nomatch)
    try:
        return handler(result)
    except Exception as exc:  # defensive — never crash the chat
        return f"⚠️ Lỗi response builder: {exc}"


def _response_qa(r: QueryResult) -> str:
    """Answer for a question that the PHASE 20 QA pipeline answered.

    The QA layer already produced a natural-language answer; this
    function re-runs the same builder on the rows so the CLI and the
    web UI speak the same language.
    """
    template = r.pattern.split(":", 1)[1] if ":" in r.pattern else ""
    try:
        from src.question_answering.answer_builder import (
            build_content_answer,
            build_page_answer,
            build_unit_answer,
        )
    except Exception:  # pragma: no cover - import guard
        return f"(0 rows — pattern={r.pattern})"

    if template == "PAGE_CONTENT":
        page = ""
        for row in r.rows:
            if row.get("pageNum"):
                page = row["pageNum"]
                break
        return build_page_answer(r.rows, page=page)
    if template == "UNIT_SUMMARY":
        unit = ""
        for row in r.rows:
            if row.get("unitNum"):
                unit = row["unitNum"]
                break
        return build_unit_answer(r.rows, unit=unit)
    if template.startswith("CONTENT_"):
        # The scope is part of the template name: CONTENT_BY_PAGE reads
        # a page, CONTENT_BY_UNIT a Unit, CONTENT_BY_LESSON a Lesson.
        scope = "page"
        if "UNIT" in template:
            scope = "unit"
        elif "LESSON" in template:
            scope = "lesson"
        return build_content_answer(r.rows, scope=scope)
    if r.count == 0:
        return f"Không tìm thấy dữ liệu cho câu hỏi này (pattern={r.pattern})."
    head = ", ".join(
        f"{k}={v[:40]}" for k, v in list(r.rows[0].items())[:4]
    )
    return f"Tìm thấy {r.count} kết quả. Dòng đầu: {head}"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _extract_grade_from_query(r: QueryResult) -> str | None:
    """Best-effort: lấy số lớp từ SPARQL query (slug 'gs-gN')."""
    if not r.query:
        return None
    import re
    m = re.search(r'"gs-g(\d+)"', r.query)
    if m:
        return m.group(1)
    return None


def _safe_int(s: str) -> int:
    try:
        return int(s)
    except (ValueError, TypeError):
        return 0


# ---------------------------------------------------------------------------
# Examples & follow-up suggestions
# ---------------------------------------------------------------------------

EXAMPLES: list[str] = [
    "danh sách lớp",         # list_grades
    "đơn vị lớp 3",          # list_units_grade
    "bài 5 lớp 3",           # unit_grade
    "từ vựng lớp 3",         # vocab_grade
    "sách lớp 3",            # book_grade
    "chủ đề family",         # topic
    "list grades",           # EN alias
    "list units grade 3",   # EN
    "vocabulary grade 3",   # EN
    "raw sparql: SELECT ?s WHERE { ?s a ex:Grade } LIMIT 5",
]


def examples() -> list[str]:
    """Return a copy of example queries (UI uses for chips/empty state)."""
    return list(EXAMPLES)


# Follow-up suggestions per pattern (used by chat UI to render chips below reply)
_NEXT_BY_PATTERN: dict[str, list[str]] = {
    "list_grades": [
        "đơn vị lớp 3",
        "từ vựng lớp 3",
        "sách lớp 3",
    ],
    "list_units_grade": [
        "bài 5 lớp 3",
        "từ vựng lớp 3",
    ],
    "unit_grade": [
        "từ vựng lớp 3",
        "chủ đề family",
        "danh sách lớp",
    ],
    "vocab_grade": [
        "chủ đề family",
        "bài 5 lớp 3",
        "sách lớp 3",
    ],
    "book_grade": [
        "đơn vị lớp 3",
        "từ vựng lớp 3",
        "danh sách lớp",
    ],
    "topic": [
        "đơn vị lớp 3",
        "danh sách lớp",
        "từ vựng lớp 3",
    ],
    "raw": [
        "danh sách lớp",
    ],
    "nomatch": EXAMPLES[:4],
    "empty": EXAMPLES[:4],
}


def suggest_next_questions(
    question: str,
    pattern: str,
    result: QueryResult | None = None,
) -> list[str]:
    """Suggest follow-up questions dựa trên pattern hiện tại.

    Args:
        question: câu user vừa gửi (giữ nguyên để tránh suggest lại chính nó).
        pattern: result.pattern từ parse_and_query().
        result: QueryResult (optional, dùng để avoid suggesting same grade if known).

    Returns:
        list[str] 0-3 câu.
    """
    suggestions = list(_NEXT_BY_PATTERN.get(pattern, EXAMPLES[:3]))

    # Drop chính câu user vừa hỏi (case-insensitive, normalise spaces)
    norm = (question or "").strip().lower()
    out: list[str] = []
    for s in suggestions:
        if s.strip().lower() == norm:
            continue
        out.append(s)
        if len(out) >= 3:
            break

    if not out:
        out = EXAMPLES[:3]
    return out
