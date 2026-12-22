"""Source-backed, NER-scoped examples of an arbitrary English headword.

Only complete RDF SourceBlock sentences are shown. Vietnamese translations
are optional, checked against exact source SHA, block ID and raw English text.
No fabricated source examples or invented translations.
"""
from __future__ import annotations

import re

from .entity_linker import EntityLinkingResult
from .intent_classifier import IntentDecision
from .service import QAResult, QAService
from .source_glossary_v3 import _examples_sparql, _source_example_translations, SOURCE_GRAPH_PREFIX
from .source_sentence_quality_v3 import sentence_quality_score, sentence_term_usage_score

_SOURCE = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
_MARK = re.compile(r"^\s*(?:(?:[0-9]{1,2}|[a-d])[.)]\s+|[AB]:\s+|[-•]\s+)", re.I)


def _source_sentence(raw: str, target: re.Pattern[str]) -> str | None:
    if not isinstance(raw, str):
        return None
    sentence = " ".join(raw.split()).strip()
    # Dialogue and exercise markers can be stacked (e.g. "2. A: ...").
    # Strip only presentation prefixes; keep original SourceBlock intact.
    for _ in range(3):
        cleaned = _MARK.sub("", sentence)
        if cleaned == sentence:
            break
        sentence = cleaned
    if not 7 <= len(sentence) <= 190 or not target.search(sentence):
        return None
    if not sentence[0].isupper() or sentence[-1] not in ".?!":
        return None
    if len(sentence.split()) < 3 or sentence.endswith("..."):
        return None
    # Introductory section headings are frequently misclassified as
    # example_sentence by OCR. They are not full English sentences.
    if re.match(r"(?i)^back\s+to\s+[^?.!]+[.!?]$", sentence):
        return None
    # OCR alphabet drills and isolated noun phrases often end with a dot,
    # but they are not usable full sentences for a "write N sentences" task.
    if re.fullmatch(r"(?:[A-Za-z],\s*){2,}[A-Za-z\s]+[.!?]", sentence):
        return None
    if re.fullmatch(
        r"(?i)(?:a|an|the)\s+[a-z-]+\s+and\s+"
        r"(?:a|an|the)\s+[a-z-]+[.!?]", sentence,
    ):
        return None
    if re.search(r"[_□]{2,}|\(\s*\d+\s*\)|\bUnit\s*\d+\b", sentence, re.I):
        return None
    # A SourceBlock classified as example_sentence may be a chant or OCR fragment.
    if sentence_quality_score(sentence) is None:
        return None
    return sentence


def answer_word_usage(
    service: QAService, question: str, *, term: str,
    intent: IntentDecision, entities: EntityLinkingResult,
    ignore_context: bool = False,
    count_explicit: bool = True,
) -> QAResult:
    """Query source sentences, not made-up text or a generic vocabulary list."""
    if not re.fullmatch(r"[a-z][a-z -]{0,39}", term):
        raise ValueError("Invalid lexical target")
    explicit_unit = bool(entities.units)
    if not ignore_context:
        # A fully specified scoped request cannot inherit an unrelated Unit.
        entities = service._apply_context(entities)
    if entities.pages and not explicit_unit:
        # A newly specified page overrides stale inherited Unit/Lesson.
        entities.units = []
        entities.lessons = []
    index = service._graph_index()
    selected = sorted(
        (g for g in index.dataset_graphs
         if _SOURCE.fullmatch(g) and index.dataset_books.get(g)
         and (not entities.grades or index.dataset_books[g][0].grade in entities.grades)
         and (not entities.volumes or index.dataset_books[g][0].volume in entities.volumes)),
        key=lambda g: (index.dataset_books[g][0].grade,
                       index.dataset_books[g][0].volume, g),
    )
    count = entities.requested_count or 5
    if count > 20:
        return QAResult(question=question, intent=intent, entities=entities,
            planned=None, sparql_query=None, rows=[], graphs=[],
            error="requested_count_exceeds_limit",
            answer_text="Mỗi lượt chỉ truy xuất tối đa 20 câu có nguồn.",
            context=service.context)
    if not selected:
        return QAResult(question=question, intent=intent, entities=entities,
            planned=None, sparql_query=None, rows=[], graphs=[],
            error="source_scope_not_found",
            answer_text="Chưa có sách Global Success trong phạm vi lớp/tập được hỏi.",
            context=service.context)

    # Filter by the user's actual page / Unit / Lesson, not only by graph.
    # SourceBlock snippets from another page must NEVER fill an N-sentence
    # request for a specific page.
    from .source_typed_listing_v3 import _source_ranges, _allowed_page_ranges
    if entities.lessons and not entities.units:
        return QAResult(question=question, intent=intent, entities=entities,
            planned=None, sparql_query=None, rows=[], graphs=selected,
            error="ambiguous_lesson_scope",
            answer_text="Hãy nêu Unit kèm Lesson để tìm đúng câu ở bài học.",
            context=service.context)
    page_ranges = None
    if entities.units or entities.lessons:
        page_ranges = _allowed_page_ranges(_source_ranges(service,selected),entities)
    if entities.pages:
        if page_ranges is None:
            page_ranges = [
                (g,page,page+1) for g in selected for page in entities.pages if page>0
            ]
        else:
            page_ranges = [
                (g,page,page+1)
                for g,start,stop in page_ranges for page in entities.pages
                if start<=page<stop
            ]
    if page_ranges == []:
        return QAResult(question=question, intent=intent, entities=entities,
            planned=None, sparql_query=None, rows=[], graphs=selected,
            error="source_scope_not_found",
            answer_text="Không tìm được khoảng trang/Unit/ Lesson khớp nguồn để lấy câu ví dụ.",
            context=service.context)
    # Pull complete sentence evidence from every eligible SourceBlock kind.
    # Exact-token, complete-sentence and book/page checks remain mandatory.
    query = _examples_sparql(
        term, selected, max_candidates=500, page_ranges=page_ranges,
        include_other_sentence_sources=True,
    )
    raw = service.fuseki.query(query)
    bindings = raw.get("results", {}).get("bindings", [])
    candidates = service._bindings_to_rows(bindings)
    # Grade/volume/page order is more useful than lexicographic graph SHA.
    # Prefer earlier books and local sentence patterns where available.
    book_order = {g: index.dataset_books[g][0] for g in selected}
    candidates.sort(key=lambda x: (
        book_order[x["g"]].grade if x.get("g") in book_order else 999,
        book_order[x["g"]].volume if x.get("g") in book_order else 999,
        int(x.get("pageNum", "0")), x.get("blockId", ""),
    ))
    target = re.compile(r"(?<![A-Za-z])" + re.escape(term) + r"(?![A-Za-z])", re.I)
    translations = {}  # Sentence translations are permanently disabled.
    books = {g: index.dataset_books[g][0] for g in selected}
    chosen: list[dict[str, str]] = []
    seen: set[str] = set()
    from .source_sentence_fallback_v3 import verified_sentence_spans
    for found in candidates:
        graph, block = found.get("g", ""), found.get("blockId", "")
        if graph not in books or not block:
            continue
        try:
            page_num = int(found.get("pageNum", ""))
        except (ValueError, TypeError):
            continue
        if (page_ranges is not None and not any(
                g == graph and start <= page_num < stop
                for g, start, stop in page_ranges)):
            continue
        original = found.get("label", "")
        for sentence in verified_sentence_spans(original, target):
            if sentence_term_usage_score(sentence, term) is None:
                continue
            key = " ".join(sentence.casefold().replace("’", "'").replace("‘", "'").split())
            if key in seen:
                continue
            seen.add(key)
            book = books[graph]
            chosen.append({
                "kind": "usage_example", "word": term, "label": original,
                "sentence_origin": "source_pdf", "source_type": "verified_source_block",
                "display_label": sentence, "block": block,
                "page": str(page_num),
                "grade": str(book.grade), "volume": str(book.volume),
                "pdf": "", "graph": graph,
                "source_fragment_of_block": sentence != original,
                "translation_vi": "",
            })
            if len(chosen) == count:
                break
        if len(chosen) == count:
            break
    # Physical PDF line geometry recovery (source-only, no sentence invention).
    # The RDF route remains first. Only the missing portion is filled by
    # verifying adjacent OCR blocks from the same registered source page.
    if len(chosen)<count:
        from .source_sentence_recovery_v2 import recover_registered_sentences

        remaining = count-len(chosen)
        recovered = recover_registered_sentences(
            reader=__import__(
                "src.rag.kb_adapter", fromlist=["KBDataReader"]
            ).KBDataReader(),
            word=term, graphs=selected,
            grade=entities.grades[0] if len(entities.grades)==1 else None,
            volume=entities.volumes[0] if len(entities.volumes)==1 else None,
            units=entities.units or None,
            pages=entities.pages or None,
            max_sentences=min(20,count),
        )
        for sentence in recovered:
            graph=SOURCE_GRAPH_PREFIX+sentence.source_sha256
            if graph not in books:
                continue
            if (page_ranges is not None and not any(
                    g==graph and start<=sentence.page<stop
                    for g,start,stop in page_ranges)):
                continue
            key=" ".join(sentence.text.casefold().replace("’","'").split())
            if key in seen:
                continue
            seen.add(key)
            book=books[graph]
            chosen.append({
                "kind":"usage_example","word":term,
                "label":sentence.originals[0],
                "sentence_origin":"source_pdf",
                "source_type":"verified_source_block",
                "display_label":sentence.text,
                "block":sentence.block_ids[0],
                "source_block_ids":list(sentence.block_ids),
                "source_block_originals":list(sentence.originals),
                "sentence_recovery_method":sentence.method,
                "page":str(sentence.page),
                "grade":str(book.grade),"volume":str(book.volume),
                "pdf":"","graph":graph,"translation_vi":"",
                "source_fragment_of_block":True,
            })
            if len(chosen)>=count:break
    if not chosen:
        return QAResult(question=question, intent=intent, entities=entities,
            planned=None, sparql_query=query, rows=[], graphs=selected,
            error="usage_examples_not_found",
            answer_text=f"Chưa tìm được câu tiếng Anh hoàn chỉnh có từ “{term}” "
                        "trong các SourceBlock đã scan; không tự gắn câu giả vào sách.",
            raw_bindings=bindings, context=service.context)

    lines = [f"{len(chosen)} câu tiếng Anh dùng từ “{term}” "
             "trong Global Success (có nguồn PDF):"]
    for i, row in enumerate(chosen, 1):
        lines.append(f"{i}. **{row['display_label']}**")
        lines.append(f"   Nguồn: Lớp {row['grade']}, tập {row['volume']}, "
                     f"trang PDF {row['page']}.")
    if count_explicit and len(chosen) < count:
        lines.append(f"Chỉ tìm được {len(chosen)}/{count} câu hoàn chỉnh có nguồn, "
                     "không tự tạo câu để lấp chỗ trống.")
    elif not count_explicit and len(chosen) == count:
        lines.append(f"Hiển thị tối đa {count} câu có nguồn mỗi lượt.")
    return QAResult(question=question, intent=intent, entities=entities,
        planned=None, sparql_query=query, rows=chosen,
        answer_text="\n".join(lines), error=None, raw_bindings=bindings,
        graphs=sorted({row["graph"] for row in chosen}), context=service.context)
