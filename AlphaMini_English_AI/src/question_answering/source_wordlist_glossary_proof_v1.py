"""Corroborate a published Wordlist headword with visual-checked Glossary cells.

This *does not* infer IPA from spelling, other books, or OCR proximity. The
candidate must already be a verified Fuseki WordlistEntry, and its same-book
Glossary row must be in the exact original source PDF with immutable SHA/page/
cell IDs, an unambiguous printed Unit and identical sense.
"""
from __future__ import annotations

from dataclasses import replace
import re

from .source_glossary_v3 import glossary_rows_for_term, _visually_checked_overrides, normalize_headword
from .unit_student_presentation_v5 import meaningful_gloss
from .unit_vocab_display_v1 import _fold, valid_ipa


def corroborate_with_pdf_glossary(hit, dataset):
    """Return a new hit carrying actual Glossary SourceBlock provenance."""
    if (not isinstance(dataset, dict) or
            dataset.get("source_sha256") != hit.graph.removeprefix("urn:alphamini:kb-v3:source:")):
        return hit
    page_blocks={
        (int(p.get("page_number") or 0),str(b.get("block_id") or "")):b
        for p in dataset.get("pages") or []
        for b in p.get("blocks") or []
    }
    matched=[]
    for row in glossary_rows_for_term(dataset,hit.word,grade=hit.grade,volume=hit.volume):
        if row.source_sha256 != dataset["source_sha256"] or normalize_headword(row.word) != normalize_headword(hit.word):
            continue
        unit=re.fullmatch(r"Unit\s*(\d{1,2})",str(row.unit_text or ""),re.I)
        if unit and int(unit.group(1))!=hit.unit:
            continue
        # Printed Glossary OCR sometimes omits its Unit column entirely.
        # Then require a NONEMPTY and identical sense already source-verified
        # in this same book Wordlist. A matching word alone is insufficient.
        if not unit and not hit.meaning_vi:
            continue
        # Every annotated cell must match the unchanged physical OCR cell.
        if not row.parts or any(
            (row.page,bid) not in page_blocks
            or str(page_blocks[(row.page,bid)].get("normalized_text") or "")!=original
            for _,bid,original in row.parts
        ):
            continue
        checked_meaning,checked_ipa,reviewed=_visually_checked_overrides(row)
        checked_meaning=meaningful_gloss(checked_meaning)
        checked_ipa=valid_ipa(checked_ipa)
        if not reviewed or not checked_meaning or not checked_ipa:
            continue
        # Different senses/pronunciations are not silently reconciled.
        if hit.meaning_vi and _fold(hit.meaning_vi) != _fold(checked_meaning):
            continue
        if hit.ipa and hit.ipa != checked_ipa:
            continue
        anchors={k:bid for k,bid,_ in row.parts}
        if not anchors.get("headword"):
            continue
        matched.append((row,checked_meaning,checked_ipa,anchors))
    distinct={(r.page,anchors.get("headword"),m,i)
              for r,m,i,anchors in matched}
    if len(distinct)!=1:
        return hit
    row,meaning,ipa,anchors=matched[0]
    return replace(
        hit,meaning_vi=meaning,ipa=ipa,
        meaning_origin="pdf_glossary_visual_source_not_teacher_approved",
        ipa_origin="pdf_glossary_visual_source_not_teacher_approved",
        provenance="pdf_glossary_image_checked_same_book_same_unit",
        glossary_proof={
            "page":row.page,
            "headword":anchors["headword"],
            "meaning":anchors.get("meaning"),
            "pronunciation":anchors.get("pronunciation"),
            "raw_fields":{field:original for field,_,original in row.parts},
        },
    )
