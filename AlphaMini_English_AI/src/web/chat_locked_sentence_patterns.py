"""Fast, exact listing of printed sentence patterns from a locked Unit.

This is a source listing, not a new grammar rule or an arbitrary OCR search.
"""
from __future__ import annotations

import re

from src.question_answering.semantic_facets_v3 import fold
from src.question_answering.source_typed_listing_v3 import _sentence_complete_candidate
from src.rag.pipeline_adapter import KBRagResult
from src.rag.word_multifacet import _citation

_SCOPE = re.compile(r"\b(?:unit|lop|khoi|grade|tap|volume|vol)\s+\d{1,2}\b")
_PATTERN = re.compile(
    r"(?:(?:cho(?: biet)?|lay|tim|liet ke|show|list|give)"
    r"(?: (?:em|minh|toi|me|us))? )?"
    r"(?:(?P<count>\d{1,3}) )?(?:cac )?"
    r"(?:mau cau|cau mau|sentence patterns?|sample sentences?)"
    r"(?: (?:co gi|la gi|nao|nhe|please))*\Z"
)
_GLUE = re.compile(r"\b(?:trong|cua|thuoc|of|in|global success)\b")


def pattern_count(question: str) -> int | None:
    """Recognize only a direct request for patterns, not a new composition."""
    query = re.sub(r"(?i)\b(unit|lop|khoi|grade|tap|volume|vol)(?=\d)", r"\1 ", fold(question))
    query = " ".join(_GLUE.sub(" ", _SCOPE.sub(" ", query)).split())
    matched = _PATTERN.fullmatch(query)
    if not matched:
        return None
    requested = matched.group("count")
    return int(requested) if requested is not None else 5


def locked_sentence_patterns(question: str, *, reader, grade: int, unit: int,
                             volume: int | None = None, graph: str | None = None):
    requested = pattern_count(question)
    if requested is None:
        return None
    intent = "GET_ENGLISH_SENTENCES"
    proofs = []
    answer_lines = []
    seen = set()

    def result(status, answer):
        return KBRagResult(
            question=question, status=status, intent=intent, answer=answer,
            sources=proofs, retrieved_chunks=[],
            query_analysis={"grade": grade, "volume": volume, "unit_number": unit},
            retrieval_trace={"route":"locked_printed_sentence_patterns", "embedding_executed":False},
            warnings=[], speech_text="", format_mode="rag_exact_source",
            generation_trace={"validation_status":"source_bound_no_generation"},
        )

    if not 1 <= requested <= 30:
        return result("insufficient_evidence", "Hãy chọn từ 1 đến 30 mẫu câu của bài.")
    for candidate_volume in ((volume,) if volume is not None else (1, 2)):
        try:
            book = reader.registered_source(grade,candidate_volume)
            registered_graph = "urn:alphamini:kb-v3:source:" + book.source_sha256
            if graph is not None and graph != registered_graph:
                continue
            owner = reader._unit_pages(book)
            if unit not in owner.values():
                continue
            data = reader._dataset(book)
        except (OSError,ValueError,TypeError,KeyError):
            continue
        for page in data.get("pages", ()):
            no = page.get("page_number")
            if owner.get(no) != unit:
                continue
            for block in page.get("blocks", ()):
                if block.get("content_type") != "sentence_pattern":
                    continue
                block_id = block.get("block_id")
                value = str(block.get("normalized_text") or "").strip()
                # Numbered exercise questions are not silently promoted to
                # patterns. Skip placeholders and OCR-cut/merged fragments.
                if (not block_id or not re.match(r"^[A-Z]", value)
                        or re.search(r"[_…]|\.\.\.| / ", value)
                        or not _sentence_complete_candidate(value)):
                    continue
                identity = " ".join(value.casefold().split())
                if identity in seen:
                    continue
                seen.add(identity)
                src = _citation(book,no,block_id,value,unit=unit,
                                role="printed_sentence_pattern",number=len(proofs)+1)
                proofs.append(src)
                answer_lines.append(f"{len(proofs)}. {value} (Lớp {grade}, tập {candidate_volume}, PDF trang {no})")
                if len(proofs) == requested:
                    break
            if len(proofs) == requested:
                break
        if len(proofs) == requested:
            break
    if not proofs:
        return result("insufficient_evidence",
                      f"Chưa tìm thấy mẫu câu in trong sách có thể xác minh ở lớp {grade}, Unit {unit}.")
    intro = f"**Mẫu câu từ sách trong Unit {unit}, lớp {grade}**"
    if len(proofs) < requested and re.search(r"\b\d{1,3}\s+(?:mau cau|cau mau|sentence patterns?|sample sentences?)\b", fold(question)):
        intro += f" (có nguồn cho {len(proofs)}/{requested} mẫu)"
    return result("answered", intro + "\n\n" + "\n".join(answer_lines)
                  + "\n\nCác câu trích từ khối văn bản của PDF, không phải công thức ngữ pháp được suy ra.")
