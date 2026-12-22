"""Canonical single-word answer from the SAME Fuseki Wordlist as full Unit.

This path is used when the user specifies exactly one Unit. It bypasses the
legacy, independent Glossary OCR reconstruction for meaning/IPA, and pins
each fact to a real physical SourceBlock in the registered PDF Dataset.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from src.kb.fuseki_client import FusekiError
from .unit_wordlist_fuseki_reader_v1 import fetch_unit_words
from .unit_wordlist_display_fallback_v1 import display_wordlist_values
from .unit_wordlist_image_meanings_v1 import apply_wordlist_image_meanings

if TYPE_CHECKING:
    from .service import QAService, QAResult
    from .entity_linker import EntityLinkingResult
    from .intent_classifier import IntentDecision


def answer_exact_unit_word(
    service:"QAService", question:str, *,
    term:str, intent:"IntentDecision", entities:"EntityLinkingResult"
) -> "QAResult | None":
    """Resolve exact book, Unit, headword. Return None when scope is ambiguous."""
    if len(entities.units)!=1 or not entities.grades:
        return None
    unit=int(entities.units[0])
    if not 1<=unit<=30:
        return None

    from .service import QAResult
    from src.rag.kb_adapter import KBDataReader

    idx=service._graph_index()
    reader=KBDataReader()
    books=[]
    for graph in idx.dataset_graphs:
        if graph not in idx.dataset_books:
            continue
        book=idx.dataset_books[graph][0]
        if book.grade not in entities.grades:
            continue
        if entities.volumes and book.volume not in entities.volumes:
            continue
        books.append((graph,book.grade,book.volume))

    matched=[]
    refs=[]
    for graph,grade,volume in books:
        try:
            # All lexical fields originate from this graph's exact Unit row;
            # even the original PDF's OCR IPA is deliberately ignored.
            source=reader.registered_source(grade,volume)
            if source.source_sha256 != graph.removeprefix("urn:alphamini:kb-v3:source:"):
                continue
            profile_file=reader.profiles_root/source.source_sha256/f"unit-{unit:02d}.json"
            if not profile_file.is_file():
                continue
            import json
            profile=json.loads(profile_file.read_text("utf8"))
            if profile.get("source_graph") != graph:
                continue
            display=display_wordlist_values(profile,fetch_unit_words(profile,client=service.fuseki))
            display=apply_wordlist_image_meanings(profile,display,reader=reader)
            entries=[e for e in display if e["word"].casefold()==term.casefold()]
        except (FusekiError,OSError,ValueError,TypeError):
            # Do not claim an empty Wordlist when the authoritative KB is down.
            return None
        if not entries:
            continue
        source=reader.registered_source(grade,volume)
        if source.source_sha256!=graph.removeprefix("urn:alphamini:kb-v3:source:"):
            continue
        wanted={(int(e["source"]["page"]),e["source"]["block"]) for e in entries}
        physical={}
        for page in reader._dataset(source).get("pages") or []:
            number=int(page.get("page_number") or 0)
            for block in page.get("blocks") or []:
                key=(number,block.get("block_id"))
                if key in wanted and str(block.get("normalized_text") or "").strip():
                    physical[key]=block

        for entry in entries:
            page=int(entry["source"]["page"])
            block_id=entry["source"]["block"]
            block=physical.get((page,block_id))
            if block is None:
                continue
            matched.append((grade,volume,entry))
            refs.append({
                "kind":str(block.get("content_type") or "vocabulary"),
                "label":str(block["normalized_text"]).strip(),
                "block":block_id,
                "page":str(page),"grade":str(grade),"volume":str(volume),
                "graph":graph,"source_type":"verified_source_block",
                "unit_number":str(unit),
                "unit_title":str(reader._profile_title(grade,volume,unit))
                              if hasattr(reader,"_profile_title") else "",
            })

    if not matched:
        return None
    # One answer may cite two registered volumes, but not adjacent Units.
    # Preserve the existing fact-card parsing contract in chat.js/factcard_v1.
    lines=[f"Từ “{term}” — nghĩa và cách đọc theo bảng từ vựng Global Success."]
    for grade,volume,entry in matched:
        meaning=entry.get("meaning_vi")
        ipa=entry.get("ipa")
        lines.append(f"• Lớp {grade}, tập {volume}, trang PDF {entry['source']['page']}:")
        lines.append("  Nghĩa tiếng Việt: "+(meaning or "chưa có dữ liệu được xác minh"))
        if entry.get("ipa_required") is False:
            lines.append("  Tên riêng: không yêu cầu phiên âm.")
        else:
            lines.append(("  Phiên âm OCR: " if entry.get("display_ipa_origin")=="printed_wordlist_ocr" else "  Phiên âm IPA: ")+(ipa or ("OCR ghép nhiều mục từ; chưa xác định phiên âm của một mục từ duy nhất" if entry.get("display_ocr_needs_repair") else "chưa có dữ liệu được xác minh")))
        if entry.get("display_meaning_origin") in (
            "pdf_visual_model_transcription_not_human_approved",
            "source_crossbook_same_sense_not_human_approved",
            "pdf_glossary_visual_source_not_teacher_approved",
            "same_book_wordlist_visual_source_not_teacher_approved",
        ):
            lines.append("  Lưu ý: nghĩa được khôi phục từ nguồn có căn cứ, chưa giáo viên phê duyệt.")
        if entry.get("display_ipa_origin")=="printed_wordlist_ocr":
            lines.append("  Lưu ý: phiên âm OCR thô từ sách, có thể sai.")
        if (entry.get("display_meaning_origin")=="ai_suggested_not_verified"
                or entry.get("display_ipa_origin")=="ai_suggested_not_verified"):
            lines.append("  Lưu ý: phần bổ sung là gợi ý AI, chưa được đối chiếu sách.")
        if entry.get("display_pdf_verified_split"):
            lines.append("  Nguồn mục từ đã đối chiếu trực quan với cột Vocabulary trang Book map của PDF gốc.")
        if entry.get("display_ocr_needs_repair"):
            lines.append("  Lưu ý: tên mục từ có dấu hiệu OCR ghép chữ; cần tách và đối chiếu PDF.")
        if entry.get("verification_status")=="AI_DRAFT_NOT_GOLD":
            lines.append("  Lưu ý: nghĩa có phần AI hỗ trợ, chưa được giáo viên phê duyệt.")
    return QAResult(
        question=question,intent=intent,entities=entities,
        planned=None,sparql_query=None,rows=refs,
        answer_text="\n".join(lines),error=None,
        graphs=sorted({r["graph"] for r in refs}),
        context=service.context,
    )
