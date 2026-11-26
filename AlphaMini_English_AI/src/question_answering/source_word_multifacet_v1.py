"""Composed single-headword QA: meaning, pronunciation, N sourced sentences.

Never interpret an explicitly quoted target word as an anaphoric reference to
the previous vocabulary batch. Each requested facet is independent:
- checked Wordlist image-corrections can establish Vietnamese meaning/IPA;
- unreviewed Wordlist OCR is evidence of text, NOT an accepted sense or IPA;
- example sentences must be complete and contain the exact requested term
  in the explicitly scoped grade/volume, with their own SourceBlock citation.
Both KB and the KB-Dataset-backed RAG use the same typed request. The latter
never impersonates an RDF readback or imports another corpus.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .entity_linker import EntityLinkingResult, link_entities
from .intent_classifier import IntentDecision
from .lexical_intent_v3 import (
    parse_lexical_question, _MEANING_REQUEST, _PRON_REQUEST,
)
from .service import QAResult
from .source_sentence_batch_v3 import primary_request_clause

_SENTENCE_COUNT = re.compile(
    r"(?<![\w])(?P<count>\d{1,3}|một|hai|ba|bốn|năm|one|two|three|four|five)"
    r"\s*(?:câu|(?:english\s+)?sentences?|examples?)(?!\w)", re.I,
)
_NUMBER = {
    "một": 1, "hai": 2, "ba": 3, "bốn": 4, "năm": 5,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
}
_TERM = re.compile(r"[a-z][a-z -]{0,39}\Z", re.I)


@dataclass(frozen=True)
class WordMultifacetRequest:
    term: str
    count: int
    grade: int | None
    volume: int | None
    meaning: bool
    pronunciation: bool


def parse_word_multifacet(question: str) -> WordMultifacetRequest | None:
    """Parse a fresh, *named* headword and 2+ separate requested outcomes."""
    if not isinstance(question, str) or not 10 <= len(question) <= 700:
        return None
    main = primary_request_clause(question)
    word = parse_lexical_question(main)
    if word is None or not _TERM.fullmatch(word.term):
        return None
    sentence = _SENTENCE_COUNT.search(main)
    if sentence is None:
        return None
    meaning = bool(_MEANING_REQUEST.search(main))
    pronunciation = bool(_PRON_REQUEST.search(main))
    if not (meaning or pronunciation):
        return None  # existing single-facet example handler owns this
    count_text = sentence.group("count").casefold()
    count = int(count_text) if count_text.isdigit() else _NUMBER[count_text]
    entities = link_entities(main)
    if len(entities.grades) > 1 or len(entities.volumes) > 1:
        return None  # keep complex plural/multi-grade questions separate
    if entities.units or entities.pages or entities.lessons:
        return None  # let the narrower Unit/page-scoped engine handle them
    # A named new scope always overrides old dialogue context.
    return WordMultifacetRequest(
        term=word.term, count=count,
        grade=entities.grades[0] if entities.grades else None,
        volume=entities.volumes[0] if entities.volumes else None,
        meaning=meaning, pronunciation=pronunciation,
    )


def _verified_glossary_facets(rows: list[dict], request: WordMultifacetRequest
                             ) -> tuple[list[str], list[dict]]:
    """Use only SHA+SourceBlock image-reviewed corrected claims.

    Raw OCR text remains available in evidence, but never substitutes for a
    certified English sense or phoneme transcription.
    """
    lines = []
    selected = []
    kinds = (
        ("nghĩa", "glossary_meaning_pdf_checked", "Nghĩa tiếng Việt", "meaning"),
        ("phiên âm", "glossary_pronunciation_pdf_checked", "Phiên âm IPA",
         "pronunciation"),
    )
    for title, kind, label, flag in kinds:
        if not getattr(request, flag):
            continue
        checked = [
            r for r in rows
            if r.get("kind") == kind
            and isinstance(r.get("label"), str) and r["label"].strip()
            and r.get("graph") and r.get("block") and r.get("page")
        ]
        if checked:
            found = checked[0]
            selected.append(found)
            lines.append(
                f"{label}: {found['label']} "
                f"(đối chiếu ảnh PDF lớp {found['grade']}, tập {found['volume']}, "
                f"trang {found['page']}, SourceBlock {found['block']})."
            )
        else:
            raw = any(r.get("kind") == f"glossary_{flag if flag=='pronunciation' else 'meaning'}"
                      for r in rows)
            note = (
                "Có ô Wordlist OCR nhưng chưa đối chiếu hình ảnh gốc; "
                "không coi OCR là đáp án chuẩn."
                if raw else
                "Chưa tìm thấy mục Wordlist có nguồn cho mặt chữ này."
            )
            lines.append(
                f"{label}: chưa có dữ liệu được xác minh. "
                + note + (" Không tự sinh nghĩa." if flag == "meaning"
                          else " Không tự tạo IPA.")
            )
    return lines, selected


def _example_lines(rows: list[dict], request: WordMultifacetRequest):
    selected = []
    seen = set()
    matcher = re.compile(
        r"(?<![A-Za-z])" + re.escape(request.term) + r"(?![A-Za-z])", re.I
    )
    for row in rows:
        phrase = row.get("display_label")
        key = str(phrase).casefold()
        if (row.get("kind") != "usage_example"
                or not isinstance(phrase, str) or not matcher.search(phrase)
                or (request.grade is not None
                    and int(row.get("grade", 0)) != request.grade)
                or (request.volume is not None
                    and int(row.get("volume", 0)) != request.volume)
                or key in seen
                or not row.get("block") or not row.get("graph")):
            continue
        seen.add(key)
        selected.append(row)
        if len(selected) >= request.count:
            break
    lines = [
        f"Câu ví dụ chứa đúng từ “{request.term}”"
        + (f" trong lớp {request.grade}" if request.grade else "")
        + (f", tập {request.volume}" if request.volume else "")
        + f": {len(selected)}/{request.count} câu có nguồn."
    ]
    for i, row in enumerate(selected, 1):
        lines.append(
            f"{i}. {row['display_label']} "
            f"(lớp {row['grade']}, tập {row['volume']}, "
            f"PDF trang {row['page']}, SourceBlock {row['block']})."
        )
    if len(selected) < request.count:
        lines.append(
            f"Thiếu {request.count - len(selected)} câu có nguồn đạt tiêu chí. "
            "Không tự sinh câu ví dụ, không lấy câu của lớp khác để bù."
        )
    return lines, selected


def answer_word_multifacet(service, question: str, request: WordMultifacetRequest
                           ) -> QAResult:
    """KB/Fuseki branch: independently validate Wordlist and sentence facets."""
    from .source_glossary_v3 import answer_word_entry
    from .source_usage_examples_v3 import answer_word_usage

    intent = IntentDecision(
        "GET_WORD_MEANING_IPA_EXAMPLES", .99,
        "composed_explicit_word_source_glossary_and_scoped_sentences",
        action="lookup", content_type="vocabulary",
    )
    entities = link_entities(question)
    if not 1 <= request.count <= 20:
        return QAResult(
            question=question, intent=intent, entities=entities, planned=None,
            sparql_query=None, rows=[], graphs=[], context=service.context,
            error="requested_sentence_count_out_of_range",
            answer_text="Chỉ hỗ trợ 1–20 câu mỗi lượt; vui lòng chọn số câu nhỏ hơn.",
        )

    # Meaning/IPA must NOT inherit the sentence's grade 7 restriction:
    # user requests a word entry PLUS grade-7 usage; report which grade
    # the actual source Wordlist belongs to. No fake Grade-7 Wordlist row.
    glossary = answer_word_entry(
        service, f"Từ {request.term} nghĩa và phiên âm",
        term=request.term,
        intent=IntentDecision("GET_WORD_ENTRY", .99, "source_wordlist",
                              action="lookup", content_type="vocabulary"),
        entities=EntityLinkingResult(),
    )
    glossary_rows = glossary.rows or []
    meaning_lines, verified_facets = _verified_glossary_facets(
        glossary_rows, request,
    )
    sentence_entities = EntityLinkingResult(
        grades=[request.grade] if request.grade is not None else [],
        volumes=[request.volume] if request.volume is not None else [],
        requested_count=request.count,
    )
    usage = answer_word_usage(
        service, f"Lấy {request.count} câu dùng từ {request.term}",
        term=request.term,
        intent=IntentDecision("GET_WORD_USAGE", .99, "verified_source_sentences",
                              action="lookup", content_type="vocabulary"),
        entities=sentence_entities,
        ignore_context=True,
    )
    example_lines, examples = _example_lines(usage.rows or [], request)
    # Distinguish the confirmed RDF identity of an OCR cell from its
    # unreviewed semantic accuracy. A reviewer-corrected cell is distinct
    # evidence, never silently overwrites the immutable OCR text.
    rows = [
        {
            **row,
            "source_validation": "fuseki_sourceblock_readback",
            "content_review": (
                "pdf_image_checked"
                if row.get("kind", "").endswith("_pdf_checked")
                else "raw_ocr_not_content_reviewed"
            ),
        }
        for row in [*glossary_rows, *examples]
    ]
    graphs = sorted({r["graph"] for r in rows if r.get("graph")})
    meaning_verified = any(
        r.get("kind") == "glossary_meaning_pdf_checked" for r in glossary_rows
    )
    ipa_verified = any(
        r.get("kind") == "glossary_pronunciation_pdf_checked" for r in glossary_rows
    )
    # SourceQuery is a trace of the REAL executed SELECT for each fact,
    # rather than one invented query joining independent scopes. In
    # particular, a Grade 7 example SELECT returning zero rows still
    # demonstrates that Fuseki was queried.
    source_queries = []
    if glossary.sparql_query:
        source_queries.append({
            "facet": "wordlist",
            "sparql": glossary.sparql_query,
            "result_rows": len(glossary_rows),
            "status": "sourceblock_matched" if glossary_rows else "no_wordlist",
        })
    if usage.sparql_query:
        source_queries.append({
            "facet": "usage_examples",
            "sparql": usage.sparql_query,
            "result_rows": len(examples),
            "status": "sourceblock_matched" if examples else "no_matching_sentence",
            "grade": request.grade,
            "volume": request.volume,
        })
    source_coverage = {
        "wordlist_source_found": bool(glossary_rows),
        "meaning": "pdf_image_checked" if meaning_verified else "unverified",
        "ipa": "pdf_image_checked" if ipa_verified else "unverified",
        "examples_requested": request.count,
        "examples_found": len(examples),
        "example_grade": request.grade,
        "status": (
            "verified_requested_facets"
            if (not request.meaning or meaning_verified)
            and (not request.pronunciation or ipa_verified)
            and len(examples) == request.count
            else "partial_source_evidence"
        ),
    }
    lines = [
        f"Tra cứu từ “{request.term}” — yêu cầu {request.count} câu ví dụ"
        + (f" lớp {request.grade}" if request.grade else "")
        + (f", tập {request.volume}" if request.volume else "") + ".",
        "Nguồn chính: KB / Fuseki — Wordlist và SourceBlock PDF "
        "(truy vấn SPARQL độc lập cho từ vựng và câu ví dụ).",
        *meaning_lines,
        *example_lines,
    ]
    if not verified_facets:
        lines.append(
            "Bằng chứng hiện có chỉ xác nhận mặt chữ OCR của Wordlist, "
            "chưa xác nhận được nghĩa/IPA. Không tự suy ra từ dữ liệu RAG."
        )
    lines.append(
        "Một từ trong Wordlist có thể thuộc lớp khác với lớp yêu cầu "
        "lấy câu ví dụ; phạm vi câu luôn được kiểm tra độc lập. "
        "Các phần chưa đủ bằng chứng được giữ nguyên, không tự bổ sung."
    )
    # A partial result remains useful. Do not erase the verified Wordlist
    # just because the explicitly scoped Grade 7 sentence search found 0.
    return QAResult(
        question=question, intent=intent, entities=entities,
        planned=None,
        sparql_query=(
            glossary.sparql_query or usage.sparql_query
        ),
        rows=rows, graphs=graphs, answer_text="\n".join(lines),
        error=None, context=service.context,
        source_queries=source_queries, source_coverage=source_coverage,
    )
