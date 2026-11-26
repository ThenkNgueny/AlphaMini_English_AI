"""Count the REQUESTED source-backed RDF content type, not Unit count.

All SPARQL reads are scoped to verified source SHA graphs in the separate
/AlphaminiEnglishAi primary Dataset supplied by SourceBackedV3QA. Results distinguish
OCR-labelled SourceBlocks, distinct OCR labels and human-reviewed vocabulary.
No changes to Fuseki, source PDFs, or gold review labels.
"""
from __future__ import annotations

import re

from .entity_linker import EntityLinkingResult
from .intent_classifier import IntentDecision
from .service import QAResult, QAService
from .source_typed_listing_v3 import (
    _SOURCE_GRAPH_RE, _source_ranges, _allowed_page_ranges,
)

_KINDS = {
    "vocabulary": ("vocabulary", "từ vựng"),
    "grammar": ("grammar", "ngữ pháp"),
    "sentence": ("sentence_pattern", "mẫu câu"),
}


def source_typed_count(
    service: QAService,
    question: str,
    *,
    entities: EntityLinkingResult,
    intent: IntentDecision,
) -> QAResult:
    """Count distinct source IDs and labels for one exact RDF content kind."""
    entities=service._apply_context(entities)
    content=[x for x in entities.content_types if x in _KINDS]
    if len(content)!=1:
        raise ValueError("Source-type count requires exactly one supported type")
    kind,noun=_KINDS[content[0]]
    index=service._graph_index()
    selected=[
        g for g in index.dataset_graphs
        if _SOURCE_GRAPH_RE.fullmatch(g)
        and index.dataset_books.get(g)
        and (not entities.grades or index.dataset_books[g][0].grade in entities.grades)
        and (not entities.volumes or index.dataset_books[g][0].volume in entities.volumes)
    ]
    if not selected:
        return QAResult(
            question=question,intent=intent,entities=entities,planned=None,
            sparql_query=None,rows=[],graphs=[],context=service.context,
            answer_text="Không có sách Global Success phù hợp lớp/tập được hỏi.",
            error="source_scope_not_found",
        )
    if entities.lessons and not entities.units:
        return QAResult(
            question=question,intent=intent,entities=entities,planned=None,
            sparql_query=None,rows=[],graphs=selected,context=service.context,
            answer_text="Hãy nêu Unit kèm Lesson để tránh đếm nhầm các Lesson cùng số.",
            error="ambiguous_lesson_scope",
        )
    bounds=_allowed_page_ranges(_source_ranges(service,selected),entities)
    if entities.pages and (entities.units or entities.lessons):
        bounds=[(g,p,p+1) for g,start,stop in bounds for p in entities.pages
                if start<=p<stop]
    if not bounds:
        return QAResult(
            question=question,intent=intent,entities=entities,planned=None,
            sparql_query=None,rows=[],graphs=selected,context=service.context,
            answer_text="Không tìm được mốc Unit/trang hợp lệ trong RDF nguồn để đếm.",
            error="source_scope_not_found",
        )
    for graph,start,stop in bounds:
        if not _SOURCE_GRAPH_RE.fullmatch(graph) or not 1<=start<stop<=100000:
            raise ValueError("Unverified source graph or page bounds")
    graph_values=" ".join(f"<{g}>" for g in sorted({g for g,_,_ in bounds}))
    filters=" ||\n".join(
        f"(?g=<{g}> && ?pageNum>={start} && ?pageNum<{stop})"
        for g,start,stop in bounds
    )
    sparql=f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT (COUNT(DISTINCT ?b) AS ?sourceBlocks)
       (COUNT(DISTINCT LCASE(STR(?label))) AS ?ocrLabels)
WHERE {{
  VALUES ?g {{ {graph_values} }}
  GRAPH ?g {{
    ?b a ex:SourceBlock ;
       ex:sourceContentType "{kind}" ;
       ex:labelEn ?label ;
       ex:partOfPage ?page .
    ?page ex:pageNumber ?pageNum .
  }}
  FILTER({filters})
}}"""
    raw=service.fuseki.query(sparql)
    bindings=service._bindings_to_rows(raw.get("results",{}).get("bindings",[]))
    if len(bindings)!=1:
        raise ValueError("FUSEKI aggregate count requires exactly one result")
    occurrences=int(bindings[0]["sourceBlocks"])
    distinct=int(bindings[0]["ocrLabels"])
    grades=", ".join(map(str,sorted(entities.grades))) if entities.grades else "1–5 (đã nạp)"
    detail=f"lớp {grades}"
    if entities.volumes:
        detail+=f", tập {', '.join(map(str,entities.volumes))}"
    if entities.units:
        detail+=f", Unit {', '.join(map(str,entities.units))}"
    if entities.pages:
        detail+=f", trang PDF {', '.join(map(str,entities.pages))}"
    answer=(
        f"Trong nguồn Global Success {detail}, có {occurrences} khối dữ liệu "
        f"được phân loại “{noun}”, tương ứng {distinct} nhãn OCR khác nhau.\n"
        "Đây là số lượng từ SourceBlock/OCR, KHÔNG phải số từ vựng "
        "hay kiến thức ngữ pháp đã được người kiểm duyệt xác nhận."
    )
    return QAResult(
        question=question,intent=intent,entities=entities,
        planned=None,sparql_query=sparql,rows=[{
            "kind":f"source_type_count_{kind}",
            "label":noun,"sourceBlocks":str(occurrences),
            "distinctOcrLabels":str(distinct),
        }],
        answer_text=answer,error=None,
        raw_bindings=raw.get("results",{}).get("bindings",[]),
        graphs=sorted({g for g,_,_ in bounds}),context=service.context,
    )
