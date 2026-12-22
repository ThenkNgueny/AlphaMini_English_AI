"""Source-backed NER-scoped listings for vocabulary, grammar and sentence patterns.

The existing catalogue has no populated VocabularyItem list. This module
queries *real* SourceBlocks by typed OCR evidence from the fixed QA Dataset.
Every returned item retains a physical SourceBlock ID, page and source graph.
No generated vocabulary, grammar rules, Word Sense equivalence or guessed IPA.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import TYPE_CHECKING

from .entity_linker import EntityLinkingResult
from .intent_classifier import IntentDecision
from .service import QAResult, QAService

# Only source-PDF graphs that have been indexed and checked by the QA service.
_SOURCE_GRAPH_RE = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
_SINGLE_VOCAB = re.compile(r"[A-Za-z][A-Za-z'’ -]{0,49}\Z")
_TYPES = {
    "GET_VOCAB": ("vocabulary",),
    "GET_GRAMMAR": ("grammar", "sentence_pattern"),
    "GET_SENTENCE": ("sentence_pattern",),
}
_NAMES = {
    "GET_VOCAB": "từ vựng",
    "GET_GRAMMAR": "đoạn/câu được phân loại ngữ pháp (chưa xác minh là quy tắc)",
    "GET_SENTENCE": "mẫu câu",
}
_DEFAULT_COUNT = 5
_MAX_COUNT = 50
_MAX_ALL_SOURCE_ROWS = 4000
_GRAMMAR_INSTRUCTION = re.compile(
    r"^(?:look|listen|read|write|circle|match|tick|repeat|"
    r"complete|choose|fill|underline|point|draw|colour|color)\b",
    re.I,
)


def _grammar_complete_candidate(value: str) -> bool:
    """Conservative OCR evidence: a complete sentence, NOT a verified rule.

    Source taxonomies currently conflate isolated questions, examples,
    exercise prompts and unfinished OCR with grammar. Never accept the
    truncated fragments seen in classroom screenshots as grammar rules.
    """
    text = re.sub(r"^\s*(?:[0-9]{1,2}[.)]\s*)?(?:[A-D][:.]\s*)?",
                  "", value, flags=re.I).strip()
    if not 3 <= len(text.split()) <= 42 or len(text) > 175:
        return False
    if not re.search(r"[.!?][\"']?$", text):
        return False
    if text.endswith(("...", "…")) or "/" in text or "_" in text:
        return False
    if _GRAMMAR_INSTRUCTION.match(text):
        return False
    if re.search(r"\(\s*\d+\s*\)", text):
        return False
    return bool(re.search(r"[A-Za-z]{2,}",text))


def _display_source_sentence(value: str) -> str:
    return re.sub(
        r"^\s*(?:[0-9]{1,2}[.)]\s*)?(?:[A-D][:.]\s*)?",
        "", value, flags=re.I,
    ).strip()


def _sentence_complete_candidate(value: str) -> bool:
    """Only a complete printed utterance, not an OCR-cut sentence fragment."""
    text = _display_source_sentence(value)
    if not 2 <= len(text.split()) <= 45 or len(text) > 180:
        return False
    if not text[:1].isupper() or not re.search(r"[.!?][\"']?$", text):
        return False
    if text.endswith(("...", "…")) or re.search(r"[.!?]\d+$", text):
        return False
    # Task instructions are not sample utterances.
    if _GRAMMAR_INSTRUCTION.match(text):
        return False
    return bool(re.search(r"[A-Za-z]{2,}", text))


def _source_ranges(service: QAService, graphs: list[str]) -> dict[str, list[dict]]:
    """Read authentic Unit and Lesson start pages, never infer numbers from maps."""
    values = " ".join(f"<{graph}>" for graph in graphs)
    query = f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?g ?unitNum ?unitPage ?lessonNum ?lessonPage WHERE {{
  VALUES ?g {{ {values} }}
  GRAPH ?g {{
    ?u a ex:Unit ; ex:unitNumber ?unitNum ; ex:sourcePage ?up .
    ?up ex:pageNumber ?unitPage .
    OPTIONAL {{ ?u ex:unitContentStatus ?unitStatus . }}
    OPTIONAL {{
      ?u ex:unitTitleSourceBlock ?titleBlock .
      ?titleBlock ex:partOfPage ?verifiedStartPage .
    }}
    # Index-only Unit headings may appear before the physical chapter.
    # Old grade1-5 Units have no status and retain prior behavior.
    FILTER(!BOUND(?unitStatus) ||
      (?unitStatus = "VERIFIED_CHAPTER" && BOUND(?verifiedStartPage)
       && ?up = ?verifiedStartPage))
    OPTIONAL {{
      ?l a ex:Lesson ; ex:partOfUnit ?u ;
         ex:orderInUnit ?lessonNum ; ex:sourcePage ?lp .
      ?lp ex:pageNumber ?lessonPage .
    }}
  }}
}}
ORDER BY ?g ?unitPage ?lessonPage"""
    result = service.fuseki.query(query)
    units_by_graph: dict[str, dict[tuple[int, int], dict]] = defaultdict(dict)
    for item in service._bindings_to_rows(result.get("results", {}).get("bindings", [])):
        graph = item.get("g", "")
        if graph not in graphs:
            continue
        try:
            unit_number, page_num = int(item["unitNum"]), int(item["unitPage"])
        except (KeyError, ValueError):
            continue
        unit = units_by_graph[graph].setdefault(
            (unit_number, page_num),
            {"number": unit_number, "first": page_num, "lessons": {}},
        )
        if item.get("lessonNum") and item.get("lessonPage"):
            try:
                ordinal = int(item["lessonNum"])
                first = int(item["lessonPage"])
                unit["lessons"].setdefault(ordinal, set()).add(first)
            except ValueError:
                pass
    return {graph: sorted(units.values(), key=lambda x: x["first"])
            for graph, units in units_by_graph.items()}


def _allowed_page_ranges(
    by_graph: dict[str, list[dict]], entities: EntityLinkingResult,
) -> list[tuple[str, int, int]]:
    """Build bounded page spans from actual RDF Unit/Lesson sourcePage links."""
    bounds = []
    for graph, units in by_graph.items():
        if not units:
            continue
        starts = sorted({unit["first"] for unit in units})
        for unit in units:
            current = unit["first"]
            # No assumption about Unit length: stop before next known Unit.
            next_unit = next((p for p in starts if p > current), 100000)
            if entities.units and unit["number"] not in entities.units:
                continue
            if entities.lessons:
                if not entities.units:
                    # "Lesson 2" alone repeats across many Units; do not pretend
                    # we have resolved a unique Lesson reference.
                    continue
                for ordinal in entities.lessons:
                    lesson_starts = sorted(unit["lessons"].get(ordinal, set()))
                    if len(lesson_starts) != 1:
                        continue
                    start = lesson_starts[0]
                    others = [p for parts in unit["lessons"].values()
                              for p in parts if p > start]
                    stop = min([next_unit, *others])
                    if stop > start:
                        bounds.append((graph, start, stop))
            else:
                if next_unit > current:
                    bounds.append((graph, current, next_unit))
    if not entities.units and not entities.lessons:
        if entities.pages:
            # An explicit page may be Starter/Book Map; answer only that page,
            # and label its physical book instead of guessing its Unit.
            return [(graph, page, page + 1) for graph in by_graph
                    for page in entities.pages if page > 0]
        # No explicit Unit: include evidenced lesson pages from first Unit on.
        return [(graph, min(x["first"] for x in units), 100000)
                for graph, units in by_graph.items() if units]
    return bounds


def _typed_sparql(
    ranges: list[tuple[str, int, int]], kinds: tuple[str, ...], raw_limit: int,
) -> str:
    if not ranges:
        raise ValueError("No documented source page ranges")
    for graph, first, after in ranges:
        if not _SOURCE_GRAPH_RE.fullmatch(graph) or not 1 <= first < after <= 100000:
            raise ValueError("Untrusted QA source graph or page range")
    # Jena ARQ treats comparisons against variables from tuple VALUES as
    # unbound in this GRAPH pattern (the query returns 0 despite valid rows).
    # Bind only ?g with VALUES, then check literal RDF page numbers against
    # literal page-range constants. Guard graph URIs before interpolation.
    graph_values = " ".join(f"<{graph}>" for graph in sorted({x[0] for x in ranges}))
    restrictions = " ||\n    ".join(
        f"(?g = <{graph}> && ?pageNum >= {first} && ?pageNum < {after})"
        for graph, first, after in ranges
    )
    names = ", ".join(f'"{kind}"' for kind in kinds)
    return f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?g ?blockId ?kind ?label ?pageNum ?pdf WHERE {{
  VALUES ?g {{ {graph_values} }}
  GRAPH ?g {{
    ?block a ex:SourceBlock ;
           ex:sourceBlockId ?blockId ;
           ex:sourceContentType ?kind ;
           ex:labelEn ?label ;
           ex:partOfPage ?page .
    ?page ex:pageNumber ?pageNum .
    OPTIONAL {{ ?page ex:pdfFilename ?pdf }}
    FILTER(?kind IN ({names}))
  }}
  FILTER({restrictions})
}}
ORDER BY ?g ?pageNum ?blockId
LIMIT {raw_limit}"""



def _acceptable_label(text: str, intent_name: str) -> bool:
    text = text.strip()
    if not text or len(text) > 190:
        return False
    if intent_name == "GET_VOCAB":
        # A list request means *items*, not a single "ball, bike, book"
        # OCR cell and not a Book Map heading/column label.
        return (
            bool(_SINGLE_VOCAB.fullmatch(text))
            and not text.lower().startswith(("in the ", "book map", "unit ", "lesson "))
            and not (len(text) >= 4 and text.isupper())
            and len(text) >= 2
        )
    if intent_name == "GET_GRAMMAR":
        return _grammar_complete_candidate(text)
    if intent_name == "GET_SENTENCE":
        return _sentence_complete_candidate(text)
    return bool(text) and not re.fullmatch(
        r"(?:Unit|Lesson|Review)\s*\d+|(?:Grammar|Sentence|Pattern)\s*",
        text, re.IGNORECASE,
    )


def source_typed_listing(
    service: QAService,
    question: str,
    *,
    entities: EntityLinkingResult,
    intent: IntentDecision,
) -> QAResult:
    """Return real content with NER grade/volume/unit/lesson/count constraints."""
    if intent.intent not in _TYPES:
        raise ValueError("Not a supported source-backed list intent")
    # EntityLinker intentionally ignores out-of-vocabulary Unit ordinals.
    # Do NOT silently turn "Unit 99" into an all-book/all-Unit search.
    # The selected Unit number must be resolved before any fallback retrieval.
    named_unit = re.search(
        r"\b(?:unit|bài(?:\s+học)?)\s*(\d{1,3})\b",question,re.I,
    )
    if named_unit is not None and not entities.units:
        return QAResult(
            question=question,intent=intent,entities=entities,
            planned=None,sparql_query=None,rows=[],graphs=[],
            answer_text=(
                "Không xác minh được số Unit bạn yêu cầu trong danh mục "
                "sách đã nạp. Hãy kiểm tra lại số Unit và lớp/tập."
            ),
            error="unit_number_not_in_source_index",context=service.context,
        )
    explicit_grade = bool(entities.grades)
    explicit_volume = bool(entities.volumes)
    explicit_unit = bool(entities.units)
    explicit_page = bool(entities.pages)
    explicit_lesson = bool(entities.lessons)
    all_requested = entities.all_requested or entities.list_part > 1
    entities = service._apply_context(entities)
    # An explicit *grade-wide* request is NOT limited to the preceding
    # message's volume/Unit. Same for a newly named volume without Unit.
    # Without this guard, "all grammar grade 5" after a G5 V2 question
    # silently searches V2 only.
    if explicit_grade and not explicit_volume:
        entities.volumes = []
        if service.context:
            service.context.volume = None
    if (explicit_grade or explicit_volume or explicit_page) and not explicit_unit:
        entities.units = []
        if not explicit_lesson:
            entities.lessons = []
        if service.context:
            service.context.unit = None
            if not explicit_lesson:
                service.context.lesson = None
    if all_requested and not any((
        explicit_grade,explicit_volume,explicit_unit,explicit_lesson,entities.pages,
    )):
        entities.grades = []
        entities.volumes = []
        entities.units = []
        entities.lessons = []
    index = service._graph_index()
    selected = [
        graph for graph in index.dataset_graphs
        if _SOURCE_GRAPH_RE.fullmatch(graph)
        and index.dataset_books.get(graph)
        and (not entities.grades or index.dataset_books[graph][0].grade in entities.grades)
        and (not entities.volumes or index.dataset_books[graph][0].volume in entities.volumes)
    ]
    selected.sort(key=lambda graph: (
        index.dataset_books[graph][0].grade,
        index.dataset_books[graph][0].volume,
        graph,
    ))
    count = (entities.requested_count if entities.requested_count is not None
             else (_MAX_COUNT if all_requested else _DEFAULT_COUNT))
    if count > _MAX_COUNT:
        note = f"Bạn yêu cầu {count} mục; tối đa {_MAX_COUNT} mục cho mỗi lượt hỏi."
        return QAResult(question=question, intent=intent, entities=entities,
                        planned=None, sparql_query=None, rows=[], answer_text=note,
                        error="requested_count_exceeds_limit", context=service.context)
    if entities.lessons and not entities.units:
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=None, rows=[],
            answer_text="Hãy nêu Unit kèm Lesson để tránh nhầm Lesson giống số ở các Unit khác.",
            error="ambiguous_lesson_scope", context=service.context,
        )
    if not selected:
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=None, rows=[], graphs=[],
            answer_text="Không có sách đã nạp trong kho phù hợp lớp/tập được hỏi.",
            error="source_scope_not_found", context=service.context,
        )

    bounds = _allowed_page_ranges(_source_ranges(service, selected), entities)
    if entities.pages and (entities.units or entities.lessons):
        # A named PDF page must also be inside the RDF Unit/Lesson range.
        bounds = [(graph, page, page + 1)
                  for graph, start, end in bounds
                  for page in entities.pages if start <= page < end]
    if not bounds:
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=None, rows=[], graphs=selected,
            answer_text="Chưa có mốc Unit/Lesson từ RDF nguồn để xác định đúng phạm vi; không lấy nội dung từ Unit khác.",
            error="unit_source_bounds_not_found", context=service.context,
        )
    # Overfetch because source taxonomy may contain noisy fragments or repeats.
    # A server-side LIMIT prevents unbounded bulk reads.
    raw_cap = (_MAX_ALL_SOURCE_ROWS if all_requested else
               max(150, min(1200, count * 30)))
    query = _typed_sparql(bounds, _TYPES[intent.intent], raw_cap)
    data = service.fuseki.query(query)
    candidates = service._bindings_to_rows(data.get("results", {}).get("bindings", []))
    indexed = {graph: index.dataset_books[graph][0] for graph in selected}
    ordered: list[dict[str, str]] = []
    seen: set[str] = set()
    # Real headwords before topical multi-word OCR labels; real grammar
    # blocks before fallback sentence patterns. Always retain source text.
    def _priority(record: dict[str, str]) -> tuple:
        graph = record.get("g", "")
        book = indexed.get(graph)
        label = record.get("label", "").strip()
        kind = record.get("kind", "")
        return (
            (len(label.split()) != 1) if intent.intent == "GET_VOCAB" else
            (kind != "grammar") if intent.intent == "GET_GRAMMAR" else 0,
            (label[:1].isupper()) if intent.intent == "GET_VOCAB" else False,
            book.grade if book else 999, book.volume if book else 999,
            int(record.get("pageNum", "0")), record.get("blockId", ""),
        )

    candidates.sort(key=_priority)
    for record in candidates:
        graph = record.get("g", "")
        if graph not in indexed:
            continue
        label = record.get("label", "").strip()
        if not _acceptable_label(label, intent.intent):
            continue
        key = (_display_source_sentence(label).casefold()
               if intent.intent == "GET_GRAMMAR" else label.casefold())
        # List distinct source spellings, not repeated OCR occurrences.
        if key in seen:
            continue
        seen.add(key)
        book = indexed[graph]
        ordered.append({
            "kind": record.get("kind", ""),
            "label": label,  # exact RDF SourceBlock value
            "display_label": (_display_source_sentence(label)
                              if intent.intent == "GET_GRAMMAR" else
                              re.sub(r"^(?:[0-9]{1,2}[.)]|[a-d][.)])\s+(?=[A-Za-z])",
                                     "", label).strip()),
            "grade": str(book.grade),
            "volume": str(book.volume),
            "page": record.get("pageNum", ""),
            "block": record.get("blockId", ""),
            "graph": graph,
            "pdf": record.get("pdf", ""),
        })
        if not all_requested and len(ordered) == count:
            break
    # If the OCR taxonomy mislabeled an entire Unit's vocabulary/sentences
    # as "other", do NOT pretend the Unit teaches nothing. Use a second,
    # still source-pinned query and conservative *candidate* evidence.
    #
    # This is a generic scoped fallback, never a title/grade/word hardcode:
    #   - grammar: complete verbatim sentences, NOT verified grammar rules;
    #   - vocabulary: candidate words previously extracted from the actual
    #     source Unit profile, with a LIVE exact block/page/word cross-check.
    # No PDF, Dataset, graph or Gold review decision is changed.
    fallback_used = False
    if not ordered and len(entities.units) == 1 and not entities.lessons and not entities.pages \
            and intent.intent in ("GET_VOCAB", "GET_GRAMMAR"):
        from pathlib import Path
        import json
        from .unit_lexical_facets_v1 import unit_vocabulary_candidates
        fallback_query = _typed_sparql(bounds, ("other",), max(400, raw_cap))
        fallback_data = service.fuseki.query(fallback_query)
        fallback_rows = service._bindings_to_rows(
            fallback_data.get("results", {}).get("bindings", []))
        if intent.intent == "GET_VOCAB":
            # A cached derived Unit profile is NOT proof on its own. Every
            # displayed word must match the exact SourceBlock from this live
            # Fuseki query, within the same Unit page span.
            # A derived profile can contain stale block anchors after a
            # source-mapper rebuild. Match the word against a LIVE exact
            # SourceBlock lexical cell in the same Unit instead of trusting
            # the cached block_id. The live block is the only cited evidence.
            available: dict[tuple[str,str],list[dict]] = defaultdict(list)
            for r in fallback_rows:
                label = str(r.get("label") or "").strip()
                if len(label) >= 3 and _SINGLE_VOCAB.fullmatch(label):
                    available[(r.get("g"),label.casefold())].append(r)
            for graph in selected:
                book = indexed[graph]
                sha = graph.rsplit(":", 1)[-1]
                profile_path = (
                    Path(__file__).resolve().parents[2] / "data/working/unit_profiles_v1"
                    / sha / f"unit-{entities.units[0]:02d}.json"
                )
                if not profile_path.is_file():
                    continue
                try:
                    profile = json.loads(profile_path.read_text("utf8"))
                except (OSError, ValueError, TypeError):
                    continue
                if (profile.get("source_graph") != graph
                        or int(profile.get("grade", 0)) != book.grade
                        or int(profile.get("volume", 0)) != book.volume
                        or int(profile.get("unit", 0)) != entities.units[0]):
                    continue
                for term in unit_vocabulary_candidates(profile, maximum=_MAX_COUNT):
                    word = str(term.get("word") or "").strip()
                    source = term.get("source") or {}
                    if (not word or len(word) < 3
                            or not _SINGLE_VOCAB.fullmatch(word)
                            or not source.get("block")
                            or source.get("graph") != graph):
                        continue
                    matches = available.get((graph,word.casefold()),[])
                    if not matches:
                        continue
                    record = next(
                        (row for row in matches
                         if row["blockId"]==source["block"]
                         and str(row["pageNum"])==str(source.get("page"))),
                        matches[0],
                    )
                    label = str(record.get("label") or "")
                    if label.casefold()!=word.casefold():
                        continue
                    key = word.casefold()
                    if key in seen:
                        continue
                    seen.add(key)
                    ordered.append({
                        "kind":"source_word_candidate_unreviewed",
                        "label":label, "display_label":word,
                        "grade":str(book.grade),"volume":str(book.volume),
                        "page":str(record["pageNum"]),"block":str(record["blockId"]),
                        "graph":graph,"pdf":str(record.get("pdf") or ""),
                        "review_status":"source_word_in_unit_not_glossary_approved",
                    })
                    if len(ordered) >= count and not all_requested:
                        break
                if len(ordered) >= count and not all_requested:
                    break
        else:
            for record in fallback_rows:
                graph = record.get("g", "")
                label = str(record.get("label") or "").strip()
                if (graph not in indexed or not _grammar_complete_candidate(label)):
                    continue
                key = _display_source_sentence(label).casefold()
                if key in seen:
                    continue
                seen.add(key)
                book = indexed[graph]
                ordered.append({
                    "kind":"source_sentence_candidate_unreviewed",
                    "label":label,"display_label":_display_source_sentence(label),
                    "grade":str(book.grade),"volume":str(book.volume),
                    "page":str(record["pageNum"]),"block":str(record["blockId"]),
                    "graph":graph,"pdf":str(record.get("pdf") or ""),
                    "review_status":"source_sentence_not_grammar_rule_approved",
                })
                if len(ordered) >= count and not all_requested:
                    break
        if ordered:
            query = fallback_query
            data = fallback_data
            candidates = fallback_rows
            fallback_used = True
    source_label = _NAMES[intent.intent]
    total = len(ordered)
    part = entities.list_part if all_requested else 1
    if all_requested:
        # Interleave source books for meaningful coverage of both volumes
        # in part 1 without altering per-book page order or provenance.
        grouped: dict[tuple[str,str],list[dict[str,str]]] = defaultdict(list)
        for item in ordered:
            grouped[(item["grade"],item["volume"])].append(item)
        keys = sorted(grouped)
        pool: list[dict[str,str]] = []
        for i in range(max((len(grouped[k]) for k in keys),default=0)):
            for key in keys:
                if i < len(grouped[key]):
                    pool.append(grouped[key][i])
        start = (part-1)*count
        ordered = pool[start:start+count]
        ordered.sort(key=lambda r:(
            int(r["grade"]),int(r["volume"]),int(r["page"]),r["block"],
        ))
    if ordered:
        if all_requested:
            lines = [
                f"Các mục đã tìm trong SourceBlock: {total} {source_label} "
                f"(phần {part}, hiển thị {len(ordered)} mục; tối đa "
                f"{count} mục/phần)."
            ]
        else:
            lines = [f"{len(ordered)} {source_label} từ kho Global Success:"]
        for i, row in enumerate(ordered, 1):
            type_note = (
                " (câu trích nguyên văn từ SourceBlock; chưa xác minh là quy tắc)"
                if row["kind"]=="source_sentence_candidate_unreviewed" else
                " (mẫu câu được phân loại tự động)"
                if intent.intent == "GET_GRAMMAR" and row["kind"] == "sentence_pattern" else
                " (câu gắn nhãn grammar từ OCR)"
                if intent.intent == "GET_GRAMMAR" else ""
            )
            lines.append(
                f"{i + (part-1)*count}. {row['display_label']}{type_note} "
                f"— Lớp {row['grade']}, tập {row['volume']}, trang PDF {row['page']}."
            )
        if all_requested and part*count < total:
            lines.append(
                f"Còn {total-part*count} mục đã lọc. Hỏi tiếp: "
                f"\"Toàn bộ {source_label} lớp "
                f"{entities.grades[0] if len(entities.grades)==1 else '1 đến 5'} "
                f"phần {part+1}\" để xem phần tiếp theo."
            )
        elif not all_requested and len(ordered) < count:
            lines.append(
                f"Chỉ tìm được {len(ordered)}/{count} mục phù hợp phạm vi đã nạp, "
                "không bổ sung mục không có nguồn."
            )
        if all_requested and len(candidates) >= raw_cap:
            lines.append(
                "⚠ Truy vấn đã chạm giới hạn đọc dữ liệu nguồn: có thể còn "
                "nhiều SourceBlock khác chưa được liệt kê."
            )
        if fallback_used:
            lines.append(
                "⚠ Các mục này là ứng viên trích từ SourceBlock trong đúng Unit, "
                "chưa phải danh mục Wordlist hoặc quy tắc ngữ pháp đã duyệt. "
                "Dùng để đối chiếu, không tự suy diễn nghĩa hay IPA."
            )
        if intent.intent == "GET_GRAMMAR":
            lines.append(
                "⚠ Đây là các câu/mẫu câu được hệ thống phân loại từ OCR và "
                "lọc bỏ đoạn chưa hoàn chỉnh. Không đồng nghĩa toàn bộ quy tắc "
                "ngữ pháp trong sách đã được nhận dạng, chuẩn hóa hoặc duyệt Gold."
            )
        problem = None
    else:
        lines = [
            (f"Phần {part} vượt số mục đang có sau lọc SourceBlock "
             f"({total} mục)." if all_requested and total else
             f"Chưa tìm thấy {source_label} có SourceBlock và mốc Unit/Lesson "
             "hợp lệ trong phạm vi được hỏi.")
        ]
        problem = ("source_list_part_out_of_range" if all_requested and total
                   else "source_typed_items_not_found")
    return QAResult(
        question=question, intent=intent, entities=entities, planned=None,
        sparql_query=query, rows=ordered, answer_text="\n".join(lines),
        error=problem,
        raw_bindings=data.get("results", {}).get("bindings", []),
        graphs=sorted({r["graph"] for r in ordered}) or selected,
        context=service.context,
    )
