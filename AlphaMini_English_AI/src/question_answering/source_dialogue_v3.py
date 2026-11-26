"""Source-backed dialogue listing, including one conversation PER textbook grade.

A dialogue is not a random sentence or two unrelated OCR fragments.
Read-only RDF SourceBlocks with physical SHA graph, page and block IDs are
the sole evidence. Grade 1 has no dialogue-typed blocks in the current
corpus; never fabricate a conversation to make the requested quota.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import re
from typing import TYPE_CHECKING

from .entity_linker import EntityLinkingResult
from .intent_classifier import IntentDecision
from .service import QAResult, QAService

_SOURCE_GRAPH = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
_TURN = re.compile(
    r"^\s*(?:[1-9][0-9]?[.)]\s*)?"
    r"(?P<speaker>[A-D]|[A-Z][a-z]{1,18})\s*[:：]\s*"
    r"(?P<utterance>.+?)\s*$",
)
_PER_GRADE = re.compile(
    r"\b(?:mỗi|moi|từng|tung|each|every)\s+"
    r"(?:lớp|lop|khối|khoi|grades?|classes?)\b"
    r"|\bper\s+(?:grade|class)\b"
    r"|\bfor\s+each\s+(?:grade|class)\b", re.I,
)
_RANGE = re.compile(
    r"\b(?:lớp|lop|khối|khoi|grades?|classes?)\s+"
    r"(?:(?:from|từ|tu)\s+)?((?:1[0-2]|[1-9]))\s*(?:đến|tới|den|toi|to|through|[-–])\s*"
    r"(?:(?:lớp|lop|khối|khoi|grades?|classes?)\s*)?((?:1[0-2]|[1-9]))\b",
    re.I,
)
_N_GRADES = re.compile(
    r"\b((?:1[0-2]|[1-9]))\s+(?:lớp|lop|khối|khoi|grades?|classes?)\b", re.I,
)
_PER_GRADE_NUMBER = re.compile(
    r"\b(?:mỗi|moi|từng|tung|each|every)\s+"
    r"(?:lớp|lop|khối|khoi|grades?|classes?)\s+"
    r"(?:(?:có|lấy|cho|đưa|ra|give|show|take)\s+)?"
    r"([1-5]|một|mot|one|two|three|four|five)\b", re.I,
)
_COUNT_DIALOGUES = re.compile(
    r"\b([1-5])\s+(?:đoạn\s+|doan\s+)?"
    r"(?:hội\s*thoại|hoi\s*thoai|đối\s*thoại|doi\s*thoai|"
    r"conversations?|dialogues?)\b", re.I,
)
_POLAR = re.compile(
    r"^(?:am|is|are|do|does|did|can|could|will|would|was|were|"
    r"have|has|had|should|may)\b", re.I,
)
_MAX_SOURCE_ROWS = 6500
# Strong OCR-join evidence: numeric quantities joined to their unit and
# common pronoun+auxiliary fused tokens. Do NOT silently repair source text.
_OCR_JOINED_QUANTITY = re.compile(r"\b\d+(?:[a-zA-Z]{2,})\b")
_OCR_JOINED_AUXILIARY = re.compile(
    r"\b(?:I(?:can|will|have|am)|you(?:can|will|have|are)|"
    r"we(?:can|will|have|are)|he(?:can|will|has|is)|"
    r"she(?:can|will|has|is))\b", re.I,
)


def _has_suspect_ocr_spacing(text: str) -> bool:
    """Flag unverified fused words; do not invent corrected PDF text."""
    return bool(_OCR_JOINED_QUANTITY.search(text) or
                _OCR_JOINED_AUXILIARY.search(text))


def _dialogue_unit_page_ranges(service, selected: list[str], entities) -> list[tuple[str, int, int]]:
    """Resolve only Unit/Lesson boundaries verified by RDF, fail closed."""
    from .source_typed_listing_v3 import _source_ranges, _allowed_page_ranges
    scopes = _allowed_page_ranges(_source_ranges(service, selected), entities)
    return [(graph, start, stop) for graph, start, stop in scopes
            if graph in selected and 1 <= start < stop]


def _in_dialogue_page_scope(row: dict[str, str], spans: list[tuple[str, int, int]],
                            explicit_pages: list[int]) -> bool:
    try:
        page = int(row["pageNum"])
    except (KeyError, ValueError, TypeError):
        return False
    return (not explicit_pages or page in explicit_pages) and any(
        row.get("g") == graph and start <= page < end
        for graph, start, end in spans
    )


@dataclass(frozen=True)
class DialogueSelection:
    per_grade: bool
    grades: tuple[int, ...]
    per_grade_count: int


def _requested_grade_scope(
    question: str, entities: EntityLinkingResult, indexed_grades: set[int],
) -> DialogueSelection:
    per_grade = bool(_PER_GRADE.search(question))
    count = 1
    if per_grade:
        specific = _PER_GRADE_NUMBER.search(question)
        if specific:
            word = specific.group(1).casefold()
            count = {"một": 1, "mot": 1, "one": 1, "two": 2,
                     "three": 3, "four": 4, "five": 5}.get(word, None) or (
                         int(word) if word.isdigit() else 1
                     )
    else:
        specific = _COUNT_DIALOGUES.search(question)
        if specific:
            count = int(specific.group(1))

    # A range is an explicit grade constraint, unlike the number of
    # conversational turns or the "1" in "mỗi lớp 1 hội thoại".
    span = _RANGE.search(question)
    if span:
        lo, hi = int(span.group(1)), int(span.group(2))
        grades = tuple(range(lo, hi+1)) if lo <= hi else tuple(range(hi, lo+1))
    elif entities.grades:
        grades = tuple(sorted(set(entities.grades)))
    elif per_grade:
        mentioned = _N_GRADES.search(question)
        if mentioned:
            grades = tuple(range(1, int(mentioned.group(1))+1))
        else:
            grades = tuple(sorted(indexed_grades))
    else:
        grades = tuple(sorted(indexed_grades))
    return DialogueSelection(per_grade=per_grade, grades=grades,
                             per_grade_count=min(count, 5))


def _parse_turn(text: str) -> tuple[str, str] | None:
    match = _TURN.fullmatch(text.strip())
    if not match:
        return None
    speaker, sentence = match.group("speaker"), match.group("utterance").strip()
    if (not 2 <= len(sentence.split()) <= 35 or len(sentence) > 180
            or not sentence.endswith(("?", ".", "!"))
            or sentence.endswith(("...", "…"))
            or "/" in sentence or "_" in sentence
            or not re.search(r"[a-zA-Z]{2,}", sentence)):
        return None
    if _has_suspect_ocr_spacing(sentence):
        return None
    return speaker, sentence


def _is_question_and_response(question: str, response: str, distance: int) -> bool:
    """Reject a nearby but unrelated A/B pair without writing a dictionary."""
    if not question.endswith("?"):
        return False
    question = question.casefold().strip()
    response = response.casefold().strip()
    if re.match(r"^why\b", question):
        return bool(re.match(r"^because\b", response))
    if re.match(r"^what\b", question):
        if re.search(r"\bwant\b", question):
            return bool(re.search(r"\bwant\b", response))
        if re.search(r"\bsee\b", question):
            return bool(re.search(r"\bsee\b", response))
        if re.search(r"\bhobb(?:y|ies)\b", question):
            return bool(re.search(r"^(?:it'?s|i\s+like|my\s+hobby)\b", response))
        return not re.match(r"^(?:yes|no)\b", response) and distance <= 2
    if _POLAR.match(question):
        return bool(re.match(r"^(?:yes|no)\b", response))
    if re.match(r"^where\b", question):
        return bool(re.search(r"\b(?:in|at|from|to|on|there|here)\b", response))
    if re.match(r"^when\b", question):
        return bool(re.search(r"\b(?:on|in|at|yesterday|today|tomorrow|last|ago)\b",
                              response))
    return distance == 1 and not re.match(r"^(?:yes|no)\b", response)


def _block_number(block_id: str) -> int | None:
    match = re.search(r"-b(\d{4,6})$", block_id)
    return int(match.group(1)) if match else None


def _find_source_exchanges(
    candidates: list[dict[str, str]],
) -> list[tuple[int, dict[str, str], dict[str, str]]]:
    by_page: dict[tuple[str, int], list[dict[str, str]]] = defaultdict(list)
    for row in candidates:
        try:
            page = int(row["pageNum"])
        except (ValueError, KeyError):
            continue
        if (_SOURCE_GRAPH.fullmatch(row.get("g", "")) and
                _block_number(row.get("blockId", "")) is not None):
            by_page[(row["g"], page)].append(row)

    exchanges: list[tuple[int, dict[str, str], dict[str, str]]] = []
    for page_rows in by_page.values():
        page_rows.sort(key=lambda r: _block_number(r["blockId"]) or -1)
        speakers = [(item, _parse_turn(item.get("label", "")))
                    for item in page_rows]
        for i, (first, left) in enumerate(speakers):
            if left is None or not left[1].endswith("?") or left[0] == "B":
                continue
            for second, right in speakers[i+1:]:
                dist = (_block_number(second["blockId"]) or 0) - (
                    _block_number(first["blockId"]) or 0
                )
                if dist > 4:
                    break
                if right is None:
                    continue
                # A->B, or two different named speakers e.g. Teacher->Ben.
                if not (
                    (left[0] == "A" and right[0] == "B") or
                    (len(left[0]) > 1 and len(right[0]) > 1
                     and left[0] != right[0])
                ):
                    break
                if _is_question_and_response(left[1], right[1], dist):
                    exchanges.append((dist, first, second))
                break
    exchanges.sort(
        key=lambda item: (
            item[0], int(item[1]["pageNum"]),
            item[1]["g"], item[1]["blockId"],
        )
    )
    return exchanges


def _read_dialogue_blocks(service: QAService, graphs: list[str],
                          pages: list[int]) -> tuple[str, list[dict[str, str]]]:
    if not graphs or any(not _SOURCE_GRAPH.fullmatch(g) for g in graphs):
        raise ValueError("Unverified source graph")
    values = " ".join(f"<{g}>" for g in sorted(set(graphs)))
    page_filter = ""
    if pages:
        if any(not 1 <= p <= 9999 for p in pages):
            raise ValueError("Invalid source page constraint")
        values_pages = ", ".join(str(p) for p in sorted(set(pages)))
        page_filter = f"FILTER(?pageNum IN ({values_pages}))"
    query = f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?g ?pageNum ?blockId ?kind ?label ?pdf WHERE {{
  VALUES ?g {{ {values} }}
  GRAPH ?g {{
    ?block a ex:SourceBlock ;
           ex:sourceBlockId ?blockId ;
           ex:sourceContentType ?kind ;
           ex:labelEn ?label ;
           ex:partOfPage ?page .
    ?page ex:pageNumber ?pageNum .
    OPTIONAL {{ ?page ex:pdfFilename ?pdf }}
    FILTER(?kind = "dialogue")
  }}
  {page_filter}
}}
ORDER BY ?g ?pageNum ?blockId
LIMIT {_MAX_SOURCE_ROWS}"""
    data = service.fuseki.query(query)
    rows = service._bindings_to_rows(data.get("results", {}).get("bindings", []))
    return query, rows


def source_dialogue_listing(
    service: QAService,
    question: str,
    *,
    entities: EntityLinkingResult,
    intent: IntentDecision,
) -> QAResult:
    """List true two-turn source dialogues by grade without invented coverage."""
    index = service._graph_index()
    source_books = {
        graph: index.dataset_books[graph][0]
        for graph in index.dataset_graphs
        if _SOURCE_GRAPH.fullmatch(graph) and index.dataset_books.get(graph)
    }
    selection = _requested_grade_scope(
        question, entities, {b.grade for b in source_books.values()},
    )
    grades = selection.grades
    # In multi-grade queries prior conversation scope is never inherited.
    # The explicitly selected grades remain visible in QA response metadata.
    entities.grades = list(grades)
    if not selection.per_grade and not entities.grades:
        return QAResult(
            question=question, intent=intent, entities=entities, planned=None,
            sparql_query=None, rows=[], graphs=[],
            answer_text="Hãy chỉ rõ lớp cần lấy hội thoại.", error="grade_scope_missing",
            context=service.context,
        )
    selected = [
        g for g, book in source_books.items()
        if book.grade in grades and (
            not entities.volumes or book.volume in entities.volumes
        )
    ]
    if not selected:
        return QAResult(
            question=question, intent=intent, entities=entities, planned=None,
            sparql_query=None, rows=[], graphs=[],
            answer_text="Không có PDF nguồn phù hợp với các lớp/tập được hỏi.",
            error="source_scope_not_found", context=service.context,
        )

    # A grade-only match is NOT evidence that this dialogue belongs to the
    # requested Unit. Grade 8 Unit 7 begins on PDF p73, not p23.
    if entities.units or entities.lessons:
        spans = _dialogue_unit_page_ranges(service, selected, entities)
        if not spans:
            return QAResult(
                question=question, intent=intent, entities=entities, planned=None,
                sparql_query=None, rows=[], graphs=selected, context=service.context,
                answer_text="Chưa xác minh được phạm vi trang của Unit/Lesson đã yêu cầu trong RDF. Không trả hội thoại từ Unit khác.",
                error="dialogue_unit_scope_missing",
            )
    else:
        spans = []
    query, raw = _read_dialogue_blocks(service, selected, entities.pages)
    if entities.units or entities.lessons:
        raw = [row for row in raw if _in_dialogue_page_scope(row, spans, entities.pages)]
    by_grade: dict[int, list[tuple[int, dict, dict]]] = defaultdict(list)
    for distance, left, right in _find_source_exchanges(raw):
        book = source_books[left["g"]]
        by_grade[book.grade].append((distance, left, right))

    results: list[dict[str, str]] = []
    lines = ["Hội thoại từ sách Global Success (theo nguồn PDF):"]
    found = 0
    chosen_graphs: set[str] = set()
    for grade in grades:
        choices = by_grade.get(grade, [])
        selected_pairs: list[tuple[dict, dict]] = []
        seen_pages: set[tuple[str, str]] = set()
        for _, left, right in choices:
            identity = (left["g"],left["pageNum"])
            if identity in seen_pages:
                continue
            seen_pages.add(identity)
            selected_pairs.append((left,right))
            if len(selected_pairs) == selection.per_grade_count:
                break
        if not selected_pairs:
            if not any(source_books[g].grade == grade for g in selected):
                lines.append(f"- Lớp {grade}: chưa có PDF nguồn trong phạm vi hỏi.")
            else:
                unit_scope = (f" trong Unit {', '.join(map(str, entities.units))}"
                              if entities.units else "")
                lines.append(
                    f"Lớp {grade}{unit_scope}: chưa tìm được đoạn hội thoại hai lượt rõ ràng "
                    "và đủ bằng chứng nguồn; không tự tạo câu. Cần đối chiếu trang PDF hoặc kiểm tra lại OCR."
                )
            continue

        found += 1
        for left, right in selected_pairs:
            book = source_books[left["g"]]
            lines.append(
                f"Lớp {grade} · Tập {book.volume} · Trang PDF {left['pageNum']}"
            )
            for item in (left, right):
                turn = _parse_turn(item["label"])
                if turn:
                    lines.append(f"{turn[0]}: {turn[1]}")
                results.append({
                    "kind": "dialogue",
                    "label": item["label"],
                    "grade": str(grade),
                    "volume": str(book.volume),
                    "page": item["pageNum"],
                    "block": item["blockId"],
                    "graph": item["g"],
                    "pdf": item.get("pdf", ""),
                })
            chosen_graphs.add(left["g"])

    if not found:
        lines[0] = "Chưa có hội thoại phù hợp được xác minh."
    if len(grades) > 1:
        lines.insert(1, f"Tìm được hội thoại ở {found}/{len(grades)} lớp được yêu cầu.")
    if found:
        lines.append("Nội dung từ dữ liệu trích xuất; cần đối chiếu PDF nếu nghi lỗi OCR.")
    if len(raw) >= _MAX_SOURCE_ROWS:
        lines.append(
            "⚠ Truy vấn chạm giới hạn số SourceBlock; kết quả có thể chưa bao phủ "
            "mọi đoạn hội thoại trong kho."
        )
    return QAResult(
        question=question, intent=intent, entities=entities,
        planned=None, sparql_query=query, rows=results,
        answer_text="\n".join(lines),
        error=None if found else "dialogue_source_pairs_not_found",
        raw_bindings=[], graphs=sorted(chosen_graphs) or selected,
        context=service.context,
    )
