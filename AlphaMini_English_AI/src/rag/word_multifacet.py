"""Read-only RAG-only word facets from the ONE registered KB Dataset.

No Fuseki call, no invented dictionary meanings or IPA, no secondary corpus,
no requirement for a Unit when a user explicitly asks across a grade. A
registered physical source and SourceBlock text prove only *what was printed*
by OCR; spelling/IPA/meaning require independent source-image checks.
"""
from __future__ import annotations

import re
from typing import Any

from src.question_answering.source_glossary_v3 import (
    glossary_rows_for_term, _visually_checked_overrides,
)
from src.question_answering.source_sentence_fallback_v3 import (
    verified_sentence_spans,
)
from src.question_answering.source_sentence_quality_v3 import (
    sentence_term_usage_score,
)
from src.question_answering.source_word_multifacet_v1 import (
    WordMultifacetRequest,
)
from .kb_adapter import KBDataReader, KBSource

_BLOCK = re.compile(r"d[0-9a-z-]{10,100}\Z")
_SOURCE_PREFIX = "urn:alphamini:kb-v3:source:"
_ALLOWED_SENTENCE_TYPES = {
    "example_sentence", "dialogue", "sentence_pattern",
    "other", "grammar", "exercise",
}


def _sources(reader: KBDataReader, *, selected_graph: str | None,
             grade: int | None = None,
             volume: int | None = None) -> list[tuple[KBSource, dict]]:
    books = []
    for current_grade in ([grade] if grade is not None else range(1, 13)):
        for current_vol in ([volume] if volume is not None else (1, 2)):
            try:
                registered = reader.registered_source(current_grade, current_vol)
                graph = _SOURCE_PREFIX + registered.source_sha256
                if selected_graph is not None and selected_graph != graph:
                    continue
                data = reader._dataset(registered)
                books.append((registered, data))
            except (ValueError, FileNotFoundError):
                continue
    return books


def _citation(source: KBSource, page: int, block: str,
              text: str, *, unit: int | None,
              role: str, number: int) -> dict[str, Any]:
    return {
        "citation": f"S{number}",
        "source_type": "kb_canonical_source_block",
        "verification_status": "kb_canonical_text_not_teacher_approved",
        "source_graph": _SOURCE_PREFIX + source.source_sha256,
        "source_sha256": source.source_sha256,
        "source_block_ids": [block],
        "document_id": source.dataset_id,
        "grade": source.grade, "volume": source.volume,
        "unit_number": unit,
        "unit_title": None, "pdf_page": page, "printed_page": None,
        "excerpt": text[:720], "content": text[:720],
        "evidence_role": role,
    }


def run_dataset_word_multifacet(
    question: str, request: WordMultifacetRequest, *,
    reader: KBDataReader | None = None,
    selected_graph: str | None = None,
):
    # Defer this import to avoid circular imports with pipeline_adapter.
    from .pipeline_adapter import KBRagResult
    reader = reader or KBDataReader()
    sources = []
    lines = [f"**Tra cứu từ “{request.term}” theo Dataset KB (chỉ RAG).**"]
    warnings = ["wordlist_ocr_not_teacher_approved"]
    if not 1 <= request.count <= 20:
        return KBRagResult(
            question=question, status="insufficient_evidence",
            intent="GET_WORD_MEANING_IPA_EXAMPLES",
            answer="Mỗi lượt chỉ hỗ trợ 1–20 câu có nguồn.",
            sources=[], retrieved_chunks=[], query_analysis={},
            retrieval_trace={"source": "registered_kb_dataset"},
            warnings=["count_out_of_range"], speech_text="",
            format_mode="rag_kb_word_facet", generation_trace={},
            lexical_coverage={"requested": request.count, "found": 0},
        )

    catalogue = _sources(reader, selected_graph=selected_graph)
    checked_ipa = checked_meaning = None
    unchecked_wordlist = None
    used_source = set()
    for source, data in catalogue:
        words = glossary_rows_for_term(
            data, request.term, grade=source.grade, volume=source.volume
        )
        for word in words:
            fields = {field: (block, text) for field, block, text in word.parts}
            block, original = fields.get("headword", (None, ""))
            if (unchecked_wordlist is None and block
                    and _BLOCK.fullmatch(block)):
                unchecked_wordlist = (source, word.page, block, original)
            meaning, ipa, _checked = _visually_checked_overrides(word)
            if (request.meaning and checked_meaning is None and meaning
                    and fields.get("meaning")
                    and _BLOCK.fullmatch(fields["meaning"][0])):
                checked_meaning = (meaning, source, word.page,
                                   fields["meaning"][0], fields["meaning"][1])
            if (request.pronunciation and checked_ipa is None and ipa
                    and fields.get("pronunciation")
                    and _BLOCK.fullmatch(fields["pronunciation"][0])):
                checked_ipa = (ipa, source, word.page,
                               fields["pronunciation"][0],
                               fields["pronunciation"][1])

    def source_reference(item, role):
        value, source, page, block, original = item
        signature = (source.source_sha256, block)
        if signature not in used_source:
            used_source.add(signature)
            sources.append(_citation(
                source, page, block, original, unit=None, role=role,
                number=len(sources) + 1,
            ))
        return (f"lớp {source.grade}, tập {source.volume}, "
                f"PDF trang {page}, SourceBlock {block}")

    if request.meaning:
        if checked_meaning:
            note = source_reference(checked_meaning, "glossary_image_checked_not_teacher_approved")
            lines.append(f"**Nghĩa tiếng Việt:** {checked_meaning[0]} ({note}, đối chiếu ảnh PDF).")
        else:
            lines.append("**Nghĩa tiếng Việt:** chưa có bản đối chiếu ảnh PDF; "
                         "không tự sinh nghĩa từ Wordlist OCR.")
    if request.pronunciation:
        if checked_ipa:
            note = source_reference(checked_ipa, "glossary_image_checked_not_teacher_approved")
            lines.append(f"**Phiên âm IPA:** {checked_ipa[0]} ({note}, đối chiếu ảnh PDF).")
        else:
            lines.append("**Phiên âm IPA:** chưa có bản đối chiếu ảnh PDF; "
                         "không tự tạo phiên âm từ OCR lỗi.")

    if unchecked_wordlist and not checked_meaning and not checked_ipa:
        source, page, block, raw = unchecked_wordlist
        if (source.source_sha256, block) not in used_source:
            used_source.add((source.source_sha256, block))
            sources.append(_citation(
                source, page, block, raw, unit=None,
                role="wordlist_headword_only_unreviewed_ocr",
                number=len(sources) + 1,
            ))
        lines.append(
            f"Wordlist có từ “{request.term}” ở lớp {source.grade}, "
            f"tập {source.volume}, PDF trang {page}; "
            "đây chỉ xác minh mặt chữ, không xác minh nghĩa/IPA."
        )

    matcher = re.compile(
        r"(?<![A-Za-z])" + re.escape(request.term) + r"(?![A-Za-z])", re.I
    )
    example_candidates = []
    example_books = _sources(
        reader, selected_graph=selected_graph,
        grade=request.grade, volume=request.volume,
    )
    for source, data in example_books:
        owner = reader._unit_pages(source)
        for page in data.get("pages", []):
            page_number = int(page.get("page_number") or 0)
            unit = owner.get(page_number)
            if unit is None:
                continue  # No book-map/Wordlist/TOC assigned to Unit by guess.
            for block in page.get("blocks") or []:
                if block.get("content_type") not in _ALLOWED_SENTENCE_TYPES:
                    continue
                raw = str(block.get("normalized_text") or "").strip()
                block_id = str(block.get("block_id") or "")
                if (request.term.casefold() not in raw.casefold()
                        or not _BLOCK.fullmatch(block_id)):
                    continue
                for sentence in verified_sentence_spans(raw, matcher):
                    score = sentence_term_usage_score(sentence, request.term)
                    if score is None:
                        continue
                    example_candidates.append((
                        score, source, page_number, unit, block_id, raw, sentence,
                    ))
    example_candidates.sort(
        key=lambda x: (-x[0], x[1].grade, x[1].volume, x[2], x[4])
    )
    chosen = []
    seen = set()
    for score, source, page, unit, block, raw, sentence in example_candidates:
        if sentence.casefold() in seen:
            continue
        seen.add(sentence.casefold())
        chosen.append((source, page, unit, block, raw, sentence))
        if len(chosen) == request.count:
            break
    lines.append(
        f"**Câu tiếng Anh có nguồn chứa “{request.term}”"
        + (f" trong lớp {request.grade}" if request.grade is not None else "")
        + f": {len(chosen)}/{request.count}.**"
    )
    for i, (source, page, unit, block, raw, sentence) in enumerate(chosen, 1):
        sources.append(_citation(
            source, page, block, raw, unit=unit,
            role="verified_source_sentence_fragment_not_teacher_approved",
            number=len(sources) + 1,
        ))
        lines.append(
            f"{i}. **{sentence}** (lớp {source.grade}, tập {source.volume}, "
            f"Unit {unit}, PDF trang {page}, SourceBlock {block})."
        )
    if len(chosen) < request.count:
        lines.append(
            f"**Thiếu {request.count-len(chosen)} câu có nguồn.** "
            "Không tự sinh câu, không lấy lớp khác bù vào."
        )
        warnings.append("scoped_sentences_missing")
    lines.append(
        "Chế độ chỉ RAG đọc Dataset đã đăng ký, không truy vấn Fuseki. "
        "Các SourceBlock là văn bản OCR nguồn, chưa đồng nghĩa với "
        "WordSense hoặc IPA được giáo viên duyệt."
    )
    return KBRagResult(
        question=question, status="answered" if sources else "insufficient_evidence",
        intent="GET_WORD_MEANING_IPA_EXAMPLES",
        answer="\n".join(lines),
        sources=sources, retrieved_chunks=[], query_analysis={
            "term": request.term, "grade": request.grade,
            "volume": request.volume, "requested_sentences": request.count,
            "requested_facets": [
                x for x, selected in (("meaning", request.meaning),
                                      ("pronunciation", request.pronunciation),
                                      ("sentences", True)) if selected
            ],
        },
        retrieval_trace={"source": "registered_kb_dataset",
                         "source_count": len(catalogue),
                         "matching_sentences": len(chosen)},
        warnings=warnings, speech_text="",
        format_mode="rag_kb_word_facet",
        generation_trace={"requested_mode": "deterministic",
                          "validation_status": "source_bound_not_teacher_reviewed",
                          "remote_api_used": False},
        lexical_coverage={"requested": request.count, "found": len(chosen)},
    )
