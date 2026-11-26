"""Two independent source-backed facets: word pronunciation and Unit occurrence.

The WHOLE question is answered, not reduced to lexical page locations.
Pronunciation comes only from a SHA/SourceBlock-verified Wordlist cell (or
an immutable source-image checked correction). Unit membership comes only
from a verified curricular Unit boundary, not book map/TOC/Wordlist pages.
No term-to-IPA dictionary, per-word routing, invented meanings or SPARQL.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from .lexical_intent_v3 import _PRON_REQUEST, parse_lexical_question
from .service import QAResult
from .source_unit_keyword_v3 import (
    UnitKeywordRequest, answer_unit_keyword_request,
    _GRADE_SPAN, _UNIT_COUNT, _WHICH_UNITS,
    _SOURCE, _BLOCK,
)

_UNIT_MENTION = re.compile(r"\b(?:units?|bài\s+học)\b", re.I)
_WHERE_WORD_IN_UNIT = re.compile(
    r"\b(?:xuất\s+hiện|có\s+ở|có\s+trong|nằm\s+trong|"
    r"chứa|nhắc\s+đến|được\s+dùng|được\s+nhắc|"
    r"appear(?:s|ed|ing)?|occur(?:s|red|ring)?|"
    r"contain(?:s|ing)?|found|mention(?:s|ed)?|"
    r"which\s+units?|what\s+units?)\b", re.I,
)
_TERM = re.compile(r"[A-Za-z][A-Za-z'’-]{0,39}\Z")


@dataclass(frozen=True)
class WordPronunciationUnitsRequest:
    word: str
    units: UnitKeywordRequest


def parse_word_pronunciation_units(
    question: str,
) -> WordPronunciationUnitsRequest | None:
    """A word + pronunciation + which Units, in any supported phrasing."""
    text = " ".join((question or "").split())
    if not 8 <= len(text) <= 700 or not _UNIT_MENTION.search(text):
        return None
    if not _PRON_REQUEST.search(text) or not _WHERE_WORD_IN_UNIT.search(text):
        return None
    if not _WHICH_UNITS.search(text):
        return None
    # A numbered single-Unit question asks about that Unit's vocabulary or
    # pronunciation; do not hijack the existing exact Unit QA handlers.
    if re.search(r"\bunit\s+\d{1,2}\b", text, re.I):
        return None
    lexical = parse_lexical_question(text)
    if lexical is None or not _TERM.fullmatch(lexical.term):
        return None

    entities = link_entities(text)
    if len(entities.volumes) > 1:
        return None
    grade = entities.grades[0] if len(entities.grades) == 1 else None
    grades = ()
    if len(entities.grades) > 1:
        span = _GRADE_SPAN.search(text)
        if not span:
            return None
        first, last = int(span.group(1)), int(span.group(2))
        if first >= last or set(entities.grades) != {first, last}:
            return None
        grades = tuple(range(first, last + 1))
    explicit_count = _UNIT_COUNT.search(text)
    count = int(explicit_count.group(1)) if explicit_count else 10
    return WordPronunciationUnitsRequest(
        word=lexical.term,
        units=UnitKeywordRequest(
            word=lexical.term,
            count=count,
            grade=grade,
            volume=entities.volumes[0] if entities.volumes else None,
            grades=grades,
            all_units=explicit_count is None,
        ),
    )


def _pronunciation_lines(glossary: QAResult, term: str) -> tuple[list[str], list[dict]]:
    """Prefer SHA+SourceBlock checked IPA, never turn unchecked OCR into a fact."""
    rows = glossary.rows or []
    if not rows:
        return [
            f"**Phát âm “{term}”:** Chưa có mục từ Wordlist kèm "
            "phiên âm được xác minh trong dữ liệu sách. Không tự đoán IPA."
        ], []

    checked = [r for r in rows
               if r.get("kind") == "glossary_pronunciation_pdf_checked"]
    all_ipa = checked or [r for r in rows
                         if r.get("kind") == "glossary_pronunciation"]
    valid = [r for r in all_ipa
             if (r.get("label") or "").startswith("/")
             and (r.get("label") or "").endswith("/")
             and _SOURCE.fullmatch(str(r.get("graph", "")))
             and _BLOCK.fullmatch(str(r.get("block", "")))]
    if not valid:
        return [
            f"**Phát âm “{term}”:** Không tìm thấy phiên âm đủ nguồn "
            "trong Wordlist; không tự sinh IPA."
        ], []

    labels = []
    selected = []
    seen = set()
    for r in sorted(valid, key=lambda x: (
            int(x.get("grade") or 0), int(x.get("volume") or 0),
            int(x.get("page") or 0))):
        key = (r["grade"], r["volume"], r["page"], r["label"])
        if key in seen:
            continue
        seen.add(key)
        selected.append(r)
        qualifier = ("đã đối chiếu hình ảnh PDF"
                     if r.get("kind") == "glossary_pronunciation_pdf_checked"
                     else "OCR, chưa xác minh hình ảnh PDF")
        labels.append(
            f"- **{r['label']}** — Wordlist lớp {r['grade']}, "
            f"tập {r['volume']}, trang PDF {r['page']} "
            f"({qualifier}; SourceBlock {r['block']})."
        )
    return [f"**Phát âm của “{term}”:**", *labels], selected


def answer_word_pronunciation_units(service, question: str,
                                    request: WordPronunciationUnitsRequest
                                    ) -> QAResult:
    from .source_glossary_v3 import answer_word_entry

    entities = link_entities(question)
    intent = IntentDecision(
        "GET_WORD_PRONUNCIATION_AND_UNITS", .99,
        "composed_verified_wordlist_ipa_and_source_unit_membership",
        action="lookup", content_type="vocabulary",
    )
    unit = answer_unit_keyword_request(
        service, question, request.units,
    )
    pronunciation = answer_word_entry(
        service, question, term=request.word,
        intent=IntentDecision(
            "GET_WORD_PRONUNCIATION", .99,
            "source_wordlist_pronunciation", action="lookup",
            content_type="vocabulary",
        ),
        entities=entities,
    )
    pronounce_lines, pron_rows = _pronunciation_lines(
        pronunciation, request.word,
    )
    # Each facet retains independent exact graph/page/SourceBlock evidence.
    # Do not merge two independent SPARQL SELECT statements as one query.
    evidence = list(pron_rows) + list(unit.rows or [])
    graphs = sorted({r["graph"] for r in evidence
                     if _SOURCE.fullmatch(str(r.get("graph", "")))})
    lines = [
        f"**Tra cứu từ “{request.word}”: phát âm và các Unit xuất hiện.**",
        *pronounce_lines,
        "",
        "**Các Unit có nội dung chứa từ này:**",
        unit.answer_text,
    ]
    lines.append(
        "Việc một từ xuất hiện trong Unit chưa đủ để kết luận "
        "đó là từ vựng trọng tâm của bài."
    )
    return QAResult(
        question=question, intent=intent, entities=entities, planned=None,
        sparql_query=None, rows=evidence, graphs=graphs,
        answer_text="\n".join(lines), error=unit.error,
        context=service.context,
    )
