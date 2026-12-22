"""Read reviewed meanings bound to one original PDF and exact Unit row.

Immutable printed words can be corrected only by a same-book visual review.
An explanatory Vietnamese gloss is not a printed gloss or independent Gold.
"""
from __future__ import annotations
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re

from .unit_wordlist_image_meanings_v1 import _read_ledger
from .unit_source_glossary_v2 import ROOT, _cached_verified_pdf
from .unit_student_presentation_v5 import meaningful_gloss

DIR = ROOT / "data/reviewed/unit_wordlist_source_meanings_v1"
GRAPH = "urn:alphamini:kb-v3:source:"
SCHEMA = "alphamini-wordlist-scoped-meaning-v1"
CONTEXT = "pdf_context_visual_checked_not_gold"
PRINTED = "pdf_wordlist_visual_transcription_not_teacher_gold"
WORD = re.compile(r"[A-Za-z][A-Za-z'’ -]{0,80}\Z")


@lru_cache(maxsize=128)
def _image_sha(path: str, size: int, mtime: int) -> str:
    return sha256(Path(path).read_bytes()).hexdigest()


def row_identity(row):
    source = row.get("source") or {}
    return str(row.get("word") or "").casefold(), source.get("page"), source.get("block")


def apply_source_meaning_review(profile, rows, reader):
    if not rows:
        return rows
    from .unit_wordlist_p4_source_guard_v1 import learner_meaning
    try:
        grade, volume, unit = (int(profile[k]) for k in ("grade", "volume", "unit"))
        graph = profile["source_graph"]
        sha = graph.removeprefix(GRAPH)
        if graph != GRAPH + sha or not re.fullmatch(r"[0-9a-f]{64}", sha):
            return rows
        directory = DIR / sha
        ledger = directory / f"unit-{unit:02d}.json"
        st = ledger.stat()
        doc = _read_ledger(str(ledger), st.st_size, st.st_mtime_ns)
        if (doc.get("schema"),doc.get("source_sha256"),doc.get("grade"),doc.get("volume"),doc.get("unit")) != (
                SCHEMA,sha,grade,volume,unit) or doc.get("human_gold") is not False:
            return rows
        book = reader.registered_source(grade,volume)
        if book.source_sha256 != sha:
            return rows
        pdf = ROOT/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf"
        st = pdf.stat()
        if _cached_verified_pdf(str(pdf),st.st_size,st.st_mtime_ns) != sha:
            return rows
        physical = {
            (int(p["page_number"]),b["block_id"]): str(b.get("normalized_text") or "")
            for p in reader._dataset(book)["pages"] for b in p.get("blocks",[]) if b.get("block_id")
        }
        registered_rows = {row_identity(x):x for x in rows if (x.get("source") or {}).get("graph")==graph}
        used_words = {k[0] for k in registered_rows}
        found = {}
        for entry in doc["entries"]:
            key = (entry["word"].casefold(),entry["source_page"],entry["source_block"])
            proof = (entry["proof_page"],entry["proof_block"])
            if (key not in registered_rows or key in found or
                not entry["source_raw"] or physical.get(key[1:])!=entry["source_raw"] or
                not entry["proof_raw"] or physical.get(proof)!=entry["proof_raw"]):
                return rows
            image = entry["image"]
            if Path(image).name != image or image != f"p{proof[0]:04d}.jpg":
                return rows
            ip = directory/image
            st = ip.stat()
            if _image_sha(str(ip),st.st_size,st.st_mtime_ns)!=entry["image_sha256"]:
                return rows
            kind = entry["kind"]
            meaning = meaningful_gloss(entry.get("meaning_vi"))
            name = entry.get("headword") or key[0]
            if kind == "remove":
                if meaning or not entry.get("reason"):
                    return rows
            elif kind not in {"printed","context"} or not meaning or not WORD.fullmatch(name):
                return rows
            elif name.casefold()!=key[0]:
                if not entry.get("reason") or name.casefold() in used_words:
                    return rows
                used_words.add(name.casefold())
            found[key]=(entry,meaning,name,proof)
    except (ValueError,TypeError,KeyError,OSError,AttributeError):
        return rows
    out=[]
    for row in rows:
        correction=found.get(row_identity(row))
        if not correction or (row.get("source") or {}).get("graph")!=graph or learner_meaning(row)[0]:
            out.append(row)
            continue
        entry,meaning,name,proof=correction
        if entry["kind"]=="remove":
            continue
        reviewed={**row,"meaning_vi":meaning,
                  "display_meaning_origin":PRINTED if entry["kind"]=="printed" else CONTEXT,
                  "meaning_evidence_kind":entry["kind"],
                  "wordlist_review_original_word":row["word"]}
        if entry["kind"]=="printed":
            reviewed["reviewed_glossary_page"]=proof[0]
        # The renderer keeps this citation in addition to the original
        # Wordlist anchor, including contextual definitions.
        reviewed["reviewed_lesson_context"]={"page":proof[0],"block":proof[1],"label":entry["proof_raw"]}
        if name.casefold()!=str(row["word"]).casefold():
            # A merged or misspelled OCR token cannot donate its IPA.
            reviewed.update(word=name,ipa=None,display_ipa_origin="unavailable")
            reviewed.pop("display_ocr_needs_repair",None)
        out.append(reviewed)
    return out
