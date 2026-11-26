"""Read-only QA for the actual exercises, Review and assessment sections in PDFs.

All candidates come from the SAME primary source-backed lesson knowledge graph;
each hit must join its exact original SHA-addressed SourceBlock in the source
graph, with unchanged OCR, type, page, and PDF grade/volume.

A section title "Review" or "Self-check" is NOT a publisher-confirmed exam.
Text-only source evidence cannot solve listening/picture tasks, nor constitute
an official answer key. Adjacent OCR snippets are displayed as context and
never treated as verified task/option binding or Gold answers.
"""
from __future__ import annotations

import re
from collections import defaultdict

from .entity_linker import EntityLinkingResult
from .intent_classifier import IntentDecision
from .service import QAResult, QAService
from .source_exercise_v3 import _exercise_blocks_query, _SOURCE_TASK_PROMPT
from .source_typed_listing_v3 import (
    _SOURCE_GRAPH_RE, _source_ranges, _allowed_page_ranges,
)

GRAPH_URI = "urn:alphamini:kb-v3:lesson-source-knowledge"
REVIEW_TITLE = re.compile(
    r"^(?:review\s*\d{0,2}|self[- ]check|fun\s*time\s*\d{0,2}|"
    r"extension activities|revision)$", re.I,
)
_SECTION_NUMBER = re.compile(r"\b(?:review|ôn\s*tập|on\s*tap)\s*(\d{1,2})\b", re.I)
_DESIRED_ITEM = re.compile(
    r"\b(?:câu|cau|bài\s+tập|bai\s+tap|question|exercise)\s*(\d{1,2})\b", re.I,
)
_PICTURES_OR_AUDIO = re.compile(
    r"\b(?:listen|look|picture|draw|colour|color|tick|circle|match|"
    r"nghe|nhìn|nhin|tranh|hình|hinh|nối|noi)\b", re.I,
)
_ANSWER_REQUEST = re.compile(
    r"\b(?:giải|giai|đáp\s*án|dap\s*an|lời\s*giải|"
    r"answer\s*key|solve|solution|correct\s*answers?)\b", re.I,
)
_MAX_SEARCH_ROWS = 2500
_MAX_ITEMS = 8


def _read_query(ranges: list[tuple[str, int, int]]) -> str:
    if not ranges or len(ranges) > 180:
        raise ValueError("Missing or overly broad verified source bounds")
    for uri, start, end in ranges:
        if not _SOURCE_GRAPH_RE.fullmatch(uri) or not 1 <= start < end <= 100000:
            raise ValueError("Invalid textbook source graph or page range")
    srcs = sorted({uri for uri, _, _ in ranges})
    values = " ".join(f"<{uri}>" for uri in srcs)
    # The physical source PDF SHA must match the lexical/source Dataset node.
    clauses = " || ".join(
        f"(?src = <{src}> && ?book = "
        f"<https://alphamini.edu.vn/resource/GS-SOURCE-DATASET-{src.rsplit(':', 1)[-1]}> "
        f"&& ?page >= {start} && ?page < {end})"
        for src, start, end in sorted(set(ranges))
    )
    return f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT ?src ?blockId ?grade ?vol ?page ?kind ?text WHERE {{
  VALUES ?src {{ {values} }}
  GRAPH <{GRAPH_URI}> {{
    ?item ex:sourceActivityKind ?kind ;
          ex:sourceBlock ?block ;
          ex:inSourceDataset ?book ;
          ex:sourceExcerptText ?text ;
          ex:sourceBookGrade ?grade ;
          ex:sourceBookVolume ?vol ;
          ex:sourcePageNumber ?page ;
          ex:evidenceReviewLevel "SOURCE_OCR_UNREVIEWED" .
  }}
  GRAPH ?src {{
    ?block a ex:SourceBlock ;
           ex:sourceBlockId ?blockId ;
           ex:partOfPage ?sourcePage .
    ?sourcePage ex:pageNumber ?page .
  }}
  FILTER ({clauses})
}}
ORDER BY ?grade ?vol ?page ?blockId
LIMIT {_MAX_SEARCH_ROWS}"""


def _select(
    records: list[dict[str, str]], *, intent: str, question: str,
) -> tuple[list[dict[str, str]], str | None]:
    from .semantic_facets_v3 import interpret
    interpreted = interpret(question)
    section = _SECTION_NUMBER.search(question)
    desired = (interpreted.review_number if interpreted else None)
    if desired is None:
        desired = int(section.group(1)) if section else None
    review_subtype = interpreted.review_subtype if interpreted else None
    if intent in ("GET_REVIEW", "GET_TEST"):
        headings = [
            row for row in records
            if row["kind"] == ("test" if intent == "GET_TEST" else "review")
        ]
        if intent == "GET_REVIEW":
            if review_subtype == "self_check":
                headings = [row for row in headings if
                            re.fullmatch(r"self[- ]check", row["text"].strip(), re.I)]
            elif review_subtype == "fun_time":
                headings = [row for row in headings if
                            re.fullmatch(r"fun\s*time\s*\d{0,2}", row["text"].strip(), re.I)]
            elif review_subtype == "extension":
                headings = [row for row in headings if
                            re.fullmatch(r"extension activities", row["text"].strip(), re.I)]
            else:
                headings = [row for row in headings if
                            re.fullmatch(r"review\s*\d{0,2}", row["text"].strip(), re.I)]
            if desired is not None:
                prefix = "fun\\s*time" if review_subtype == "fun_time" else "review"
                headings = [row for row in headings if re.fullmatch(
                    rf"{prefix}\s*{desired}", row["text"].strip(), re.I
                )]
        elif desired is not None:
            headings = [row for row in headings if
                        re.search(rf"(?<!\d){desired}(?!\d)", row["text"])]
        # "test" is not the same as a "Review" section. Fallback is clearly
        # marked, and never counted as a publisher-provided formal exam.
        fallback = None
        if not headings and intent == "GET_TEST":
            headings = [
                row for row in records
                if row["kind"] == "review" and
                (desired is None or re.search(rf"(?<!\d){desired}(?!\d)", row["text"]))
            ]
            fallback = "No independently labelled Test section; showing published Review/Self-check activities."
        # Avoid generic "Fun time" when the user requests a numbered Review.
        return headings, fallback
    significant = [
        row for row in records
        if row["kind"] in ("instruction", "exercise") and
        (len(row["text"].strip()) >= 7 or row["kind"] == "exercise")
    ]
    return significant, None


def _same_review_in_next_page(title: str, blocks: list[dict]) -> bool:
    """Only join an adjacent page if its own source/footer repeats Review N."""
    match = re.fullmatch(r"review\s*(\d{1,2})", title.strip(), re.I)
    if not match:
        return False
    marker = re.compile(rf"\breview\s*{int(match.group(1))}\b", re.I)
    return any(
        len(str(b.get("label") or "")) < 55 and
        marker.search(str(b.get("label") or ""))
        for b in blocks
    )


def answer_source_coursework(
    service: QAService,
    question: str,
    *,
    entities: EntityLinkingResult,
    intent: IntentDecision,
) -> QAResult:
    """Return verifiable source-text exercises/reviews for grade, volume, page or Unit."""
    if intent.intent not in ("GET_EXERCISE", "GET_ACTIVITY", "GET_REVIEW", "GET_TEST"):
        raise ValueError("Not a textbook coursework QA intent")
    named_grade, named_vol, named_page = (
        bool(entities.grades), bool(entities.volumes), bool(entities.pages)
    )
    named_unit = bool(entities.units)
    named_lesson = bool(entities.lessons)
    entities = service._apply_context(entities)
    if named_grade and not named_vol:
        entities.volumes = []
        if service.context:
            service.context.volume = None
    if (named_grade or named_vol or named_page) and not named_unit:
        entities.units = []
        if not named_lesson:
            entities.lessons = []
        if service.context:
            service.context.unit = None
            if not named_lesson:
                service.context.lesson = None
    if entities.lessons and not entities.units:
        return QAResult(
            question=question, intent=intent, entities=entities, planned=None,
            sparql_query=None, rows=[], error="ambiguous_lesson_scope",
            answer_text="Cần cả Unit và Lesson để xác định đúng bài tập, vì Lesson 1/2/3 lặp lại.",
            context=service.context,
        )
    idx = service._graph_index()
    selected = sorted(
        g for g in idx.dataset_graphs
        if _SOURCE_GRAPH_RE.fullmatch(g) and idx.dataset_books.get(g)
        and (not entities.grades or idx.dataset_books[g][0].grade in entities.grades)
        and (not entities.volumes or idx.dataset_books[g][0].volume in entities.volumes)
    )
    if not selected:
        return QAResult(
            question=question, intent=intent, entities=entities, planned=None,
            sparql_query=None, rows=[], graphs=[], error="source_scope_not_found",
            answer_text="Chưa có PDF đã đồng bộ phù hợp lớp/tập được yêu cầu.",
            context=service.context,
        )
    if entities.pages and not entities.units:
        bounds = [(g, p, p+1) for g in selected for p in entities.pages]
    elif entities.units or entities.lessons:
        bounds = _allowed_page_ranges(_source_ranges(service, selected), entities)
        if entities.pages:
            bounds = [(g, p, p+1) for g, start, end in bounds
                      for p in entities.pages if start <= p < end]
    else:
        # Ignore front matter headings used as Book Map previews, not lessons.
        bounds = [(g, 7, 100000) for g in selected]
    if not bounds:
        return QAResult(
            question=question,intent=intent,entities=entities,planned=None,
            sparql_query=None,rows=[],graphs=selected,error="source_unit_range_missing",
            answer_text="Chưa xác định được ranh giới Unit/Lesson từ RDF nguồn; không gán bài tập sang Unit khác.",
            context=service.context,
        )
    # Compile from the requested RDF concepts and evidenced source bounds;
    # do not tie the query to a fixed wording or a book-specific test case.
    from .semantic_facets_v3 import SemanticRequest
    from .semantic_query_planner_v3 import compile_query
    concepts = {
        "GET_EXERCISE": ("exercise",),
        "GET_ACTIVITY": ("activity",),
        "GET_REVIEW": ("review",),
        "GET_TEST": ("test",),
    }[intent.intent]
    from .semantic_facets_v3 import interpret
    semantic = interpret(question)
    understood = SemanticRequest(
        facets=concepts, operation="list",
        skills=(semantic.skills if semantic else ()),
        review_number=(semantic.review_number if semantic else None),
        review_subtype=(semantic.review_subtype if semantic else None),
    )
    query_plan = compile_query(understood, bounds)
    sparql = query_plan.sparql
    payload = service.fuseki.query(sparql)
    readback = service._bindings_to_rows(
        payload.get("results", {}).get("bindings", []))
    if intent.intent == "GET_TEST" and not readback:
        # No Test heading proved by RDF: the only safe alternative is a
        # clearly labelled Review, never an invented exam.
        query_plan = compile_query(
            SemanticRequest(facets=("review",), operation="list"), bounds,
        )
        sparql = query_plan.sparql
        payload = service.fuseki.query(sparql)
        readback = service._bindings_to_rows(
            payload.get("results", {}).get("bindings", []))
    candidates = [
        row for row in readback
        if row.get("src") in selected
        and row.get("kind") in ("instruction", "exercise", "review", "test")
    ]
    chosen, fallback = _select(candidates, intent=intent.intent, question=question)
    # Numbered review headings are shown once per source page/book; don't
    # accidentally duplicate front-matter and recurring footer labels.
    unique = {(x["src"], x["page"], x["blockId"]): x for x in chosen}
    chosen = list(unique.values())
    chosen.sort(key=lambda row: (int(row["grade"]), int(row["vol"]),
                                 int(row["page"]), row["blockId"]))
    part = max(1, entities.list_part)
    page_size = min(_MAX_ITEMS, max(1, entities.requested_count or _MAX_ITEMS))
    first, last = (part-1)*page_size, part*page_size
    limited = chosen[first:last]
    out = []
    page_cache = {}
    note = []
    for row in limited:
        src, page = row["src"], int(row["page"])
        key = (src, page)
        if key not in page_cache:
            full = service.fuseki.query(_exercise_blocks_query(page, [src]))
            page_cache[key] = service._bindings_to_rows(
                full.get("results", {}).get("bindings", []))
        blocks = sorted(page_cache[key], key=lambda r: r.get("blockId", ""))
        exact = [
            (i, block) for i, block in enumerate(blocks)
            if block.get("blockId") == row["blockId"]
            and block.get("label") == row["text"]
        ]
        if len(exact) != 1:
            raise ValueError("Coursework evidence failed source page exact readback")
        pos = exact[0][0]
        context = []
        # Nearby text is useful for Read and match/Tick/Complete activities;
        # do not assert it constitutes the complete task or correct answers.
        for block in blocks[pos + 1:pos + (12 if row["kind"]=="review" else 6)]:
            content = (block.get("label") or "").strip()
            if content and content != row["text"]:
                context.append({
                    "text": content,
                    "block": block.get("blockId"),
                    "sourceContentType": block.get("sourceKind"),
                })
            if len(context) >= (9 if row["kind"]=="review" else 4):
                break
        related_activities = []
        if row["kind"] == "review":
            section_pages = [(page, blocks)]
            following = (src, page + 1)
            if following not in page_cache:
                next_result = service.fuseki.query(
                    _exercise_blocks_query(page + 1, [src]))
                page_cache[following] = service._bindings_to_rows(
                    next_result.get("results", {}).get("bindings", []))
            subsequent = sorted(page_cache[following],
                                key=lambda b: b.get("blockId", ""))
            if _same_review_in_next_page(row["text"], subsequent):
                section_pages.append((page + 1, subsequent))
            for section_page, entries in section_pages:
                for entry in entries:
                    label = str(entry.get("label") or "").strip()
                    typ = str(entry.get("sourceKind") or "")
                    if (len(label) >= 6 and len(label) <= 160 and
                        (typ == "instruction" or
                         typ in ("heading", "other") and
                         _SOURCE_TASK_PROMPT.match(label))):
                        related_activities.append({
                            "page": section_page, "block": entry.get("blockId"),
                            "text": label,
                        })
                    if len(related_activities) >= 8:
                        break
                if len(related_activities) >= 8:
                    break
        out.append({
            "related_activities": related_activities,
            "grade": int(row["grade"]), "volume": int(row["vol"]),
            "page": page, "block": row["blockId"], "graph": src,
            "label": row["text"], "kind": row["kind"],
            "context": context, "source": "EXACT_SOURCEBLOCK_OCR",
            "answer_key_verified": False,
        })
    if not chosen:
        label = "bài ôn tập / kiểm tra" if intent.intent in ("GET_REVIEW","GET_TEST") else "bài tập"
        answer = (
            f"Không tìm thấy chứng cứ phân loại {label} trong phạm vi sách được chọn. "
            "Điều này không chứng minh sách không có phần đó: OCR hoặc mapping "
            "có thể chưa nhận diện được tiêu đề và nội dung hình."
        )
        err = "coursework_source_mapping_gap"
    else:
        lines = [
            f"Tìm thấy {len(chosen)} mục {('ôn tập/đánh giá' if intent.intent in ('GET_REVIEW','GET_TEST') else 'bài tập/hoạt động')} "
            f"có chứng cứ nguồn; hiển thị {len(out)} mục ở phần {part}.",
        ]
        if fallback:
            lines.append(
                "Không có tiêu đề Test/bài kiểm tra riêng được xác nhận trong phạm vi này; "
                "đây là các mục Review/Self-check/Fun time của sách, không phải đề thi chính thức."
            )
        for index, row in enumerate(out, first+1):
            lines.append(
                f"{index}. Lớp {row['grade']}, tập {row['volume']}, "
                f"trang PDF {row['page']} — {row['label']}"
            )
            for activity in row.get("related_activities", []):
                lines.append(
                    f"   Hoạt động ôn tập, trang PDF {activity['page']}: "
                    f"{activity['text']} (block {activity['block']})."
                )
            for excerpt in row["context"][:3 if row["kind"] == "review" else 4]:
                lines.append(f"   Văn bản gần đó: {excerpt['text']}")
            lines.append(
                f"   Nguồn: {row['graph']}, block {row['block']}."
            )
        if len(chosen) > last:
            lines.append(
                f"Còn {len(chosen)-last} mục. Hỏi 'phần {part+1}' để lấy tiếp."
            )
        lines.append(
            "Lưu ý: đây là đề bài và văn bản OCR trong sách, KHÔNG phải đáp án. "
            "Các đoạn nằm gần nhau trên trang chưa chắc thuộc cùng một câu. "
            "Bài nghe, hình ảnh, nối hoặc tích chọn có thể thiếu dữ liệu; "
            "không tự tạo lời giải hoặc đáp án từ hình/âm thanh chưa trích xuất."
        )
        if _ANSWER_REQUEST.search(question):
            lines.append(
                "Chưa có answer key/đáp án được đối chiếu nguồn cho các mục này; "
                "không thể khẳng định đáp án chỉ từ phần văn bản tìm được."
            )
        answer = "\n".join(lines)
        err = None
    return QAResult(
        question=question, intent=intent, entities=entities, planned=None,
        sparql_query=sparql, rows=out, answer_text=answer, error=err,
        raw_bindings=payload.get("results", {}).get("bindings", []),
        graphs=selected, context=service.context,
    )
