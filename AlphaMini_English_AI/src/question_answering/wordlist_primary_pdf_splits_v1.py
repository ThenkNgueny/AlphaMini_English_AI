"""Original-PDF grounded corrections of merged Book map vocabulary rows.

Split headwords were inspected in images of the original scanned PDF Book
map. The meaning and IPA of the new headwords are editorial AI suggestions,
NOT verified/teacher-approved Gold; provenance of the original book page and
source block remains attached. Does not mutate RDF or Dataset.
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
import json


@lru_cache(maxsize=1)
def pdf_bookmap_split_index() -> dict:
    path = Path(__file__).with_name("wordlist_primary_pdf_verified_splits_v1.json")
    doc = json.loads(path.read_text(encoding="utf8"))
    if (doc.get("schema") != "wordlist-primary-pdf-verified-splits-v1"
            or doc.get("status") != "HEADWORD_SPLITS_VERIFIED_IN_ORIGINAL_PDF_BOOKMAP"):
        raise ValueError("Unrecognized audited bookmap split manifest")
    out = {}
    for item in doc["entries"]:
        key = (item["source_sha256"], int(item["grade"]), int(item["volume"]),
               int(item["unit"]), item["merged"].casefold())
        if key in out or len(item["segments"]) < 2:
            raise ValueError("Duplicate/invalid audited bookmap split")
        out[key] = item
    return out


@lru_cache(maxsize=1)
def pdf_bookmap_sense_index() -> dict:
    path = Path(__file__).with_name("wordlist_primary_pdf_verified_splits_v1.json")
    doc = json.loads(path.read_text(encoding="utf8"))
    results = {}
    for record in doc.get("contextual_sense_corrections") or []:
        if record.get("status") != "SOURCE_PDF_CONTEXT_CHECKED_NOT_HUMAN_APPROVED":
            continue
        key = (record["source_sha256"], int(record["grade"]),
               int(record["volume"]), int(record["unit"]),
               record["word"].casefold())
        results[key] = record
    return results


def apply_pdf_bookmap_splits(profile: dict, entries: list[dict]) -> list[dict]:
    """Replace one OCR-concatenated headword by PDF-inspected child rows."""
    try:
        grade = int(profile["grade"])
        volume = int(profile["volume"])
        unit = int(profile["unit"])
        graph = str(profile["source_graph"])
        sha = graph.removeprefix("urn:alphamini:kb-v3:source:")
    except (ValueError, TypeError, KeyError):
        return entries
    if len(sha) != 64 or not 3 <= grade <= 5:
        return entries
    lookups = pdf_bookmap_split_index()
    contextual = pdf_bookmap_sense_index()
    expanded = []
    for entry in entries:
        word = str(entry.get("word") or "").casefold()
        hit = lookups.get((sha, grade, volume, unit, word))
        if not hit or (entry.get("source") or {}).get("graph") != graph:
            source = entry.get("source") or {}
            correction = contextual.get((sha,grade,volume,unit,word))
            if (correction and source.get("graph") == graph and
                    int(source.get("page") or 0) == correction["source_page"]):
                corrected = dict(entry)
                corrected["meaning_vi"] = correction["meaning_vi"]
                corrected["display_meaning_origin"] = "pdf_context_visual_checked_not_gold"
                expanded.append(corrected)
            else:
                expanded.append(entry)
            continue
        # Do not treat a correction as grounded if the original page or
        # source block identity is absent or inconsistent.
        if (int((entry.get("source") or {}).get("page") or 0) != hit["pdf_page"]
                or (hit.get("source_block") and
                    (entry.get("source") or {}).get("block") != hit["source_block"])):
            expanded.append(entry)
            continue
        for segment in hit["segments"]:
            child = dict(entry)
            child["source"] = dict(entry["source"])
            child["word"] = segment["word"]
            child["meaning_vi"] = segment["meaning_vi"]
            child["ipa"] = segment["ipa"]
            child["display_meaning_origin"] = "ai_suggested_not_verified"
            if segment["ipa"]:
                child["display_ipa_origin"] = "ai_suggested_not_verified"
            else:
                child.pop("display_ipa_origin", None)
            child["display_pdf_verified_split"] = True
            child["display_merged_word"] = hit["merged"]
            child["display_ocr_needs_repair"] = False
            expanded.append(child)
    return expanded


def split_children_for(profile: dict, source_page: int,
                       source_block: str, merged_word: str, display_rows: list[dict]) -> list[dict]:
    """Return exactly this original merged block's sourced display children."""
    return [
        item for item in display_rows
        if str(item.get("display_merged_word") or "").casefold() == merged_word.casefold()
        and int((item.get("source") or {}).get("page") or 0) == source_page
        and str((item.get("source") or {}).get("block") or "") == source_block
    ]
