"""Read-only, PDF-image-pinned display repair for damaged Wordlist OCR cells.

No grade/Unit/word mappings appear in this module. Corrections live in a
source SHA + Unit + SourceBlock-bound review ledger with a pinned PDF image.
These are model-assisted visual transcriptions, NOT independent teacher Gold
and never modify RDF/Fuseki or the canonical dataset.
"""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
GRAPH = re.compile(r"urn:alphamini:kb-v3:source:([a-f0-9]{64})\Z")
WORD = re.compile(r"[A-Za-z][A-Za-z '’-]{0,75}\Z")
BASE = ROOT / "data/reviewed/unit_wordlist_pdf_visual_overlays"
METHOD = "MODEL_VISUAL_COMPARE_ORIGINAL_PDF_NOT_HUMAN_GOLD"
ORIGIN = "pdf_wordlist_visual_transcription_not_teacher_gold"
UNTRUSTED = {None, "printed_wordlist_ocr", "ai_suggested_not_verified"}


@lru_cache(maxsize=20)
def _ledger(path: str, size: int, mtime: int):
    try:
        doc = json.loads(Path(path).read_text(encoding="utf8"))
    except (OSError, ValueError, TypeError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _eligible_value(value: str | None, kind: str):
    if kind == "ipa":
        from .unit_vocab_display_v1 import valid_ipa
        return valid_ipa(value)
    from .unit_student_presentation_v5 import meaningful_gloss
    text = meaningful_gloss(value)
    if text and not re.search(r"[<>\r\n]|sourceblock|javascript", text, re.I):
        return text
    return None


def apply_pdf_visual_wordlist_overlay(
    profile: dict, published: list[dict], *, reader=None,
) -> list[dict]:
    """Fill ONLY missing/unreviewed fields for exact Wordlist source identities.

    Fail closed if any PDF, image, page, book, Unit, SourceBlock or headword
    identity differs. Values are labelled as visual transcription, not Gold.
    """
    if not published:
        return published
    match = GRAPH.fullmatch(str(profile.get("source_graph") or ""))
    if not match:
        return published
    sha = match.group(1)
    try:
        grade, volume, unit = (int(profile[k]) for k in ("grade", "volume", "unit"))
    except (KeyError, TypeError, ValueError):
        return published
    directory = BASE / sha
    ledger = directory / f"unit-{unit:02d}.json"
    if not ledger.is_file():
        return published
    stat = ledger.stat()
    doc = _ledger(str(ledger), stat.st_size, stat.st_mtime_ns)
    if not (
        doc.get("schema") == "source-wordlist-pdf-visual-v2"
        and doc.get("source_sha256") == sha
        and doc.get("source_graph") == profile.get("source_graph")
        and (doc.get("grade"), doc.get("volume"), doc.get("unit"))
        == (grade, volume, unit)
        and doc.get("review_method") == METHOD
        and doc.get("human_gold") is False
    ):
        return published
    image_name = doc.get("evidence_image")
    if not (isinstance(image_name, str)
            and image_name == Path(image_name).name):
        return published
    image_path = directory / image_name
    if not image_path.is_file() or sha256(image_path.read_bytes()).hexdigest() != doc.get("evidence_sha256"):
        return published
    pdf = ROOT / "data/canonical" / ("s-" + sha[:32]) / "sources/original.pdf"
    if not pdf.is_file():
        return published
    from .unit_source_glossary_v2 import _cached_verified_pdf
    pdf_stat = pdf.stat()
    if _cached_verified_pdf(str(pdf), pdf_stat.st_size, pdf_stat.st_mtime_ns) != sha:
        return published

    from src.rag.kb_adapter import KBDataReader
    reader = reader or KBDataReader()
    try:
        source = reader.registered_source(grade, volume)
        if source.source_sha256 != sha:
            return published
        pages = reader._dataset(source).get("pages") or []
        physical = {
            (int(p["page_number"]), str(b.get("block_id") or "")):
                b for p in pages for b in p.get("blocks") or []
        }
    except (OSError, KeyError, ValueError, TypeError):
        return published
    by_key = {}
    for row in published:
        ref = row.get("source") or {}
        if ref.get("graph") != profile["source_graph"]:
            continue
        key = (str(row.get("word") or "").casefold(),
               ref.get("page"), ref.get("block"))
        by_key[key] = row
    corrections: dict[tuple, dict] = {}
    for item in doc.get("items") or []:
        if not isinstance(item, dict):
            return published
        word, page, block = (item.get("word"), item.get("page"), item.get("block"))
        if not (isinstance(word, str) and WORD.fullmatch(word)
                and type(page) is int and page == doc.get("pdf_page")
                and isinstance(block, str)):
            return published
        key = (word.casefold(), page, block)
        anchor = physical.get((page,block)) or {}
        label = str(anchor.get("normalized_text") or "")
        matches_headword = bool(re.match(
            "^" + re.escape(word) + r"(?=\s|\(|$)", label, re.I
        ))
        if not matches_headword and " " in word:
            # OCR can also COLLAPSE spaces in one printed multiword headword.
            # Require the exact physical source-block text in the image-review
            # ledger; this remains SHA/page/Unit/block/image bound below.
            matches_headword = (
                item.get("raw_headword_ocr") == label
                and label.casefold() == re.sub(r"\s+", "", word).casefold()
            )
        if not matches_headword and " " in word:
            # PDF OCR may split a printed multiword headword into two
            # stacked blocks in the SAME left Wordlist column (e.g. a noun
            # phrase printed over two lines). Require every subsequent word
            # on adjacent physical blocks, not mere matching text elsewhere.
            parts = word.split()
            bounds = anchor.get("bbox") or []
            if (len(bounds) >= 4 and re.match(
                    "^" + re.escape(parts[0]) + r"(?=\s|\(|$)",label,re.I)):
                x, y = float(bounds[0]), float(bounds[1])
                matches_headword = all(any(
                    other_page == page and other_bid != block
                    and re.match("^" + re.escape(part) + r"(?=\s|\(|$)",
                                 str(other.get("normalized_text") or ""), re.I)
                    and len(other.get("bbox") or []) >= 4
                    and abs(float(other["bbox"][0]) - x) <= 25
                    and 0 <= float(other["bbox"][1]) - y <= 65
                    for (other_page, other_bid), other in physical.items()
                ) for part in parts[1:])
        # The reviewed correction must be on the actual source headword,
        # including any continuation blocks, not a similar unrelated word.
        if key in corrections or key not in by_key or not matches_headword:
            return published
        corrections[key] = {}
        for field in ("ipa", "meaning_vi"):
            if item.get(field) is None:
                continue
            safe = _eligible_value(item[field], "ipa" if field == "ipa" else "meaning")
            if safe is None:
                return published
            corrections[key][field] = safe

    results = []
    for row in published:
        clone = dict(row)
        ref = row.get("source") or {}
        key = (str(row.get("word") or "").casefold(),
               ref.get("page"), ref.get("block"))
        correction = corrections.get(key) or {}
        for field in ("ipa", "meaning_vi"):
            if field not in correction:
                continue
            origin_key = "display_ipa_origin" if field == "ipa" else "display_meaning_origin"
            if not row.get(field) or row.get(origin_key) in UNTRUSTED:
                clone[field] = correction[field]
                clone[origin_key] = ORIGIN
                clone["pdf_visual_review_source"] = image_name
        results.append(clone)
    return results
