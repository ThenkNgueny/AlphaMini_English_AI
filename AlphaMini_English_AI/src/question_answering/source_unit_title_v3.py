"""Explain a textbook Unit from its VERIFIED name/number and source lesson content.

Title resolution is against ALL Unit headings in the actual Fuseki source
graphs. No fixed titles, numbers, grades, topics, or model-authored SPARQL.
A title-only short follow-up ("My pets?") works; homonymous Unit titles
require grade/volume rather than guessing. Retrieved examples and activities
are verbatim PDF SourceBlocks.
"""
from __future__ import annotations

from dataclasses import dataclass
from bisect import bisect_right
import os
import re
import unicodedata

from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from .service import QAResult
from .source_typed_listing_v3 import _source_ranges
from .source_unit_keyword_v3 import _SOURCE, _BLOCK, _unit_sections
from .source_sentence_fallback_v3 import verified_sentence_spans

_NUMBERED_UNIT = re.compile(r"\b(?:unit|bài\s+học|bài)\s*(\d{1,6})\b", re.I)
_DESCRIBE = re.compile(
    r"(?:dạy[ ]+(?:về[ ]+)?(?:cái[ ]+)?gì|"
    r"dạy[ ]+về|nói[ ]+(?:về[ ]+)?(?:cái[ ]+)?gì|"
    r"học[ ]+(?:về[ ]+)?(?:những[ ]+)?gì|"
    r"học[ ]+(?:những[ ]+)?(?:kiến[ ]+thức|nội[ ]+dung)[ ]+(?:gì|nào)|"
    r"nội[ ]+dung[ ]+chính|trọng[ ]+tâm[ ]+(?:unit|bài)|"
    r"chủ[ ]+đề|nội[ ]+dung|giải[ ]+thích|tóm[ ]+tắt|"
    r"day[ ]+ve|noi[ ]+ve|hoc[ ]+(?:gi|nhung[ ]+gi)|"
    r"what.+about|what.+teach|what.+learn|"
    r"tell[ ]+me[ ]+about|explain|describe|"
    r"cái[ ]+gì|cai[ ]+gi)",
    re.I,
)
_GRADE_MENTION = re.compile(r"\b(?:lớp|lop|grade|class)\b", re.I)
_ALL_GRADES = re.compile(r"(?:tất\s+cả\s+các\s+lớp|mọi\s+lớp|"
                         r"all\s+grades|all\s+classes|các\s+lớp)", re.I)
_NOISY_ACTIVITY = re.compile(
    r"^(?:look,?\s+listen|listen\s+and|look,?\s+complete|"
    r"read\s+and|let['’]?s\s+(?:sing|chant|play)|track\b)",
    re.I,
)
_PHRASE_WORD = re.compile(r"[a-z]+(?:['’][a-z]+)?", re.I)
_EXAMPLES = re.compile(r"[A-Za-z]")


def _fold(text: str) -> str:
    # Vietnamese U+0111 does not decompose under NFKD; preserve its d sound.
    value = unicodedata.normalize("NFKD", str(text).casefold().replace("đ", "d"))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return " ".join(_PHRASE_WORD.findall(value.replace("’", "'")))


def _numbered_title_tail(question: str) -> tuple[str, bool] | None:
    """Extract a possible printed name supplied after Unit N, not a guess."""
    match = _NUMBERED_UNIT.search(question)
    if match is None:
        return None
    tail = question[match.end():].lstrip()
    # If grade/volume sits between number and name, verify BOTH constraints.
    # Example: Unit 1 của sách lớp 5 – All about me!
    tail = re.sub(
        r"^(?:(?:của|trong)\s+)?(?:(?:sách|sgk)\s+)?"
        r"(?:lớp|khối|grade|class)\s*\d{1,2}"
        r"(?:\s*[,;]?\s*(?:tập|quyển|volume|vol)\s*[12])?\s*",
        "", tail, flags=re.I,
    )
    explicit_separator = bool(re.match(r"^[-–—:：]", tail))
    tail = re.sub(r'^(?:[-–—:：]\s*|["“”‘’]\s*)+', "", tail)
    tail = re.sub(r"^(?:có\s+tên|tên\s+là|tên|named|called)\s+", "", tail, flags=re.I)
    return _fold(tail), explicit_separator


def _numbered_title_matches_tail(folded_tail: str, source_title: str) -> bool:
    """Require a COMPLETE verified heading at the start of the Unit N suffix."""
    title = _fold(source_title)
    if not title or not folded_tail:
        return False
    if folded_tail == title or folded_tail.startswith(title + " "):
        return True
    # OCR can join a printed multiword heading such as MYNEWSCHOOL.
    if " " not in title and len(title) >= 9:
        words = folded_tail.split()
        return any("".join(words[:n]) == title
                   for n in range(2, min(len(words), 6) + 1))
    return False


@dataclass(frozen=True)
class UnitTitleRequest:
    """Validated task hypothesis; titles and numeric Unit IDs are resolved in KB."""
    unit_number: int | None
    topic_question: bool


def is_numbered_unit_overview(question: str) -> bool:
    """Shared semantic gate, no enumerated question templates or book IDs."""
    from .intent_classifier import classify_intent
    from .source_sentence_batch_v3 import parse_sentence_request
    from .lexical_intent_v3 import parse_lexical_question
    entities = link_entities(question)
    # Retain out-of-range numeric identifiers to refuse rather than guess.
    number = _NUMBERED_UNIT.search(question)
    if number is None and not entities.units:
        return False
    if entities.pages or entities.lessons or len(entities.units)>1:
        return False
    if parse_sentence_request(question,None) is not None:
        return False
    if parse_lexical_question(question) is not None:
        return False
    # Prevent multi-Unit comparison and unsupported facets from being
    # silently reduced to a single Unit overview.
    if re.search(r"\b(?:so sánh|so sanh|compare|between|giữa|giua)\b|\b(?:all|each)\s+(?:units?|grades?|classes?)\b|\b(?:tất cả|tat ca|mỗi)\s+(?:các\s+)?(?:unit|lớp|lop)\b", question,re.I):
        return False
    return classify_intent(question).intent in ("GET_UNIT_INFO","GET_TOPIC")


def explicit_unit_scope_errors(question: str) -> list[str]:
    """Check explicit invalid identifiers BEFORE filtered entity extraction."""
    folded = unicodedata.normalize("NFKD",question.casefold().replace("đ","d"))
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    errors=[]
    for label, pattern, maximum in (
        ("lớp",r"\b(?:lop|khoi|grade|class|global\s+success|tieng\s+anh)\s*(\d+)\b",12),
        ("tập",r"\b(?:tap|quyen|volume|vol\.?)\s*(\d+)\b",2),
        ("Unit",r"\bunit\s*(\d+)\b",30),
    ):
        if any(not 1<=int(n)<=maximum for n in re.findall(pattern,folded)):
            errors.append(label)
    return errors


def parse_unit_title_request(question: str) -> UnitTitleRequest | None:
    """Narrow candidate gate. Actual title matching is entirely data-driven."""
    text = " ".join((question or "").split()).strip()
    if not 2 <= len(text) <= 450:
        return None
    number = _NUMBERED_UNIT.search(text)
    from .source_named_unit_study_v1 import _named_title
    # Natural Vietnamese teaching questions may include a misspelt
    # interrogative; matching the English Unit heading remains source-only.
    is_topic = bool(_DESCRIBE.search(text) or _named_title(text) is not None)
    if number:
        # Use the shared semantic gate even for "what ... about" requests:
        # vocabulary, page, count and grammar questions retain their routes.
        if is_numbered_unit_overview(text):
            return UnitTitleRequest(int(number.group(1)), True)
        return None
    entities = link_entities(text)
    if len(entities.units)==1 and is_numbered_unit_overview(text):
        return UnitTitleRequest(entities.units[0], True)
    if is_topic:
        return UnitTitleRequest(None, True)
    # A short bare heading can be a user follow-up after a catalogue listing.
    # Restrict to English multiword titles; single-word 'Hello?' is ambiguous.
    normalized = _fold(text.strip(" \"'“”!?.,"))
    if (2 <= len(normalized.split()) <= 7
            and re.fullmatch(r"[A-Za-z][A-Za-z'’ -]{2,110}\s*[?!]?", text)):
        return UnitTitleRequest(None, False)
    return None


def _error_result(service, question, entities, answer, error, matches=None):
    return QAResult(
        question=question,
        intent=IntentDecision("GET_UNIT_INFO", 0.95, "unit_title_source"),
        entities=entities, planned=None, sparql_query=None,
        rows=matches or [], graphs=[],
        answer_text=answer, error=error, context=service.context,
    )


def answer_unit_by_title(service, question: str, request: UnitTitleRequest):
    entities = link_entities(question)
    invalid = explicit_unit_scope_errors(question)
    if invalid:
        return _error_result(service,question,entities,
            "Phạm vi không hợp lệ: " + ", ".join(invalid) + ". Hãy kiểm tra số lớp/tập/Unit.",
            "invalid_unit_scope")
    grade_label_without_number = bool(
        _GRADE_MENTION.search(question) and not entities.grades
        and not _ALL_GRADES.search(question)
    )
    # An explicitly named Unit can inherit a verified book context.
    if (request.unit_number is not None and not grade_label_without_number
            and not entities.grades and service.context is not None
            and isinstance(service.context.grade, int)):
        entities.grades = [service.context.grade]
        if not entities.volumes and isinstance(service.context.volume, int):
            entities.volumes = [service.context.volume]
    if len(entities.grades) > 1 or len(entities.volumes) > 1:
        return _error_result(
            service, question, entities,
            "Vui lòng nêu một lớp và một tập cho Unit cần tra.",
            "ambiguous_unit_scope",
        )

    index = service._graph_index()
    all_books = {
        graph: index.dataset_books[graph][0]
        for graph in index.dataset_graphs
        if _SOURCE.fullmatch(graph) and index.dataset_books.get(graph)
        and (not entities.grades or index.dataset_books[graph][0].grade in entities.grades)
        and (not entities.volumes or index.dataset_books[graph][0].volume in entities.volumes)
    }
    if not all_books:
        return _error_result(
            service, question, entities,
            "Không tìm thấy sách Global Success đúng lớp/tập được yêu cầu.",
            "source_scope_not_found",
        )

    ranges = _source_ranges(service, sorted(all_books))
    sections = _unit_sections(service, sorted(all_books), ranges)
    # A full exact title gets higher priority than partially overlapping titles.
    # Each match is source-verifiable: Unit opener and title from SourceBlock.
    candidates = []
    input_folded = " " + _fold(question) + " "
    for graph, unit_map in sections.items():
        if graph not in all_books:
            continue
        book = all_books[graph]
        for idx, (start, kind, number, title) in enumerate(unit_map["sections"]):
            if kind != "unit":
                continue
            if request.unit_number is not None:
                if request.unit_number != number:
                    continue
            elif title:
                needle = " " + _fold(title) + " "
                if needle not in input_folded:
                    continue
            else:
                continue
            if request.unit_number is None and not request.topic_question:
                # "My pets?" as bare title; single-word titles like "Hello"
                # need explicit intent to distinguish from everyday chat.
                if len(_fold(title).split()) < 2:
                    continue
            stop = (
                unit_map["sections"][idx+1][0]
                if idx+1 < len(unit_map["sections"]) else 99999
            )
            if stop <= start:
                continue
            candidates.append(dict(
                graph=graph, grade=book.grade, volume=book.volume,
                number=number, title=title or "", first=start, stop=stop,
                header_block=unit_map.get("heading_blocks", {}).get(number, ""),
            ))

    if not candidates:
        return _error_result(
            service, question, entities,
            "Không tìm thấy tên Unit hoặc số Unit này trong sách có nguồn "
            "đã xác minh. Hãy nêu thêm tên bài hoặc lớp/tập.",
            "unit_title_not_found",
        )
    # A user's explicit name is an additional constraint, not a decoration.
    # Previously numeric Unit queries ignored the title entirely and exposed
    # every grade's Unit N as a candidate even when the source name was exact.
    numbered_title_verified = False
    if request.unit_number is not None:
        numbered_tail = _numbered_title_tail(question)
        if numbered_tail is not None:
            tail, has_separator = numbered_tail
            exact = [row for row in candidates
                     if _numbered_title_matches_tail(tail, row["title"])]
            numbered_title_verified = bool(exact)
            if exact:
                candidates = exact
            elif (has_separator and tail and
                  not re.match(r"^(?:day|hoc|noi dung|what|which|how|tom tat|giai thich|bai|chu de|muc tieu|tu vung|ngu phap|mau cau|phat am|bai tap|topic|vocabulary|grammar|pronunciation|objectives|full|all|overview|content)\b", tail)):
                return _error_result(
                    service, question, entities,
                    "Số Unit và tên bài bạn nêu không khớp với tiêu đề "
                    "đã xác minh từ PDF trong phạm vi sách này. "
                    "Hãy kiểm tra lại tên bài hoặc số Unit.",
                    "unit_number_title_mismatch",
                )
    # "Unit 3 – Music lớp dạy gì?" contains a dangling "lớp" but a
    # complete named Unit. Resolve the grade ONLY when the immutable
    # registered book catalogue yields one exact title+Unit match.
    # "Unit 3 lớp học gì?" remains missing_grade and never guesses.
    if grade_label_without_number and not numbered_title_verified:
        return _error_result(
            service, question, entities,
            "Bạn đã nhắc đến lớp nhưng chưa nhập số lớp, và chưa cung cấp "
            "tên Unit đủ để xác định duy nhất lớp. Hãy ghi rõ lớp 1 đến 12.",
            "missing_grade",
        )
    candidates.sort(key=lambda row: (
        row["grade"], row["volume"], row["number"],
    ))
    if len(candidates) != 1:
        choices = [
            f"- **Unit {c['number']} – {c['title'] or '(chưa rõ tên)'}**: "
            f"lớp {c['grade']}, tập {c['volume']}, trang PDF {c['first']}."
            for c in candidates[:25]
        ]
        return _error_result(
            service, question, entities,
            "Tên/số Unit này xuất hiện ở nhiều sách. "
            "Bạn muốn hỏi Unit nào?\n" + "\n".join(choices),
            "ambiguous_unit_title",
        )

    chosen = candidates[0]
    graph = chosen["graph"]  # allowlisted source graph
    lower = chosen["first"]
    upper = min(chosen["stop"], lower+15)
    query = f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT ?pageNum ?blockId ?kind ?label WHERE {{
 GRAPH <{graph}> {{
  ?b a ex:SourceBlock ;
     ex:sourceBlockId ?blockId ;
     ex:partOfPage ?p ;
     ex:sourceContentType ?kind ;
     ex:labelEn ?label .
  ?p ex:pageNumber ?pageNum .
  FILTER(?pageNum >= {lower} && ?pageNum < {upper})
 }}
}}
ORDER BY ?pageNum ?blockId
LIMIT 1800"""
    raw = service._bindings_to_rows(
        service.fuseki.query(query).get("results", {}).get("bindings", []))
    if len(raw) == 1800:
        return _error_result(
            service, question, entities,
            "Dữ liệu Unit vượt giới hạn trích xuất an toàn; chưa thể "
            "đưa ra nội dung đầy đủ.", "unit_content_truncated",
        )

    all_rows = []
    for block in raw:
        bid = str(block.get("blockId", ""))
        kind = str(block.get("kind", ""))
        label = str(block.get("label", "")).strip()
        try:
            page = int(block.get("pageNum", ""))
        except (ValueError, TypeError):
            continue
        if (not _BLOCK.fullmatch(bid) or not lower <= page < upper
                or not label or len(label) > 800):
            continue
        all_rows.append(dict(
            graph=graph, block=bid, grade=str(chosen["grade"]),
            volume=str(chosen["volume"]), unit_number=str(chosen["number"]),
            unit_title=chosen["title"], page=str(page),
            kind=kind, label=label, source_type="verified_source_block",
        ))

    if not all_rows:
        return _error_result(
            service, question, entities,
            "Xác minh được tiêu đề Unit nhưng không có nội dung SourceBlock "
            "trong khoảng trang bài học.", "unit_blocks_not_found",
        )

    # Unit Understanding Engine v1: analyze the FULL, validated Unit section,
    # not just 4 handpicked examples. Each inferred learning goal contains its
    # exact SourceBlock evidence; no source graph, RDF or PDF is modified.
    from .unit_understanding_v1 import (
        build_unit_profile, persist_unit_profile, render_unit_profile_compact,
    )
    try:
        profile = build_unit_profile(chosen, all_rows)
    except ValueError as exc:
        return _error_result(
            service, question, entities,
            "Không thể xây dựng hồ sơ Unit từ các trích đoạn đã xác minh.",
            "unit_profile_source_invalid",
        )
    # Semantic main context with deterministic evidence-only fallback.
    # A local Qwen3 suggestion may cite only verified examples and known
    # communication functions; it cannot invent PDF quotes or SPARQL.
    from .unit_semantic_context_v2 import enrich_main_context
    semantic_requested = (
        getattr(service, "analysis_mode", "kb_only") in
        ("hybrid_auto", "qwen_always", "qwen_test", "qwen_enabled")
        and os.getenv("ALPHAMINI_UNIT_CONTEXT_QWEN", "1").lower() not in
        ("0", "false", "no", "off")
    )
    profile = enrich_main_context(profile, use_model=semantic_requested)
    # A topic question needs a concise explanation, not an entire Wordlist.
    # The optional synopsis is rechecked against live Fuseki SourceBlock rows.
    # Detailed vocabulary/IPA/grammar requests retain the full renderer.
    from .unit_topic_brief_v1 import (
        unit_topic_overview, requests_detail, reviewed_unit_topic_brief,
    )
    from .source_unit_study_summary_v2 import (
        parse_study_intent, render_unit_study_summary,
    )
    # Favor an already PDF-image-compared lesson synopsis for a short
    # question, while comprehensive or multi-facet questions use the entire
    # printed syllabus and evidence throughout the Unit. Never conflate a
    # pronunciation subheading with the subject of the whole course.
    study_request=parse_study_intent(question) if request.topic_question else None
    from .source_unit_full_dossier_v1 import is_full_dossier,render_full_dossier
    whole_dossier=bool(request.topic_question and is_full_dossier(question))
    full_result=render_full_dossier(profile,all_rows,question) if whole_dossier else None
    # The beginning grades teach concrete words, phonics and oral language
    # through short songs/dialogues. A topic-only brief hides that learning.
    # Generic source-verified explanation, never a Unit/title-specific script.
    from .unit_learning_explainer_v1 import render_unit_learning
    primary_learning=(
        render_unit_learning(
            profile,all_rows,question,use_model=semantic_requested,
        )
        if request.topic_question and not whole_dossier and (
            int(profile["grade"])<=5 or (
                study_request is None and request.unit_number is not None
            )
        ) else None
    )
    reviewed_brief=(
        reviewed_unit_topic_brief(profile,all_rows)
        if request.topic_question and study_request is not None
        and not study_request.facets else None
    )
    comprehensive=(
        render_unit_study_summary(
            profile,all_rows,question,
            use_model=(
                semantic_requested or bool(
                    getattr(service,"unit_language_enabled",False)
                )
            ),
        )
        if (request.topic_question and study_request is not None
            and reviewed_brief is None and not whole_dossier) else None
    )
    # Report the actual local model call rather than conflating the UI
    # Ollama toggle with successful use of model-generated language.
    if profile.get("_study_llm_called"):
        service.qwen3_called=True
    if profile.get("_study_llm_used"):
        service.qwen3_used=True
    brief=(full_result or primary_learning or reviewed_brief or comprehensive or (
        unit_topic_overview(profile,all_rows)
        if request.topic_question and not requests_detail(question) else None
    ))
    if brief is not None:
        description, evidence = brief
    else:
        description, evidence = render_unit_profile_compact(
            profile, use_model=(
                semantic_requested or bool(getattr(service, "unit_language_enabled", False))
            ),
        )
    # The same source-only layout policy applies to detailed single-Unit answers.
    # This only moves already-present parenthesized PDF refs to section footers;
    # it never invents pages or modifies the stored evidence graph.
    if request.topic_question and not whole_dossier and (study_request is not None or requests_detail(question)):
        from .unit_answer_layout_v1 import detailed_unit_section_sources
        description = detailed_unit_section_sources(description)
    # Cite the exact verified original Unit heading, not only later excerpts.
    # Every candidate is already an RDF SourceBlock returned for this same graph.
    header_id = str(chosen.get("header_block") or "")
    title_anchor = next((
        row for row in all_rows
        if row.get("source_type") == "verified_source_block"
        and row.get("graph") == graph
        and str(row.get("page")) == str(chosen["first"])
        and str(row.get("unit_number")) == str(chosen["number"])
        and (str(row.get("block")) == header_id if header_id else
             _fold(chosen["title"]) in _fold(row.get("label") or ""))
    ), None)
    if title_anchor is not None and not any(
        item.get("graph") == graph and item.get("block") == title_anchor["block"]
        for item in evidence
    ):
        evidence = [title_anchor, *evidence]
    try:
        _, _ = persist_unit_profile(profile)
    except OSError:
        # The Chat answer remains grounded/read-only even if the optional
        # derived JSON working cache is not writable on this installation.
        description += (
            "\n\nChưa thể lưu hồ sơ phân tích tạm thời trên ổ đĩa; "
            "kết quả vẫn được kiểm chứng trực tiếp từ Fuseki."
        )
    # Reset unrelated vocabulary turns after resolving a new Unit.
    if service.context is not None:
        service.context.grade = chosen["grade"]
        service.context.volume = chosen["volume"]
        service.context.unit = chosen["number"]
        service.context.lesson = None
        service.context.book_mentions = ["verified_unit_profile"]
        service.context.lexical_term = None
        service.context.lexical_grade = None
        service.context.lexical_volume = None
        service.context.lexical_batch = []
        service.context.lexical_pending_spelling = []
        service.context.lexical_count = None
        service.context.lexical_initial = None
        service.context.lexical_filter_grade = None
        service.context.lexical_filter_volume = None

    if request.topic_question and not full_result and (study_request is not None or requests_detail(question)):
        # The heading and all other rows have already passed the same-book
        # SourceBlock checks above. Cite only their actual recorded PDF pages.
        verified_pages = sorted({int(row["page"]) for row in evidence
                                 if row.get("graph") == graph
                                 and str(row.get("page") or "").isdigit()})
        if verified_pages and "**Dẫn chứng cuối phần:**" not in description:
            description = description.rstrip() + "\n\n**Dẫn chứng cuối phần:** PDF trang " + ", ".join(map(str, verified_pages)) + "."
    return QAResult(
        question=question,
        intent=IntentDecision("GET_UNIT_INFO", .99, "unit_understanding_v1"),
        entities=entities, planned=None, sparql_query=query,
        rows=evidence, graphs=[graph],
        answer_text=description, error=None, context=service.context,
    )
