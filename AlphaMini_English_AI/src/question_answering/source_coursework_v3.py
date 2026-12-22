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
    from .coursework_answer_v1 import answer_indexed
    return answer_indexed(service, question, entities, intent, selected)
