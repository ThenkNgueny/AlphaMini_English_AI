"""Read-only RAG-only word facets from the ONE registered KB Dataset.

No Fuseki call, no invented dictionary meanings or IPA, no secondary corpus,
no requirement for a Unit when a user explicitly asks across a grade. A
registered physical source and SourceBlock text prove only *what was printed*
by OCR; spelling/IPA/meaning require independent source-image checks.
"""
from __future__ import annotations

import re
from typing import Any

from src.question_answering.source_glossary_v3 import (
    glossary_rows_for_term, _visually_checked_overrides,
)
from src.question_answering.source_sentence_fallback_v3 import (
    verified_sentence_spans,
)
from src.question_answering.source_sentence_quality_v3 import (
    sentence_term_usage_score,
)
from src.question_answering.source_word_multifacet_v1 import (
    WordMultifacetRequest,
)
from .kb_adapter import KBDataReader, KBSource

_BLOCK = re.compile(r"d[0-9a-z-]{10,100}\Z")
_SOURCE_PREFIX = "urn:alphamini:kb-v3:source:"
_ALLOWED_SENTENCE_TYPES = {
    "example_sentence", "dialogue", "sentence_pattern",
    "other", "grammar", "exercise",
}


def _sources(reader: KBDataReader, *, selected_graph: str | None,
             grade: int | None = None,
             volume: int | None = None) -> list[tuple[KBSource, dict]]:
    books = []
    for current_grade in ([grade] if grade is not None else range(1, 13)):
        for current_vol in ([volume] if volume is not None else (1, 2)):
            try:
                registered = reader.registered_source(current_grade, current_vol)
                graph = _SOURCE_PREFIX + registered.source_sha256
                if selected_graph is not None and selected_graph != graph:
                    continue
                data = reader._dataset(registered)
                books.append((registered, data))
            except (ValueError, FileNotFoundError):
                continue
    return books


def _citation(source: KBSource, page: int, block: str,
              text: str, *, unit: int | None,
              role: str, number: int) -> dict[str, Any]:
    return {
        "citation": f"S{number}",
        "source_type": "kb_canonical_source_block",
        "verification_status": "kb_canonical_text_not_teacher_approved",
        "source_graph": _SOURCE_PREFIX + source.source_sha256,
        "source_sha256": source.source_sha256,
        "source_block_ids": [block],
        "document_id": source.dataset_id,
        "grade": source.grade, "volume": source.volume,
        "unit_number": unit,
        "unit_title": None, "pdf_page": page, "printed_page": None,
        "excerpt": text[:720], "content": text[:720],
        "evidence_role": role,
    }


def run_dataset_word_meaning(question, term, *, grade=None, volume=None, reader=None, selected_graph=None):
    """Exact headword lookup in registered Dataset only, with original provenance."""
    from .pipeline_adapter import KBRagResult
    reader=reader or KBDataReader()
    citations=[];lines=[f"Từ “{term}” — nghĩa theo bảng từ vựng Global Success (RAG)."]
    seen=set();truncated=False
    for source,data in _sources(reader,selected_graph=selected_graph,grade=grade,volume=volume):
        for row in glossary_rows_for_term(data,term,grade=source.grade,volume=source.volume):
            fields={field:(block,text) for field,block,text in row.parts}
            head=fields.get("headword")
            if not head or not _BLOCK.fullmatch(head[0]):continue
            corrected,_,_= _visually_checked_overrides(row)
            gloss=corrected or row.meaning_ocr
            cell=fields.get("meaning")
            if not gloss or not cell or not _BLOCK.fullmatch(cell[0]):continue
            key=(source.source_sha256,cell[0])
            if key in seen:continue
            if len(citations)>=180:
                truncated=True;break
            seen.add(key)
            for role,part in (("wordlist_headword",head),("wordlist_meaning",cell)):
                cite=_citation(source,row.page,part[0],part[1],unit=None,role=role,number=len(citations)+1)
                if role=="wordlist_meaning":
                    cite["word_meaning"]={"word":row.word,"meaning":gloss,"image_checked":bool(corrected)}
                citations.append(cite)
            label="đối chiếu ảnh PDF" if corrected else "OCR chưa đối chiếu ảnh PDF"
            lines.append(f"• Lớp {source.grade}, tập {source.volume}, trang PDF {row.page}: {gloss} ({label}).")
    if not citations:lines.append("Chưa tìm thấy nghĩa có nguồn trong phạm vi đã chọn; không tự sinh nghĩa.")
    if truncated:lines.append("Kết quả đã giới hạn; cần thu hẹp phạm vi.")
    return KBRagResult(question=question,status="answered" if citations else "insufficient_evidence",intent="GET_WORD_MEANING",answer="\n".join(lines),sources=citations,retrieved_chunks=[],query_analysis={},retrieval_trace={"route":"exact_dataset_word_meaning"},warnings=["wordlist_ocr_not_teacher_approved"],speech_text="",format_mode="rag_exact_source",generation_trace={})


def run_dataset_word_multifacet(
    question: str, request: WordMultifacetRequest, *,
    reader: KBDataReader | None = None,
    selected_graph: str | None = None,
):
    # Defer this import to avoid circular imports with pipeline_adapter.
    from .pipeline_adapter import KBRagResult
    reader = reader or KBDataReader()
    sources = []
    lines = [f"**Tra cứu từ “{request.term}” theo Dataset KB (chỉ RAG).**"]
    warnings = ["wordlist_ocr_not_teacher_approved"]
    if not 1 <= request.count <= 20:
        return KBRagResult(
            question=question, status="insufficient_evidence",
            intent="GET_WORD_MEANING_IPA_EXAMPLES",
            answer="Mỗi lượt chỉ hỗ trợ 1–20 câu có nguồn.",
            sources=[], retrieved_chunks=[], query_analysis={},
            retrieval_trace={"source": "registered_kb_dataset"},
            warnings=["count_out_of_range"], speech_text="",
            format_mode="rag_kb_word_facet", generation_trace={},
            lexical_coverage={"requested": request.count, "found": 0},
        )

    catalogue = _sources(reader, selected_graph=selected_graph)
    checked_ipa = checked_meaning = None
    unchecked_wordlist = None
    used_source = set()
    for source, data in catalogue:
        words = glossary_rows_for_term(
            data, request.term, grade=source.grade, volume=source.volume
        )
        for word in words:
            fields = {field: (block, text) for field, block, text in word.parts}
            block, original = fields.get("headword", (None, ""))
            if (unchecked_wordlist is None and block
                    and _BLOCK.fullmatch(block)):
                unchecked_wordlist = (source, word.page, block, original)
            meaning, ipa, _checked = _visually_checked_overrides(word)
            if (request.meaning and checked_meaning is None and meaning
                    and fields.get("meaning")
                    and _BLOCK.fullmatch(fields["meaning"][0])):
                checked_meaning = (meaning, source, word.page,
                                   fields["meaning"][0], fields["meaning"][1])
            if (request.pronunciation and checked_ipa is None and ipa
                    and fields.get("pronunciation")
                    and _BLOCK.fullmatch(fields["pronunciation"][0])):
                checked_ipa = (ipa, source, word.page,
                               fields["pronunciation"][0],
                               fields["pronunciation"][1])

    def source_reference(item, role):
        value, source, page, block, original = item
        signature = (source.source_sha256, block)
        if signature not in used_source:
            used_source.add(signature)
            sources.append(_citation(
                source, page, block, original, unit=None, role=role,
                number=len(sources) + 1,
            ))
        return (f"lớp {source.grade}, tập {source.volume}, "
                f"PDF trang {page}, SourceBlock {block}")

    if request.meaning:
        if checked_meaning:
            note = source_reference(checked_meaning, "glossary_image_checked_not_teacher_approved")
            lines.append(f"**Nghĩa tiếng Việt:** {checked_meaning[0]} ({note}, đối chiếu ảnh PDF).")
        else:
            lines.append("**Nghĩa tiếng Việt:** chưa có bản đối chiếu ảnh PDF; "
                         "không tự sinh nghĩa từ Wordlist OCR.")
    if request.pronunciation:
        if checked_ipa:
            note = source_reference(checked_ipa, "glossary_image_checked_not_teacher_approved")
            lines.append(f"**Phiên âm IPA:** {checked_ipa[0]} ({note}, đối chiếu ảnh PDF).")
        else:
            lines.append("**Phiên âm IPA:** chưa có bản đối chiếu ảnh PDF; "
                         "không tự tạo phiên âm từ OCR lỗi.")

    if unchecked_wordlist and not checked_meaning and not checked_ipa:
        source, page, block, raw = unchecked_wordlist
        if (source.source_sha256, block) not in used_source:
            used_source.add((source.source_sha256, block))
            sources.append(_citation(
                source, page, block, raw, unit=None,
                role="wordlist_headword_only_unreviewed_ocr",
                number=len(sources) + 1,
            ))
        lines.append(
            f"Wordlist có từ “{request.term}” ở lớp {source.grade}, "
            f"tập {source.volume}, PDF trang {page}; "
            "đây chỉ xác minh mặt chữ, không xác minh nghĩa/IPA."
        )

    matcher = re.compile(
        r"(?<![A-Za-z])" + re.escape(request.term) + r"(?![A-Za-z])", re.I
    )
    example_candidates = []
    example_books = _sources(
        reader, selected_graph=selected_graph,
        grade=request.grade, volume=request.volume,
    )
    for source, data in example_books:
        owner = reader._unit_pages(source)
        for page in data.get("pages", []):
            page_number = int(page.get("page_number") or 0)
            unit = owner.get(page_number)
            if unit is None:
                continue  # No book-map/Wordlist/TOC assigned to Unit by guess.
            for block in page.get("blocks") or []:
                if block.get("content_type") not in _ALLOWED_SENTENCE_TYPES:
                    continue
                raw = str(block.get("normalized_text") or "").strip()
                block_id = str(block.get("block_id") or "")
                if (request.term.casefold() not in raw.casefold()
                        or not _BLOCK.fullmatch(block_id)):
                    continue
                for sentence in verified_sentence_spans(raw, matcher):
                    score = sentence_term_usage_score(sentence, request.term)
                    if score is None:
                        continue
                    example_candidates.append((
                        score, source, page_number, unit, block_id, raw, sentence,
                    ))
    example_candidates.sort(
        key=lambda x: (-x[0], x[1].grade, x[1].volume, x[2], x[4])
    )
    chosen = []
    seen = set()
    for score, source, page, unit, block, raw, sentence in example_candidates:
        if sentence.casefold() in seen:
            continue
        seen.add(sentence.casefold())
        chosen.append((source, page, unit, block, raw, sentence))
        if len(chosen) == request.count:
            break
    lines.append(
        f"**Câu tiếng Anh có nguồn chứa “{request.term}”"
        + (f" trong lớp {request.grade}" if request.grade is not None else "")
        + f": {len(chosen)}/{request.count}.**"
    )
    for i, (source, page, unit, block, raw, sentence) in enumerate(chosen, 1):
        sources.append(_citation(
            source, page, block, raw, unit=unit,
            role="verified_source_sentence_fragment_not_teacher_approved",
            number=len(sources) + 1,
        ))
        lines.append(
            f"{i}. **{sentence}** (lớp {source.grade}, tập {source.volume}, "
            f"Unit {unit}, PDF trang {page}, SourceBlock {block})."
        )
    if len(chosen) < request.count:
        lines.append(
            f"**Thiếu {request.count-len(chosen)} câu có nguồn.** "
            "Không tự sinh câu, không lấy lớp khác bù vào."
        )
        warnings.append("scoped_sentences_missing")
    lines.append(
        "Chế độ chỉ RAG đọc Dataset đã đăng ký, không truy vấn Fuseki. "
        "Các SourceBlock là văn bản OCR nguồn, chưa đồng nghĩa với "
        "WordSense hoặc IPA được giáo viên duyệt."
    )
    return KBRagResult(
        question=question, status="answered" if sources else "insufficient_evidence",
        intent="GET_WORD_MEANING_IPA_EXAMPLES",
        answer="\n".join(lines),
        sources=sources, retrieved_chunks=[], query_analysis={
            "term": request.term, "grade": request.grade,
            "volume": request.volume, "requested_sentences": request.count,
            "requested_facets": [
                x for x, selected in (("meaning", request.meaning),
                                      ("pronunciation", request.pronunciation),
                                      ("sentences", True)) if selected
            ],
        },
        retrieval_trace={"source": "registered_kb_dataset",
                         "source_count": len(catalogue),
                         "matching_sentences": len(chosen)},
        warnings=warnings, speech_text="",
        format_mode="rag_kb_word_facet",
        generation_trace={"requested_mode": "deterministic",
                          "validation_status": "source_bound_not_teacher_reviewed",
                          "remote_api_used": False},
        lexical_coverage={"requested": request.count, "found": len(chosen)},
    )


def run_dataset_named_sentences(question, request, *, reader=None,
                                selected_graph=None, grade=None, volume=None, unit_number=None):
    from .pipeline_adapter import KBRagResult
    from src.question_answering.entity_linker import link_entities
    reader = reader or KBDataReader()
    e = link_entities(question)
    term = request.target_word or ""
    sources, sentences, warnings = [], [], []
    def result():
        quantity = f"{len(sentences)}/{request.count}" if request.count_explicit else str(len(sentences))
        lines = [f"Tìm thấy {quantity} câu có từ “{term}” trong Global Success:"]
        for i, (sentence, src) in enumerate(sentences, 1):
            lines.extend([f"{i}. **{sentence}**",
                          f"   Nguồn: Lớp {src['grade']}, tập {src['volume']}, trang PDF {src['pdf_page']}. [{src['citation']}]"])
        if not sentences: lines.append("Chưa tìm được câu hoàn chỉnh có nguồn đúng phạm vi.")
        elif request.count_explicit and len(sentences)<request.count: lines.append("Không tự tạo câu để bù số lượng còn thiếu.")
        elif not request.count_explicit and len(sentences)==request.count: lines.append(f"Hiển thị tối đa {request.count} câu có nguồn mỗi lượt.")
        if warnings: lines.append("Phạm vi truy vấn chưa được xác định đầy đủ.")
        answer = "\n".join(lines)
        return KBRagResult(question=question,status="answered" if sentences else "insufficient_evidence",
            intent="GET_ENGLISH_SENTENCES",answer=answer,sources=sources,retrieved_chunks=[],
            query_analysis={},retrieval_trace={"route":"exact_named_source_sentences","embedding_executed":False},
            warnings=warnings,speech_text=answer,format_mode="rag_exact_source",
            generation_trace={"validation_status":"source_bound_no_generation"})
    if not re.fullmatch(r"[a-z][a-z -]{0,39}",term) or not 1<=request.count<=20:
        return result()
    if e.lessons: # Never guess Lesson page ranges.
        warnings.append("lesson_scope_requires_exact_bounds");return result()
    for value,vals in ((grade,e.grades),(volume,e.volumes),(unit_number,e.units)):
        if value is not None and vals and value not in vals:
            warnings.append("conflicting_scope");return result()
    matcher=re.compile(r"(?<![A-Za-z])"+re.escape(term)+r"(?![A-Za-z])",re.I)
    seen=set()
    for source,data in _sources(reader,selected_graph=selected_graph,grade=grade,volume=volume):
        if e.grades and source.grade not in e.grades:continue
        if e.volumes and source.volume not in e.volumes:continue
        owner=reader._unit_pages(source)
        for page in data.get("pages",[]):
            n=int(page["page_number"]);u=owner.get(n)
            if e.pages and n not in e.pages:continue
            if e.units and u not in e.units:continue
            if unit_number is not None and u!=unit_number:continue
            for block in page.get("blocks",[]):
                bid=block.get("block_id","")
                if block.get("content_type") not in _ALLOWED_SENTENCE_TYPES or not _BLOCK.fullmatch(bid):continue
                original=str(block.get("normalized_text") or block.get("text") or "").strip()
                if not matcher.search(original) or len(original)>720:continue
                for sentence in verified_sentence_spans(original,matcher):
                    key = " ".join(sentence.casefold().replace("’", "'").replace("‘", "'").split())
                    if key in seen or sentence_term_usage_score(sentence,term) is None:continue
                    seen.add(key)
                    src=_citation(source,n,bid,original,unit=u,role="exact_named_sentence",number=len(sources)+1)
                    src.update(word=term,sentence=sentence)
                    sources.append(src);sentences.append((sentence,src))
                    if len(sentences)>=request.count:return result()
    # Fallback for fragmented OCR only: the same original Dataset, exact
    # registered scope, and physical page geometry. Not a generated sentence.
    if len(sentences)<request.count:
        from src.question_answering.source_sentence_recovery_v2 import (
            recover_registered_sentences,
        )
        for evidence in recover_registered_sentences(
            reader=reader, word=term,
            grade=grade if grade is not None else (
                e.grades[0] if len(e.grades)==1 else None),
            volume=volume if volume is not None else (
                e.volumes[0] if len(e.volumes)==1 else None),
            graphs=[selected_graph] if selected_graph else None,
            pages=e.pages or None, units=e.units or (
                [unit_number] if unit_number is not None else None),
            max_sentences=request.count,
        ):
            if e.grades and evidence.grade not in e.grades:continue
            if e.volumes and evidence.volume not in e.volumes:continue
            text_key=" ".join(evidence.text.casefold().split())
            if text_key in seen:continue
            seen.add(text_key)
            source=reader.registered_source(evidence.grade,evidence.volume)
            role="geometry_joined_source_sentence" if len(evidence.block_ids)>1 else "exact_named_sentence"
            src=_citation(
                source,evidence.page,evidence.block_ids[0],
                evidence.originals[0],unit=evidence.unit_number,
                role=role,number=len(sources)+1,
            )
            src.update(
                word=term,sentence=evidence.text,
                source_block_ids=list(evidence.block_ids),
                source_block_originals=list(evidence.originals),
                sentence_recovery_method=evidence.method,
            )
            sources.append(src);sentences.append((evidence.text,src))
            if len(sentences)>=request.count:return result()
    return result()


def run_dataset_lexical_entry(
    question: str, term: str, intent: str, *,
    grade: int | None = None, volume: int | None = None,
    reader: KBDataReader | None = None, selected_graph: str | None = None,
):
    """Read-only RAG lexical meaning/IPA from the same official Wordlist rows.

    Mirrors the KB glossary's source-checked interpretations without calling
    Fuseki. RAG-only is deliberately independent. Unreviewed OCR is shown as
    unverified evidence rather than passed off as a correct dictionary sense.
    """
    from .pipeline_adapter import KBRagResult
    from src.question_answering.source_glossary_v3 import normalize_headword
    from src.question_answering.unit_wordlist_fuseki_reader_v1 import fetch_word_entries
    from src.kb.fuseki_client import FusekiError
    requested_unit_match=re.search(r"(?i)\bunit\s*(\d{1,2})\b",question)
    requested_unit=int(requested_unit_match.group(1)) if requested_unit_match else None
    lexical_cache={}
    reader = reader or KBDataReader()
    matching = []
    for source, dataset in _sources(
        reader, selected_graph=selected_graph, grade=grade, volume=volume
    ):
        for row in glossary_rows_for_term(
            dataset, term, grade=source.grade, volume=source.volume
        ):
            if normalize_headword(row.word) != normalize_headword(term):
                continue
            fields = {field: (block, raw) for field, block, raw in row.parts}
            head = fields.get("headword")
            if not head or not _BLOCK.fullmatch(head[0]):
                continue
            key=(source.source_sha256,source.grade,source.volume)
            if key not in lexical_cache:
                try:
                    lexical_cache[key]=fetch_word_entries(
                        source_graph="urn:alphamini:kb-v3:source:"+source.source_sha256,
                        grade=source.grade,volume=source.volume,
                        word=term,unit=requested_unit)
                except (FusekiError,OSError,ValueError,TypeError):
                    lexical_cache[key]=[]
            same_page=[x for x in lexical_cache[key]
                       if x['source']['page']==row.page]
            matching_items=(same_page if same_page else lexical_cache[key]
                            if requested_unit is not None and len(lexical_cache[key])==1
                            else [])
            canonical=matching_items[0] if len(matching_items)==1 else None
            if requested_unit is not None and canonical is None:
                continue
            meaning=canonical.get('meaning_vi') if canonical else None
            ipa=canonical.get('ipa') if canonical else None
            # Do not claim another Unit's dictionary reading was visual-checked
            # on this raw OCR row; keep linked-source provenance explicit.
            image_checked=False
            matching.append((source,row,fields,meaning,ipa,image_checked))
    matching.sort(key=lambda entry: (entry[0].grade, entry[0].volume,
                                     entry[1].page, entry[1].word))
    sources = []
    seen = set()
    lines = []
    ask_ipa = intent in ("GET_WORD_ENTRY", "GET_WORD_PRONUNCIATION")
    if matching:
        checks = {(meaning, ipa) for _, _, _, meaning, ipa, checked in matching
                  if checked and meaning and ipa}
        all_consistent = (len(checks) == 1 and
                          len(checks) == len(matching) // max(1, len(matching))
                          and all(bool(checked and meaning and ipa)
                                  for _, _, _, meaning, ipa, checked in matching))
        if all_consistent:
            meaning, ipa = next(iter(checks))
            lines = [f"**{term}** — **{meaning}**."]
            if ask_ipa:
                lines.append(f"**Phiên âm IPA (đã đối chiếu ảnh PDF):** {ipa}")
            lines.append("**Nguồn sách Global Success:**")
        else:
            lines = [f"**Từ {term}** — các mục Wordlist có dẫn chứng:"]
    else:
        all_consistent = False
        lines = [
            f"Chưa tìm thấy mục từ “{term}” trong bảng Glossary của "
            "các PDF đã đăng ký thuộc phạm vi này; không tự sinh nghĩa/IPA."
        ]

    for source, row, fields, meaning, ipa, checked in matching[:90]:
        label = f"Lớp {source.grade}, tập {source.volume}, trang PDF {row.page}"
        if row.unit_text:
            label += f" ({row.unit_text})"
        if all_consistent:
            lines.append("- " + label)
        else:
            lines.append("- " + label + ":")
            if meaning:
                lines.append(f"  Nghĩa tiếng Việt từ kho tri thức: {meaning}")
            elif row.meaning_ocr:
                lines.append("  Nghĩa tiếng Việt: chưa có dữ liệu xác minh trong kho tri thức.")
            else:
                lines.append("  Chưa có nghĩa được đối chiếu.")
            if ask_ipa:
                if ipa:
                    lines.append(f"  Phiên âm IPA từ kho tri thức đã liên kết nguồn: {ipa}")
                elif row.ipa_ocr:
                    lines.append("  IPA: chưa có nguồn phát âm được xác minh trong kho tri thức.")
                else:
                    lines.append("  Chưa có IPA được đối chiếu.")
        # Cite the source of each displayed facet, retaining the unmodified
        # original OCR cell and never faking a row in the named RDF graph.
        for facet in ("headword", "meaning", "pronunciation"):
            if facet == "pronunciation" and not ask_ipa:
                continue
            record = fields.get(facet)
            if record is None:
                if facet == "meaning" and meaning or facet == "pronunciation" and ipa:
                    record = fields["headword"]
                else:
                    continue
            block, raw = record
            if not _BLOCK.fullmatch(block):
                continue
            key = (source.source_sha256, block)
            if key in seen:
                continue
            seen.add(key)
            cite = _citation(
                source, row.page, block, raw, unit=None,
                role="glossary_" + facet, number=len(sources) + 1
            )
            cite["source_image_checked"] = bool(checked)
            sources.append(cite)
    if all_consistent:
        lines.append(
            "*IPA và nghĩa được chuẩn hóa từ ảnh nguồn; OCR nguyên gốc "
            "được giữ nguyên. Đây không phải chứng nhận Gold độc lập.*"
        )
    if len(matching) > 90:
        lines.append("Kết quả vượt giới hạn 90 mục; cần thu hẹp phạm vi.")
    return KBRagResult(
        question=question, status="answered" if sources else "insufficient_evidence",
        intent=intent, answer="\n".join(lines), sources=sources,
        retrieved_chunks=[], query_analysis={},
        retrieval_trace={"route":"exact_dataset_glossary",
                         "matching_rows":len(matching),
                         "source_backend":"registered_dataset_no_fuseki"},
        warnings=[] if all_consistent else ["unreviewed_ocr_facets_possible"],
        speech_text="", format_mode="rag_source_glossary",
        generation_trace={},
        lexical_coverage={"entries": len(matching), "image_checked":
                          sum(int(c[-1]) for c in matching)},
    )
