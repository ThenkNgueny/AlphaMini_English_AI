"""Lesson-context glosses scoped to the exact book, unit, image and example.

These are explanatory glosses for existing members, not printed glossary
transcriptions or independent Gold. No generic translations or fallback write.
"""
from __future__ import annotations

import re
from hashlib import sha256
from pathlib import Path
from .unit_wordlist_image_meanings_v1 import _read_ledger, _source_record, _has_word
from .unit_source_glossary_v2 import ROOT, _cached_verified_pdf
from .unit_student_presentation_v5 import meaningful_gloss

DIR = ROOT / "data/reviewed/unit_wordlist_lesson_context_v1"
ORIGIN = "pdf_context_visual_checked_not_gold"


def apply_lesson_context_glosses(profile, rows, reader):
    if not rows:
        return rows
    from .unit_lexical_facets_v1 import unit_wordlist_terms
    from .unit_wordlist_p4_source_guard_v1 import learner_meaning

    try:
        grade, volume, unit = (int(profile[k]) for k in ("grade", "volume", "unit"))
        graph = profile["source_graph"]
        match = re.fullmatch(r"urn:alphamini:kb-v3:source:([0-9a-f]{64})", graph)
        if not match:
            return rows
        sha = match[1]
        ledger = DIR / sha / f"unit-{unit:02d}.json"
        if not ledger.is_file():
            return rows
        st = ledger.stat()
        doc = _read_ledger(str(ledger), st.st_size, st.st_mtime_ns)
        if (doc.get("schema"), doc.get("source_sha256"), doc.get("grade"), doc.get("volume"), doc.get("unit"), doc.get("human_gold")) != (
            "alphamini-wordlist-lesson-context-v1", sha, grade, volume, unit, False
        ) or doc.get("human_gold") is not False:
            return rows
        book = reader.registered_source(grade, volume)
        if book.source_sha256 != sha:
            return rows
        pdf = ROOT/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf"
        stat = pdf.stat()
        if _cached_verified_pdf(str(pdf), stat.st_size, stat.st_mtime_ns) != sha:
            return rows
        lo, hi = (int(profile["pdf_pages"][k]) for k in ("start", "exclusive_end"))
        physical = {
            (int(p["page_number"]), b["block_id"]): b.get("normalized_text")
            for p in reader._dataset(book)["pages"] for b in p.get("blocks", [])
            if b.get("block_id")
        }
        members = {x["word"].casefold(): x for x in unit_wordlist_terms(profile, maximum=250)}
        entries = {}
        for entry in doc["entries"]:
            word = entry["word"].casefold()
            page, block, raw = (entry[k] for k in ("page", "block", "raw"))
            image = entry["image"]
            meaning = meaningful_gloss(entry["meaning_vi"])
            if (word not in members or word in entries or type(page) is not int
                or not lo <= page < hi or not meaning or not _has_word(raw, word)
                or physical.get((page, block)) != raw or Path(image).name != image
                or sha256((ledger.parent/image).read_bytes()).hexdigest() != entry["image_sha256"]):
                return rows
            entries[word] = (meaning, page, block, raw)
    except (ValueError, TypeError, KeyError, OSError, AttributeError):
        return rows
    out = []
    for row in rows:
        word = row["word"].casefold()
        if word in entries and _source_record(profile,row,members[word]) and not learner_meaning(row)[0]:
            meaning, page, block, raw = entries[word]
            row = {**row,"meaning_vi":meaning,"display_meaning_origin":ORIGIN,
                   "reviewed_lesson_context":{"page":page,"block":block,"label":raw}}
        out.append(row)
    return out
