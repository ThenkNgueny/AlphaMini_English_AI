"""Optional PDF-image-reviewed, source-SHA-pinned Wordlist for learner output.

The original Fuseki Wordlist stays authoritative by default. A registered
physical PDF may have a separately transcribed image review for entries OCR
failed to discover. It is a presentation-only supplement, never teacher Gold
or a mutation of RDF/Dataset. Every headword is bound to an actual SourceBlock.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re

from .unit_source_glossary_v2 import ROOT
from .unit_student_presentation_v5 import meaningful_gloss

_GRAPH = re.compile(r"urn:alphamini:kb-v3:source:([a-f0-9]{64})\Z")
_WORD = re.compile(r"[A-Za-z][A-Za-z '-]{0,70}\Z")


def image_reviewed_unit_wordlist(profile: dict, reader, published: list[dict]) -> list[dict]:
    m = _GRAPH.fullmatch(str(profile.get("source_graph") or ""))
    if m is None:
        return []
    sha = m.group(1)
    try:
        grade, volume, unit = (int(profile[k]) for k in ("grade", "volume", "unit"))
        source = reader.registered_source(grade, volume)
    except (ValueError, KeyError, TypeError, OSError):
        return []
    if source.source_sha256 != sha:
        return []
    directory = ROOT / "data/reviewed/unit_glossary_image_transcriptions" / sha
    ledger = directory / f"unit-{unit:02}.json"
    if not ledger.is_file():
        return []
    try:
        doc = json.loads(ledger.read_text(encoding="utf-8"))
        if (doc.get("source_sha256") != sha or doc.get("grade") != grade
                or doc.get("volume") != volume or doc.get("unit") != unit
                or doc.get("review_method") != "MODEL_VISUAL_TRANSCRIPTION_FROM_ORIGINAL_PDF"
                or doc.get("human_gold") is not False):
            return []
        image_name = doc.get("evidence_image")
        if not isinstance(image_name, str) or Path(image_name).name != image_name:
            return []
        image_file = directory / image_name
        if (not image_file.is_file()
                or sha256(image_file.read_bytes()).hexdigest() != doc.get("evidence_sha256")):
            return []
        pdf_file = (ROOT / "data/canonical" / ("s-" + sha[:32])
                    / "sources/original.pdf")
        if not pdf_file.is_file():
            return []
        from .unit_source_glossary_v2 import _cached_verified_pdf
        stat = pdf_file.stat()
        if _cached_verified_pdf(str(pdf_file), stat.st_size, stat.st_mtime_ns) != sha:
            return []
        book = reader._dataset(source)
    except (ValueError, OSError, TypeError, KeyError):
        return []
    pages = {int(page["page_number"]): page for page in book.get("pages", [])}
    source_items = {
        (page, str(block.get("block_id"))): block
        for page, record in pages.items()
        for block in record.get("blocks", [])
    }
    existing = {str(row.get("word") or "").casefold(): row for row in published}
    reviewed = []
    used = set()
    for item in doc.get("items", []):
        if not isinstance(item, dict):
            return []
        word = str(item.get("word") or "").strip()
        meaning = meaningful_gloss(item.get("meaning_vi"))
        page = item.get("page")
        bid = str(item.get("block") or "")
        block = source_items.get((page, bid))
        if not (_WORD.fullmatch(word) and meaning and block and
                page == doc.get("pdf_page") and word.casefold() not in used):
            return []
        label = str(block.get("normalized_text") or "").strip()
        if not re.match(r"^" + re.escape(word) + r"(?=\s|\(|$)", label, re.I):
            return []
        if (not int(profile["pdf_pages"]["start"]) <= page
                < int(profile["pdf_pages"]["exclusive_end"])
                and page != doc.get("pdf_page")):
            return []
        # Optional IPA can be shown only after a separate source-image review
        # binds it to the *same printed row*, exact OCR SourceBlock and page.
        # The default (no IPA metadata) remains fail-closed; unrelated
        # dictionary pronunciations must not fill a missing textbook cell.
        ipa = None
        ipa_block_id = None
        if item.get("ipa"):
            from .unit_vocab_display_v1 import valid_ipa
            from .source_glossary_v3 import _box, _near_row
            ipa_block_id = str(item.get("ipa_block") or "")
            ipa_block = source_items.get((page, ipa_block_id))
            raw_ipa = item.get("raw_ipa")
            head_box = _box(block)
            ipa_box = _box(ipa_block) if ipa_block else None
            candidate = valid_ipa(item.get("ipa"))
            if not (ipa_block and isinstance(raw_ipa, str)
                    and str(ipa_block.get("normalized_text") or "") == raw_ipa
                    and ipa_block_id != bid and head_box and ipa_box
                    and _near_row(head_box, ipa_box)
                    and ipa_box[0] > head_box[0]
                    and candidate):
                return []
            ipa = candidate
        bookmap_source = None
        if len(word) == 1:
            # A one-letter OCR token is too ambiguous on its own. Demand
            # both the exact Unit's BookMap headword and the separately
            # bound printed glossary row, with its two typed lexical cells.
            from .unit_lexical_facets_v1 import unit_wordlist_terms
            from .source_glossary_v3 import glossary_rows_for_term
            anchors = [x for x in unit_wordlist_terms(profile, maximum=250)
                       if x["word"].casefold() == word.casefold()
                       and x["source"]["graph"] == profile["source_graph"]]
            exact = [row for row in glossary_rows_for_term(
                book, word, grade=grade, volume=volume
            ) if row.page == page and row.word.strip() == word]
            if len(anchors) != 1 or len(exact) != 1 or not ipa:
                return []
            bookmap_source = anchors[0]['source']
            if (int(bookmap_source['page']), str(bookmap_source['block'])) not in source_items:
                return []
            parts = {kind: (part_id, text) for kind, part_id, text in exact[0].parts}
            if (parts.get("headword", (None,))[0] != bid
                    or parts.get("pronunciation") != (ipa_block_id, item.get("raw_ipa"))
                    or parts.get("meaning") != (item.get("meaning_block"), item.get("raw_meaning"))
                    or not item.get("meaning_block") or not item.get("raw_meaning")):
                return []
        orig = existing.get(word.casefold(), {})
        reviewed.append({
            "word": word, "meaning_vi": meaning, "ipa": ipa,
            "display_meaning_origin": "pdf_glossary_visual_source_not_teacher_approved",
            "display_ipa_origin": (
                "pdf_glossary_visual_source_not_teacher_approved"
                if ipa else orig.get("display_ipa_origin")
            ),
            **({"reviewed_glossary_page": page, "source_visual_review": {
                "source_graph": profile["source_graph"], "source_block": bid, "pdf_page": page,
                "review_level": "MODEL_VISUAL_SOURCE_COMPARE_NOT_TEACHER_GOLD",
            }} if bookmap_source else {}),
            "source": dict(bookmap_source) if bookmap_source else {
                "graph": profile["source_graph"], "page": page, "block": bid,
                **({"ipa_block": ipa_block_id} if ipa_block_id else {}),
            },
        })
        used.add(word.casefold())
    return reviewed
