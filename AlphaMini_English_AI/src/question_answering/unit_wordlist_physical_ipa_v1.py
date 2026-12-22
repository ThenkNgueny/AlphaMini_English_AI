"""IPA-only overlay transcribed from the original PDF, never teacher Gold.

The glossary OCR is used to locate the printed headword, not as proof of
the characters in an incorrectly typed IPA cell. Keep the exact Unit-row
and same-book glossary SourceBlocks and a checksum of the rendered page.
"""
from collections import Counter
from pathlib import Path
import re

from .source_glossary_v3 import glossary_rows_for_term
from .unit_source_glossary_v2 import ROOT, _cached_verified_pdf
from .unit_vocab_display_v1 import valid_ipa
from .unit_wordlist_image_meanings_v1 import _glossary_headword, _read_ledger
from .unit_wordlist_p4_source_guard_v1 import learner_ipa
from .unit_wordlist_source_meanings_v1 import _image_sha, row_identity

DIR = ROOT / "data/reviewed/unit_wordlist_physical_ipa_v1"
GRAPH = "urn:alphamini:kb-v3:source:"
SCHEMA = "alphamini-physical-wordlist-ipa-v1"
ORIGIN = "pdf_wordlist_visual_transcription_not_teacher_gold"


def apply_physical_ipa(profile, rows, reader):
    try:
        grade, volume, unit = (int(profile[k]) for k in ("grade", "volume", "unit"))
        graph = profile["source_graph"]
        sha = graph.removeprefix(GRAPH)
        if graph != GRAPH + sha or not re.fullmatch(r"[0-9a-f]{64}", sha):
            return rows
        ledger = DIR / "reviews.json"
        st = ledger.stat()
        doc = _read_ledger(str(ledger), st.st_size, st.st_mtime_ns)
        if (doc.get("schema") != SCHEMA
                or doc.get("human_gold") is not False
                or doc.get("review_method") != "ORIGINAL_PDF_IMAGE_IPA_ONLY_NOT_GOLD"):
            return rows
        batch = doc["units"].get(f"{sha}:{unit}")
        if not batch or (batch["grade"], batch["volume"], batch["unit"]) != (grade, volume, unit):
            return rows
        book = reader.registered_source(grade, volume)
        if book.source_sha256 != sha:
            return rows
        path = ROOT / "data/canonical" / ("s-" + sha[:32]) / "sources/original.pdf"
        st = path.stat()
        if _cached_verified_pdf(str(path), st.st_size, st.st_mtime_ns) != sha:
            return rows
        dataset = reader._dataset(book)
        physical = {(int(page["page_number"]), block["block_id"]):
                    str(block.get("normalized_text") or "") for page in dataset["pages"]
                    for block in page.get("blocks", []) if block.get("block_id")}
        glossary = glossary_rows_for_term(dataset, None, grade=grade, volume=volume)
        glossary_index = {}
        for entry in glossary:
            glossary_index.setdefault((_glossary_headword(entry.word), int(entry.page)), []).append(entry)
        eligible = [r for r in rows if (r.get("source") or {}).get("graph") == graph]
        counts = Counter(row_identity(r) for r in eligible)
        seen = set()
        reviewed = {}
        for x in batch["entries"]:
            name, anchor_page, anchor_block = x["word"], x["source_page"], x["source_block"]
            key = (name, anchor_page, anchor_block)
            if key in seen:
                return rows
            seen.add(key)
            page = x["proof_page"]
            if (counts[key] != 1 or not x["source_raw"]
                    or physical.get((anchor_page, anchor_block)) != x["source_raw"]):
                continue
            candidates = glossary_index.get((name, page), [])
            if len(candidates) != 1:
                continue
            raw = {kind: (bid, txt) for kind, bid, txt in candidates[0].parts}
            block = x["proof_headword_block"]
            if (not x["proof_headword_raw"]
                    or raw.get("headword") != (block, x["proof_headword_raw"])
                    or physical.get((page, block)) != x["proof_headword_raw"]
                    or raw.get("pronunciation", ("", ""))[0] != x["proof_ocr_locator_block"]
                    or (page, x["proof_ocr_locator_block"]) not in physical):
                continue
            image = DIR / f"{sha}-p{page:04d}.jpg"
            st = image.stat()
            if _image_sha(str(image), st.st_size, st.st_mtime_ns) != x["image_sha256"]:
                continue
            ipa = valid_ipa(x["ipa"])
            if ipa:
                reviewed[key] = (ipa, page, block)
    except (ValueError, TypeError, KeyError, OSError, AttributeError):
        return rows

    result = []
    for row in rows:
        proof = reviewed.get(row_identity(row))
        if (not proof or (row.get("source") or {}).get("graph") != graph
                or row.get("ipa_required") is False or learner_ipa(row)[0]):
            result.append(row)
            continue
        ipa, page, block = proof
        patch = {**row, "ipa": ipa, "display_ipa_origin": ORIGIN,
                 "reviewed_glossary_page": page, "pdf_visual_review_source": True,
                 "reviewed_ipa_source": {"page": page, "block": block}}
        patch.pop("display_ocr_needs_repair", None)
        result.append(patch)
    return result
