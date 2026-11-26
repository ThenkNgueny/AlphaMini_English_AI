"""Source-backed answer for page grammar, sentence patterns, example sentences.

Fallback exists because typed RDF queries sometimes have no entity even when
the underlying SourceBlock has the requested content_type. Do not treat a
taxonomy mismatch as a missing PDF page. Provenance is retained verbatim.
"""
from __future__ import annotations

from src.question_answering.entity_linker import EntityLinkingResult
from src.question_answering.graph_scope import resolve_scope
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.service import QAResult, QAService

from .source_exercise_v3 import _exercise_blocks_query

_TYPES = {
    "GET_GRAMMAR": (("grammar",), "ngữ pháp"),
    "GET_SENTENCE": (("sentence_pattern", "example_sentence"), "mẫu câu và câu ví dụ"),
    "GET_TOPIC": (("topic",), "chủ đề"),
}


def source_typed_page_content(
    service: QAService,
    question: str,
    *,
    entities: EntityLinkingResult,
    intent: IntentDecision,
) -> QAResult:
    if intent.intent not in _TYPES:
        raise ValueError("Unsupported source-backed page content intent")
    explicit_page = bool(entities.pages)
    explicit_unit = bool(entities.units)
    explicit_grade = bool(entities.grades)
    explicit_volume = bool(entities.volumes)
    entities = service._apply_context(entities)
    if explicit_page and not explicit_unit:
        # A PDF page explicitly named by the user overrides stale Unit/Lesson.
        entities.units = []
        entities.lessons = []
        if service.context:
            service.context.unit = None
            service.context.lesson = None
    if explicit_grade and not explicit_volume:
        # "Page 20, grade 4" must not silently inherit last book's volume.
        entities.volumes = []
        if service.context:
            service.context.volume = None
    idx = service._graph_index()
    scope = resolve_scope(idx, entities, extra_graphs=service.graphs)
    page = int(entities.pages[0])
    graphs = [uri for uri in scope.graphs if uri in idx.dataset_graphs]
    if not graphs:
        return QAResult(
            question=question,intent=intent,entities=entities,planned=None,
            sparql_query=None,rows=[],graphs=[],scope=scope,context=service.context,
            answer_text=f"Không tìm được graph nguồn tương ứng với trang PDF {page}.",
            error="source_scope_not_found",
        )
    sparql = _exercise_blocks_query(page, graphs)
    results = service.fuseki.query(sparql)
    records = service._bindings_to_rows(
        results.get("results", {}).get("bindings", [])
    )
    accepted, content_label = _TYPES[intent.intent]
    rows = [
        {
            "kind": row.get("sourceKind", ""),
            "label": row.get("label", ""),
            "block": row.get("blockId", ""),
            "pageNum": row.get("pageNum", ""),
            "pdf": row.get("pdf", ""),
            "graph": row.get("g", ""),
        }
        for row in records
        if row.get("sourceKind") in accepted and row.get("label", "").strip()
    ]
    source = (
        scope.book.label_en if scope.book else
        ", ".join(sorted({r.get("pdf", "") for r in records if r.get("pdf")}))
    )
    if rows:
        lines = [
            f"Trang PDF {page} — {source}: tìm thấy {len(rows)} khối "
            f"văn bản được gán loại {content_label}."
        ]
        for n, row in enumerate(rows, 1):
            lines.append(f"{n}. {row['label']}")
            lines.append(f"   Nguồn: block {row['block']}, trang PDF {page}.")
        lines.append(
            "Đây là nội dung trích từ SourceBlock, có thể cần rà soát OCR "
            "và phân loại ngữ nghĩa; không tự suy diễn thêm nội dung hình ảnh."
        )
        issue = None
    else:
        lines = [
            f"Trang PDF {page} — {source}: "
            + (
                f"có {len(records)} block văn bản nhưng chưa có block được "
                f"phân loại là {content_label}. Cần kiểm tra Mapping/taxonomy "
                "hoặc giới hạn dữ liệu ảnh."
                if records else
                "chưa tìm được SourceBlock; cần kiểm tra dữ liệu trang và đồng bộ RDF."
            )
        ]
        issue = "source_type_mapping_gap" if records else "source_page_without_blocks"
    return QAResult(
        question=question,intent=intent,entities=entities,planned=None,
        sparql_query=sparql,rows=rows,answer_text="\n".join(lines),error=issue,
        raw_bindings=results.get("results", {}).get("bindings", []),
        graphs=graphs,scope=scope,context=service.context,
    )
