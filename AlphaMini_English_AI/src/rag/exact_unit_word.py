"""RAG exact-Unit word answer, sourced from the same Fuseki Wordlist as KB."""
from __future__ import annotations
import json
from pathlib import Path
from src.question_answering.unit_wordlist_fuseki_reader_v1 import fetch_unit_words
from src.question_answering.unit_wordlist_display_fallback_v1 import display_wordlist_values
from src.question_answering.unit_wordlist_image_meanings_v1 import apply_wordlist_image_meanings


def exact_unit_word_rag(question:str,term:str,intent:str,*,grade:int|None,
                        volume:int|None,unit:int,reader,selected_graph=None):
    from .pipeline_adapter import KBRagResult
    if grade is None or not 1<=unit<=30:
        return None
    candidates=[]
    for v in ([volume] if volume is not None else [1,2]):
        try:source=reader.registered_source(int(grade),int(v))
        except (ValueError,OSError,TypeError):continue
        graph="urn:alphamini:kb-v3:source:"+source.source_sha256
        if selected_graph is not None and selected_graph!=graph:
            continue
        file=reader.profiles_root/source.source_sha256/f"unit-{unit:02d}.json"
        if not file.is_file():
            continue
        profile=json.loads(file.read_text("utf8"))
        if profile.get("source_graph")!=graph or int(profile["unit"])!=unit:
            continue
        candidates.append((source,profile))
    if not candidates:
        return None
    sources=[]
    lines=[f"Từ “{term}” — nghĩa và cách đọc theo bảng từ vựng Global Success."]
    for source,profile in candidates:
        display=display_wordlist_values(profile,fetch_unit_words(profile))
        display=apply_wordlist_image_meanings(profile,display,reader=reader)
        rows=[e for e in display if e["word"].casefold()==term.casefold()]
        if not rows:continue
        wanted={(r["source"]["page"],r["source"]["block"]) for r in rows}
        physical={}
        for page in reader._dataset(source).get("pages") or []:
            num=int(page.get("page_number") or 0)
            for block in page.get("blocks") or []:
                key=(num,block.get("block_id"))
                if key in wanted and (block.get("normalized_text") or "").strip():
                    physical[key]=block
        for entry in rows:
            pg,block=entry["source"]["page"],entry["source"]["block"]
            physical_row=physical.get((pg,block))
            if not physical_row:continue
            vi=entry.get("meaning_vi")
            ipa=entry.get("ipa")
            lines.extend((
                f"• Lớp {source.grade}, tập {source.volume}, trang PDF {pg}:",
                "  Nghĩa tiếng Việt: "+(vi or "chưa có dữ liệu được xác minh"),
            ))
            if entry.get("ipa_required") is False:
                lines.append("  Tên riêng: không yêu cầu phiên âm.")
            else:
                lines.append(("  Phiên âm OCR: " if entry.get("display_ipa_origin")=="printed_wordlist_ocr" else "  Phiên âm IPA: ")+(ipa or ("OCR ghép nhiều mục từ; chưa xác định phiên âm của một mục từ duy nhất" if entry.get("display_ocr_needs_repair") else "chưa có dữ liệu được xác minh")))
            if entry.get("display_meaning_origin") in (
                "pdf_visual_model_transcription_not_human_approved",
                "source_crossbook_same_sense_not_human_approved",
                "pdf_glossary_visual_source_not_teacher_approved",
                "same_book_wordlist_visual_source_not_teacher_approved",
                "pdf_wordlist_visual_transcription_not_teacher_gold",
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
            sources.append({
                "citation":f"S{len(sources)+1}",
                "source_type":"kb_canonical_source_block",
                "verification_status":"kb_canonical_text_not_teacher_approved",
                "lexical_verification":entry.get("verification_status") or "INCOMPLETE",
                "source_graph":profile["source_graph"],
                "source_sha256":source.source_sha256,
                "source_block_ids":[block],
                "document_id":source.dataset_id,
                "grade":source.grade,"volume":source.volume,
                "unit_number":unit,"unit_title":profile["title"],
                "pdf_page":pg,"printed_page":None,
                "excerpt":physical_row["normalized_text"][:720],
                "content":physical_row["normalized_text"][:720],
                "evidence_role":"fuseki_source_bound_lexical_assertion",
            })
    if not sources:
        return None
    return KBRagResult(
        question=question,status="answered",intent=intent,answer="\n".join(lines),
        sources=sources,retrieved_chunks=[],query_analysis={},
        retrieval_trace={"route":"exact_unit_fuseki_wordlist"},
        warnings=[],speech_text="",format_mode="rag_exact_wordlist",
        generation_trace={"validation_status":"source_bound_no_generation"},
        lexical_coverage={"entries":len(sources)},
    )
