"""Strict, source-backed spelling proposals for lexical queries and book/page links.

The input spelling is NEVER silently changed into a verified headword. Only
original Wordlist rows that pass Fuseki SourceBlock readback may be proposed.
No LLM, outside dictionary or production RDF mutation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .entity_linker import EntityLinkingResult
from .intent_classifier import IntentDecision
from .service import QAResult, QAService
from .source_glossary_v3 import GlossaryRow, normalize_headword, _validated_rows
from .source_reverse_glossary_v3 import _scoped_rows

_SCOPED_WORD = re.compile(
    r"^\s*(?:(?:từ|word)\s+)?[\"“']?"
    r"(?P<word>[A-Za-z][A-Za-z'-]{2,49})[\"”']?"
    r"\s*[,;:·|–—-]?\s*(?:lớp|grade)\s*(?P<grade>(?:1[0-2]|[1-9]))"
    r"\s*[,;:·|–—-]?\s*(?:tập|tap|vol(?:ume)?|book)\s*(?P<volume>[1-2])"
    r"\s*[,;:·|–—-]?\s*(?:trang|page)\s*(?:pdf\s*)?"
    r"(?P<page>[1-9][0-9]{0,3})"
    r"\s*(?:(?:có\s+)?(?:phát\s*âm|phiên\s*âm|nghĩa)"
    r"(?:\s+(?:là\s*gì|như\s*thế\s*nào))?)?"
    r"\s*[?.!]*$",
    re.I,
)


@dataclass(frozen=True)
class ScopedWord:
    term: str
    grade: int
    volume: int
    page: int


def parse_scoped_word(question: str) -> ScopedWord | None:
    """A named English headword followed by all three book/page coordinates.

    Do not classify an ordinary book question as a lexical lookup.
    """
    match = _SCOPED_WORD.fullmatch(" ".join((question or "").split()))
    if not match:
        return None
    return ScopedWord(
        normalize_headword(match.group("word")),
        int(match.group("grade")), int(match.group("volume")),
        int(match.group("page")),
    )


def _single_typo(original: str, candidate: str) -> bool:
    """Exactly one insertion, deletion, substitution or adjacent transposition.

    At least five letters: very short words are too ambiguous to autocorrect.
    """
    a, b = normalize_headword(original), normalize_headword(candidate)
    if not (a.isalpha() and b.isalpha()
            and min(len(a), len(b)) >= 5 and a != b
            and abs(len(a) - len(b)) <= 1):
        return False
    if len(a) == len(b):
        mistakes = [i for i, (left, right) in enumerate(zip(a, b)) if left != right]
        return (
            len(mistakes) == 1
            or (len(mistakes) == 2
                and mistakes[1] == mistakes[0] + 1
                and a[mistakes[0]] == b[mistakes[1]]
                and a[mistakes[1]] == b[mistakes[0]])
        )
    short, long = sorted((a, b), key=len)
    i = 0
    while i < len(short) and short[i] == long[i]:
        i += 1
    return short[i:] == long[i + 1:]


def checked_spelling_suggestions(
    service: QAService,
    term: str,
    glossary: list[GlossaryRow],
    *,
    limit: int = 3,
) -> list[dict]:
    """Candidate words must be unique AND RDF-validated before being shown.

    Multiple distinct near neighbors are kept separate, never guessed into
    one answer. Bounded candidates avoid unsafe bulk source lookups.
    """
    candidates = [row for row in glossary
                  if _single_typo(term, normalize_headword(row.word))]
    # Limit distinct forms before verification; still detect ambiguity.
    forms = sorted({normalize_headword(row.word) for row in candidates})
    if not forms or len(forms) > 6:
        return []
    selected = []
    for form in forms:
        row = min(
            (r for r in candidates if normalize_headword(r.word) == form),
            key=lambda r: (r.grade, r.volume, r.page),
        )
        selected.append(row)
    validated, _, _ = _validated_rows(service, selected)
    from .vocabulary_sequence_v3 import _word_row
    found = [_word_row(row) for row in validated]
    return found[:limit]


def answer_scoped_word(
    service: QAService, question: str, request: ScopedWord,
) -> QAResult:
    """Route a copied book/page locator to its Wordlist, not book overview."""
    entities = EntityLinkingResult(
        grades=[request.grade], volumes=[request.volume], pages=[request.page],
        scope="page",
    )
    intent = IntentDecision(
        "FIND_SCOPED_WORD", 0.99, "explicit word + grade/volume/PDF page",
        action="lookup", content_type="vocabulary",
    )
    index = service._graph_index()
    allowed = [
        graph for graph in index.dataset_graphs
        if index.dataset_books.get(graph)
        and index.dataset_books[graph][0].grade == request.grade
        and index.dataset_books[graph][0].volume == request.volume
    ]
    if not allowed:
        return QAResult(
            question, intent, entities, None, None, [],
            f"Không có sách Lớp {request.grade}, tập {request.volume} "
            "trong Dataset hiện tại.",
            error="source_book_scope_missing", context=service.context,
        )
    if not 1 <= request.page <= 1000:
        return QAResult(
            question, intent, entities, None, None, [],
            "Số trang PDF không hợp lệ.", error="invalid_source_page",
            context=service.context,
        )
    all_glossary, _ = _scoped_rows(
        service, EntityLinkingResult(grades=[request.grade],
                                    volumes=[request.volume]),
    )
    page_glossary = [
        row for row in all_glossary if row.page == request.page
    ]
    exact = [
        row for row in all_glossary
        if normalize_headword(row.word) == request.term
    ]
    if exact:
        verified, _, _ = _validated_rows(service, exact[:12])
        from .vocabulary_sequence_v3 import _word_row, _provenance_query
        rows = [_word_row(row) for row in verified]
        if rows:
            matched = any(int(row["page"]) == request.page for row in rows)
            lines = [
                f"Đã xác định từ **{request.term}** trong Wordlist của "
                f"Lớp {request.grade}, tập {request.volume}."
            ]
            if not matched:
                lines.append(
                    f"Wordlist không đặt mục từ này ở trang PDF "
                    f"{request.page}; nguồn phiên âm ghi ở trang dưới đây."
                )
            for row in rows:
                lines.append(
                    f"**{row['word']}** — {row['pronunciation']} "
                    f"(Lớp {row['grade']}, tập {row['volume']}, "
                    f"trang PDF {row['page']})."
                )
                if row.get("pronunciation_status") == "source_ocr_unchecked":
                    lines.append("Phiên âm OCR chưa được đối chiếu ảnh PDF.")
            return QAResult(
                question, intent, entities, None, _provenance_query(rows),
                rows, "\n".join(lines), graphs=sorted(set(r["graph"] for r in rows)),
                context=service.context,
            )
    suggestions = checked_spelling_suggestions(
        service, request.term, page_glossary, limit=4,
    )
    if not suggestions:
        return QAResult(
            question, intent, entities, None, None, [],
            f"Không tìm thấy đúng từ **{request.term}** hoặc một mục từ "
            f"gần chính tả với đủ bằng chứng Wordlist tại Lớp {request.grade}, "
            f"tập {request.volume}, trang PDF {request.page}. "
            "Hãy kiểm tra lại cách viết hoặc chọn một từ đã xuất hiện trong nguồn.",
            error="scoped_word_not_found", context=service.context,
        )
    from .vocabulary_sequence_v3 import _provenance_query
    lines = [
        f"Không tìm thấy đúng mục từ **{request.term}** tại "
        f"Lớp {request.grade}, tập {request.volume}, trang PDF {request.page}.",
        "Có phải bạn muốn hỏi từ sau trong Wordlist?",
    ]
    for row in suggestions:
        lines.append(
            f"- **{row['word']}** — {row['pronunciation']} "
            f"(Lớp {row['grade']}, tập {row['volume']}, "
            f"trang PDF {row['page']})."
        )
        if row.get("pronunciation_status") == "source_ocr_unchecked":
            lines.append("  Lưu ý: phiên âm OCR chưa đối chiếu ảnh PDF.")
    lines.append(
        "Đây là gợi ý sửa chính tả từ nguồn sách, chưa tự động thay "
        "từ bạn đã nhập."
    )
    return QAResult(
        question,
        IntentDecision("SUGGEST_WORD_SPELLING", 0.98,
                       "unique/bounded one-edit Wordlist suggestion",
                       action="lookup", content_type="vocabulary"),
        entities, None, _provenance_query(suggestions),
        [dict(row, kind="spelling_suggestion",
              requested_word=request.term) for row in suggestions],
        "\n".join(lines),
        graphs=sorted(set(row["graph"] for row in suggestions)),
        context=service.context,
    )
