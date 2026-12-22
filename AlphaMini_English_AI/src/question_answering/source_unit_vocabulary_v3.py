"""Source-pinned Wordlist rendering from Fuseki RDF, without the read-model cache.

All lexical meanings and IPA come from a dedicated Fuseki named graph. The
immutable source Dataset is consulted solely for physical SourceBlock evidence.
Missing lexical fields stay missing; never regenerate guessed values in Chat.
"""
from __future__ import annotations

import re

from .source_unit_study_summary_v2 import _fold


def asks_for_unit_words(question: str) -> bool:
    normalized = _fold(question)
    # An explicit Unit vocabulary request may ask for IPA without saying
    # "which words"; it still requests the authoritative Unit Wordlist.
    if (re.search(r"\b(?:cho|lay|xem|hien thi)\s+(?:(?:toi|tui|minh|em)\s+)?tu\s+vung\b", normalized)
            and re.search(r"\bunit\s*\d{1,2}\b", normalized)):
        return True
    if ("tu vung" in normalized and re.search(
        r"\b(?:liet ke|danh sach|wordlist|toan bo|day du|tat ca)\b",
        normalized,
    )):
        return True
    return bool(re.search(
        r"\b(?:"
        r"(?:cac|nhung)\s+tu\s+vung\s+(?:nao|gi|can\s+hoc|nen\s+hoc)"
        r"|(?:cac|nhung)\s+tu\s+(?:nao|gi)\s+(?:can|nen)\s+hoc"
        r"|tu\s+vung\s+(?:nao|gi|can\s+hoc|nen\s+hoc|gom|bao\s+gom)"
        r"|(?:vocabulary|wordlist)\s+(?:words|list|to\s+learn)"
        r"|(?:can|nen)\s+hoc\s+(?:cac|nhung)\s+tu\s+vung"
        r")\b", normalized,
    ))


def verified_unit_vocabulary(
    profile: dict, question: str, *, reader=None, maximum: int = 250
) -> tuple[str,list[dict]] | None:
    if not asks_for_unit_words(question):
        return None

    from src.rag.kb_adapter import KBDataReader
    from .unit_lexical_facets_v1 import unit_vocabulary_candidates
    from .unit_understanding_v1 import _clean_teaching_word
    from .unit_vocab_display_v1 import format_word, valid_ipa
    from .unit_student_presentation_v5 import meaningful_gloss
    from .unit_wordlist_fuseki_reader_v1 import fetch_unit_words
    from src.kb.fuseki_client import FusekiError

    reader = reader or KBDataReader()
    grade, volume, unit = (int(profile[key]) for key in ("grade","volume","unit"))
    source = reader.registered_source(grade, volume)
    source_graph = "urn:alphamini:kb-v3:source:" + source.source_sha256
    if profile.get("source_graph") != source_graph:
        return None

    # No local vocabulary cache: authoritative normalized data lives in Fuseki.
    # On failed network/graph read, say so rather than silently giving a stale
    # or reconstructed lexical answer.
    try:
        wordlist = fetch_unit_words(profile)
    except (FusekiError, OSError, ValueError, TypeError) as exc:
        return ("**Kho tri thức từ vựng tạm thời không truy cập được.** "
                "Không thể xác nhận nghĩa và IPA từ nguồn dữ liệu chính.", [])

    printed = bool(wordlist)
    if printed:
        # Local presentation fallback: show the printed Wordlist OCR values
        # when this exact Unit has no enriched IPA/meaning in Fuseki.
        # This does not modify the RDF or its verification metadata.
        # Shared source contract: the SAME SHA/Unit/SourceBlock review policy
        # is used by explicit Wordlist QA, scoped learning and overview pages.
        from .unit_wordlist_shared_source_v1 import source_bound_unit_candidates
        candidates = source_bound_unit_candidates(
            profile,reader,published=wordlist
        )
    else:
        # A Unit without an actual printed Wordlist may show only words
        # recognizable in the source lesson, not pretend they're published.
        candidates = unit_vocabulary_candidates(profile, maximum=maximum)

    wanted = {
        (int((item.get("source") or {}).get("page") or 0),
         str((item.get("source") or {}).get("block") or ""))
        for item in candidates
    }
    # Only registered physical textbook SourceBlocks are used as evidence.
    # Lexical values come from published Fuseki assertions or the exact same
    # SHA/Unit/SourceBlock-bound, non-Gold PDF-image review overlays.
    physical_blocks = {}
    dataset = reader._dataset(source)
    for page in dataset.get("pages") or []:
        number = int(page.get("page_number") or 0)
        for block in page.get("blocks") or []:
            block_id = str(block.get("block_id") or "")
            if (number, block_id) in wanted:
                physical_blocks[(number, block_id)] = block

    selected, refs, seen = [], [], set()
    first = int(profile["pdf_pages"]["start"])
    stop = int(profile["pdf_pages"]["exclusive_end"])
    for item in candidates:
        raw_word=str(item.get("word") or "").strip()
        # A source-linked Wordlist must retain short headwords (hi, my, I).
        # The teaching-expression heuristic rejects these as short sentences,
        # which silently removed valid RDF words from full Unit answers.
        word=(raw_word if printed and re.fullmatch(r"[A-Za-z][A-Za-z '-]{0,75}",raw_word)
              else _clean_teaching_word(raw_word))
        ref = item.get("source") or {}
        if not word or word.casefold() in seen or ref.get("graph") != source_graph:
            continue
        try:
            page = int(ref["page"])
            block_id = str(ref["block"])
        except (KeyError, ValueError, TypeError):
            continue
        if not printed and not first <= page < stop:
            continue
        source_block = physical_blocks.get((page, block_id))
        if not source_block or not str(source_block.get("normalized_text") or "").strip():
            continue
        # Student output must never expose OCR/AI review labels or publish
        # uncorrected pronunciation. Preserve provenance in the internal item.
        from .unit_wordlist_p4_source_guard_v1 import learner_meaning, learner_ipa
        meaning, meaning_status = learner_meaning(item)
        ipa, ipa_status = learner_ipa(item)
        if not meaning and not printed:
            continue
        lexical_line = format_word(word, meaning, ipa)
        if ipa_status == "pronunciation_reference_not_gold":
            lexical_line += " (IPA tham khảo Anh-Anh, không phải IPA in trong sách)"
        # Missing OCR/dictionary data must not silently disappear from a
        # learning table. Never manufacture an English IPA or Vietnamese
        # gloss for an unreviewed printed row.
        if printed and not ipa and item.get("ipa_required") is not False:
            lexical_line += " — IPA: chưa có nguồn đối chiếu"
        if printed and not meaning:
            lexical_line += (" — Nghĩa: OCR chưa đối chiếu"
                             if meaning_status == "unverified_ocr_or_ai"
                             else " — Nghĩa: chưa có nguồn đối chiếu")
        selected.append(lexical_line)
        refs.append({
            "graph":source_graph,"grade":str(grade),"volume":str(volume),
            "unit_number":str(unit),"unit_title":profile["title"],
            "page":str(page),"block":block_id,
            "label":str(source_block["normalized_text"]).strip(),
            "kind":str(source_block.get("content_type") or "vocabulary"),
            "source_type":"verified_source_block",
        })
        reviewed = item.get("reviewed_lesson_context")
        if reviewed and (int(reviewed["page"]), reviewed["block"]) != (page,block):
            if not any(x["page"] == str(reviewed["page"]) and x["block"] == reviewed["block"] for x in refs):
                refs.append({**refs[-1], "page":str(reviewed["page"]), "block":reviewed["block"],
                             "label":reviewed["label"], "kind":"lesson_example"})
        seen.add(word.casefold())
        if len(selected)>=maximum:
            break

    if not selected:
        return ("**Từ vựng:** Sách hiện chưa cung cấp danh sách từ "
                "có thể đọc rõ cho bài này.", [])

    heading = ("**Từ vựng trong Wordlist của Unit:**" if printed
               else "**Các từ nhận diện trong bài (không phải Wordlist đầy đủ):**")
    pages_label = ", ".join(str(x) for x in sorted({int(r["page"]) for r in refs}))
    note = f"Nguồn: Global Success lớp {grade}, tập {volume}, trang PDF {pages_label}."
    if any((x.get("display_meaning_origin") or x.get("meaning_origin"))
           == "source_wordlist_ocr" for x in candidates):
        note += (" Những nghĩa chỉ có bản OCR chưa được xác minh sẽ không "
                 "được dùng làm kiến thức dạy học; cần đối chiếu PDF gốc.")
    if any(item.get("pdf_visual_review_source")
           or learner_meaning(item)[1] == "pdf_visual_not_gold"
           for item in candidates):
        note += (" Một số nghĩa được đối chiếu bằng hồ sơ ảnh PDF hoặc nguồn "
                 "sách đã đăng ký; chưa được giáo viên duyệt Gold độc lập.")
    from .unit_wordlist_dictionary_recovery_v2 import ORIGIN as CMUDICT_REFERENCE
    if any((item.get("display_ipa_origin") or item.get("lexical_origin"))
           in (CMUDICT_REFERENCE,"cmudict_0_7b_en_us") for item in candidates):
        note += (" Một số phiên âm tham khảo từ từ điển ngoại tuyến CMUDict "
                 "(Anh-Mỹ), không phải phiên âm xác nhận từ sách hay Gold giáo viên.")
    if any(item.get("meaning_evidence_kind") == "context" for item in candidates):
        note += "\n**Ghi chú về nghĩa:** Một số nghĩa được diễn giải theo ngữ cảnh của bài, không phải nguyên văn bảng từ vựng."
    return heading + "\n" + "\n".join(selected) + "\n" + note, refs
