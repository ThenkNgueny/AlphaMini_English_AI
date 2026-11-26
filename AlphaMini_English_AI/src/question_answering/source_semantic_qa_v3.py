"""Read-only, schema-compiled QA for composed educational knowledge requests.

The user question is interpreted as facets + scope + operation. A bounded
SPARQL compiler maps these facets to the OWL evidence types present in the
ONE Fuseki Dataset, joins physical SHA SourceBlocks and returns actual OCR
provenance. No answers or grade-specific examples are hardcoded.
"""
from __future__ import annotations

from dataclasses import replace
import re

from .entity_linker import EntityLinkingResult
from .intent_classifier import IntentDecision
from .semantic_facets_v3 import interpret
from .semantic_query_planner_v3 import compile_query
from .service import QAResult, QAService
from .source_exercise_v3 import _exercise_blocks_query
from .source_typed_listing_v3 import (
    _SOURCE_GRAPH_RE, _source_ranges, _allowed_page_ranges,
)

_MAX_DISPLAY = 12
_REVIEW_LABEL = re.compile(r"review\s*(\d{1,2})\s*", re.I)


def _semantic_bounds(service, entities):
    """Honor explicit slots and use RDF Unit/Lesson spans, not guessed pages."""
    explicit_grade, explicit_vol, explicit_page = (
        bool(entities.grades), bool(entities.volumes), bool(entities.pages)
    )
    explicit_unit, explicit_lesson = bool(entities.units), bool(entities.lessons)
    entities = service._apply_context(entities)
    if explicit_grade and not explicit_vol:
        entities.volumes = []
        if service.context:
            service.context.volume = None
    if (explicit_grade or explicit_vol or explicit_page) and not explicit_unit:
        entities.units = []
        if not explicit_lesson:
            entities.lessons = []
        if service.context:
            service.context.unit = None
            if not explicit_lesson:
                service.context.lesson = None
    idx = service._graph_index()
    selected = sorted(
        graph for graph in idx.dataset_graphs
        if _SOURCE_GRAPH_RE.fullmatch(graph)
        and idx.dataset_books.get(graph)
        and (not entities.grades or
             idx.dataset_books[graph][0].grade in entities.grades)
        and (not entities.volumes or
             idx.dataset_books[graph][0].volume in entities.volumes)
    )
    if entities.lessons and not entities.units:
        return entities, selected, [], "ambiguous_lesson_scope"
    if entities.pages and not entities.units:
        bounds = [(graph, page, page + 1) for graph in selected
                  for page in entities.pages]
    elif entities.units or entities.lessons:
        bounds = _allowed_page_ranges(_source_ranges(service, selected), entities)
        if entities.pages:
            bounds = [(graph, page, page + 1) for graph, start, stop in bounds
                      for page in entities.pages if start <= page < stop]
    else:
        bounds = [(graph, 7, 100000) for graph in selected]
    return entities, selected, bounds, None


def answer_semantic_evidence(
    service: QAService,
    question: str,
    *,
    entities: EntityLinkingResult,
    intent: IntentDecision,
) -> QAResult:
    request = interpret(question)
    if request is None or not request.facets:
        raise ValueError("No interpretable ontology facets")
    if "dialogue" in request.facets:
        raise ValueError("Dialogue needs source-verified speaker-pair retrieval")
    entities, selected, bounds, issue = _semantic_bounds(service, entities)
    if issue or not selected or not bounds:
        reason = issue or ("source_scope_not_found" if not selected
                           else "source_unit_range_missing")
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=None, rows=[], graphs=selected,
            answer_text=(
                "Chưa đủ phạm vi nguồn để truy xuất chính xác. "
                "Hãy chỉ rõ lớp/tập và nếu dùng Lesson, cần thêm Unit."
            ),
            error=reason, context=service.context,
        )
    requested = tuple(f for f in request.facets if f != "dialogue")
    if not requested:
        raise ValueError("No evidence classes for this semantic request")
    query_plan = compile_query(request, bounds)
    sparql = query_plan.sparql
    response = service.fuseki.query(sparql)
    data = service._bindings_to_rows(
        response.get("results", {}).get("bindings", []))
    fallback = False
    if not data and "test" in requested and len(requested) == 1:
        # Only if no Test class matched the source scope; expose fallback.
        query_plan = compile_query(
            replace(request, facets=("review",)), bounds,
        )
        sparql = query_plan.sparql
        response = service.fuseki.query(sparql)
        data = service._bindings_to_rows(
            response.get("results", {}).get("bindings", []))
        fallback = bool(data)

    if request.operation == "count":
        rows = [
            {"facet": row["facet"], "count": int(row["n"]),
             "source": "SOURCE_EVIDENCE_BLOCK_COUNT_NOT_SOLVED_TASK_COUNT"}
            for row in data if row.get("n") is not None
        ]
        answer = "\n".join(
            f"{r['facet']}: {r['count']} khối chứng cứ nguồn (không phải số bài đã kiểm duyệt)."
            for r in rows
        ) or "Không thấy khối chứng cứ phù hợp; cần kiểm tra phân loại OCR."
        if fallback:
            answer = ("Không tìm được mục Test độc lập đã xác minh. "
                      "Các số sau là số mục Review/Self-check, KHÔNG phải đề thi:\n"
                      + answer)
        return QAResult(
            question=question,intent=intent,entities=entities,planned=None,
            sparql_query=sparql,rows=rows,answer_text=answer,
            error=None if rows else "no_semantic_evidence",
            raw_bindings=response.get("results",{}).get("bindings",[]),
            graphs=selected,context=service.context,
        )

    # A semantic filter such as "Review 3" is applied to the RDF title, not
    # assumed from neighboring page numbers or from arbitrary OCR fragments.
    if set(requested) <= {"review","test"} and request.review_subtype:
        def _section_matches(row):
            label = str(row.get("text") or "").strip()
            subtype = request.review_subtype
            if subtype == "self_check":
                return bool(re.fullmatch(r"self[- ]check", label, re.I))
            if subtype == "fun_time":
                match = re.fullmatch(r"fun\s*time\s*(\d{0,2})", label, re.I)
                return bool(match) and (request.review_number is None or
                                        match.group(1) == str(request.review_number))
            if subtype == "extension":
                return bool(re.fullmatch(r"extension activities", label, re.I))
            match = _REVIEW_LABEL.fullmatch(label)
            return bool(match) and (request.review_number is None or
                                   int(match.group(1)) == request.review_number)
        data = [row for row in data if _section_matches(row)]
    if not data:
        return QAResult(
            question=question,intent=intent,entities=entities,
            planned=None,sparql_query=sparql,rows=[],graphs=selected,
            answer_text=(
                "Không tìm được chứng cứ phù hợp trong các graph nguồn đã "
                "định danh. Đây chưa phải bằng chứng sách không có nội dung; "
                "OCR hoặc mapping có thể còn thiếu."
            ),
            error="no_semantic_evidence",
            raw_bindings=response.get("results",{}).get("bindings",[]),
            context=service.context,
        )
    # Distinct physical source evidence, independent of the user's wording.
    unique = {}
    for row in data:
        # "exercise" and "activity" may share one typed SourceBlock.
        # A physical occurrence must never be counted or rendered twice
        # simply because two query facets select the same ontology class.
        key = (row.get("src"),row.get("page"),row.get("blockId"))
        if key not in unique:
            unique[key] = row.copy()
            unique[key]["all_facets"] = {row["facet"]}
        else:
            unique[key]["all_facets"].add(row["facet"])
    found = list(unique.values())
    part = max(1,entities.list_part)
    per_page = min(_MAX_DISPLAY, max(1,entities.requested_count or _MAX_DISPLAY))
    start = (part-1)*per_page
    candidates = found[start:start+per_page]
    page_cache = {}
    rows = []
    for row in candidates:
        graph, page = row["src"], int(row["page"])
        key = (graph, page)
        if key not in page_cache:
            raw_page = service.fuseki.query(_exercise_blocks_query(page, [graph]))
            page_cache[key] = service._bindings_to_rows(
                raw_page.get("results",{}).get("bindings",[]))
        source = [
            block for block in page_cache[key]
            if block.get("blockId")==row["blockId"] and
               block.get("label")==row["text"] and
               block.get("pageNum")==row["page"]
        ]
        if len(source)!=1:
            raise RuntimeError(
                "Generated semantic query hit failed exact SourceBlock RDF readback"
            )
        rows.append({
            "facet":row["facet"],
            "kind":row.get("kind") or row["facet"],
            "label":row["text"],"page":page,
            "grade":int(row["grade"]),"volume":int(row["vol"]),
            "block":row["blockId"],"graph":graph,
            "ipa_ocr":row.get("ipa",""),
            "meaning_ocr":row.get("meaning",""),
            "provenance":"EXACT_SHA_SOURCEBLOCK_OCR_UNREVIEWED",
            "answer_key_verified":False,
        })
    lines = [
        f"Truy vấn được {len(found)} khối tri thức thuộc {', '.join(query_plan.query_families)} "
        f"trên kho RDF; hiển thị {len(rows)} khối ở phần {part}.",
    ]
    if fallback:
        lines.append(
            "Không có mục Test được xác nhận; kết quả là Review/Self-check, "
            "không phải đề kiểm tra chính thức."
        )
    for i,row in enumerate(rows, start+1):
        value=row["label"]
        if row["ipa_ocr"]:
            value+=f" | phiên âm OCR: {row['ipa_ocr']}"
        if row["meaning_ocr"]:
            value+=f" | nghĩa OCR: {row['meaning_ocr']}"
        lines.append(
            f"{i}. [{row['facet']}] Lớp {row['grade']}, tập {row['volume']}, "
            f"trang PDF {row['page']}: {value}\n"
            f"   Nguồn: {row['graph']} • block {row['block']}."
        )
    if len(found)>start+per_page:
        lines.append(f"Còn {len(found)-start-per_page} mục; hỏi phần {part+1} để xem tiếp.")
    lines.append(
        "Chỉ trích dữ liệu văn bản RDF/OCR đã lưu; chưa xác minh toàn bộ "
        "ảnh, âm thanh, đáp án hay sự tương đương về nghĩa giữa các từ."
    )
    if request.asks_for_answers or request.item_number is not None:
        lines.append(
            "Không thể xác nhận lời giải/câu số cụ thể khi chưa có liên kết "
            "giữa lựa chọn, đề và đáp án được thẩm định. "
            "Không tự điền đáp án hoặc suy ra số câu từ số trang."
        )
    if "grammar" in requested and "exercise" in requested:
        lines.append(
            "Cảnh báo: danh sách ngữ pháp và bài tập là hai nhóm chứng cứ "
            "được tra cứu song song; chưa có quan hệ RDF được kiểm duyệt "
            "chứng minh một bài tập luyện đúng điểm ngữ pháp nào."
        )
    return QAResult(
        question=question,intent=intent,entities=entities,planned=None,
        sparql_query=sparql,rows=rows,answer_text="\n".join(lines),error=None,
        raw_bindings=response.get("results",{}).get("bindings",[]),
        graphs=selected,context=service.context,
    )
