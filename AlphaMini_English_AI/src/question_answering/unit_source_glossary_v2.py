"""Same-original-PDF Wordlist translation hints for Unit source terms.

A Unit can have valid vocabulary SourceBlocks while its separately printed,
alphabetical Wordlist has no recoverable Unit marker. Looking up the SAME
headword in the SAME book does not assert Wordlist Unit membership; it is
labelled as book-level lexical support. Only source SHA and exact page/block
matching may enable model-assisted visual OCR corrections. No KB writes.
"""
from __future__ import annotations
from src.data_source import source_dataset_path, dataset_path as resolve_dataset_path, datasets_root

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from .source_glossary_v3 import glossary_rows_for_term, normalize_headword

ROOT = Path(__file__).resolve().parents[2]
_SOURCE = re.compile(r"urn:alphamini:kb-v3:source:([a-f0-9]{64})\Z")
_WORD = re.compile(r"[a-z][a-z'’ -]{1,59}\Z", re.I)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@lru_cache(maxsize=32)
def _cached_verified_pdf(path: str, byte_size: int, mtime_ns: int) -> str:
    # Cache invalidates on any file size/mtime change; still checks SHA at
    # first use for each actual physical PDF.
    return _sha256(Path(path))


@lru_cache(maxsize=32)
def _book_rows(source_sha: str, grade: int, volume: int,
               size: int, modified_ns: int):
    filename = source_dataset_path(source_sha)
    data = json.loads(filename.read_text(encoding="utf8"))
    if data.get("source_sha256") != source_sha:
        return ()
    return tuple(glossary_rows_for_term(data, None, grade=grade, volume=volume))


def _ledger(source_sha: str) -> dict:
    p = (ROOT / "data/working/unit_wordlist_visual_candidates_v2"
         / (source_sha + ".json"))
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}
    if (data.get("source_sha256") != source_sha
            or data.get("status") != "MODEL_VISUAL_SOURCE_CHECKED_NOT_GOLD"):
        return {}
    return data


def book_wordlist_meanings(profile: dict, terms: list[dict]) -> dict[str, dict]:
    """Return same-book lexical meanings, never claim teacher-approved Gold."""
    graph = str(profile.get("source_graph") or "")
    m = _SOURCE.fullmatch(graph)
    if not m or not terms:
        return {}
    sha = m.group(1)
    page_scope = profile.get("pdf_pages") or {}
    try:
        grade, volume = int(profile["grade"]), int(profile["volume"])
        first = int(page_scope["start"])
        last = int(page_scope["exclusive_end"])
    except (ValueError, KeyError, TypeError):
        return {}
    dataset = source_dataset_path(sha)
    original = (ROOT / "data/canonical" / ("s-" + sha[:32])
                / "sources/original.pdf")
    if not dataset.is_file() or not original.is_file():
        return {}
    original_stat = original.stat()
    if _cached_verified_pdf(str(original),original_stat.st_size,
                            original_stat.st_mtime_ns) != sha:
        return {}
    st = dataset.stat()
    try:
        rows = _book_rows(sha, grade, volume, st.st_size, st.st_mtime_ns)
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    by_word: dict[str, list] = {}
    for row in rows:
        normalized = normalize_headword(row.word)
        if _WORD.fullmatch(normalized):
            by_word.setdefault(normalized, []).append(row)
    ledger = _ledger(sha)
    corrected = {}
    for entry in ledger.get("items", []):
        if not isinstance(entry, dict):
            continue
        key = (entry.get("page"), entry.get("headword_block"),
               entry.get("raw_word"), entry.get("raw_meaning"))
        corrected[key] = entry

    result = {}
    for item in terms:
        word = str(item.get("word") or "").strip()
        norm = normalize_headword(word)
        if not _WORD.fullmatch(norm) or not norm:
            continue
        proof = item.get("source") or (item.get("evidence") or [{}])[0]
        try:
            proof_in_unit = (proof.get("graph") == graph
                             and bool(proof.get("block"))
                             and (first <= int(proof["page"]) < last
                                  or (item.get("wordlist_page") is not None
                                      and int(item["wordlist_page"]) == int(proof["page"]))))
        except (ValueError, TypeError, KeyError):
            proof_in_unit = False
        if not proof_in_unit:
            continue
        matches = by_word.get(norm, [])
        pluralized = False
        if not matches and norm.endswith("s") and len(norm) > 4:
            matches = by_word.get(norm[:-1], [])
            pluralized = bool(matches)
        # Do not silently prefer one of several conflicting book-level senses.
        if len(matches) != 1:
            continue
        row = matches[0]
        block = next((bid for kind, bid, _ in row.parts if kind == "headword"), "")
        if not block or not row.meaning_ocr:
            continue
        # A source object outside Unit lesson page limits must be the exact
        # SAME Wordlist headword block in the SAME original book, not a
        # coincidental matching word somewhere else.
        if not first <= int(proof["page"]) < last and proof["block"] != block:
            continue
        key = (row.page, block, row.word, row.meaning_ocr)
        item_review = corrected.get(key)
        if item_review:
            candidate = str(item_review.get("meaning_vi") or "").strip()
            if (not 2 <= len(candidate) <= 110
                    or any(ch in candidate for ch in "<>\n\r")):
                continue
            meaning = candidate
            source_status = "model_visual_pdf_wordlist_not_gold"
        else:
            # Raw machine OCR is never promoted as a corrected translation.
            meaning = str(row.meaning_ocr).strip()
            if (not 3 <= len(meaning) <= 105
                    or not re.fullmatch(r"[A-Za-zÀ-ỹđĐ .,;()/-]+", meaning)
                    or len(re.findall(r"[a-zA-ZÀ-ỹđĐ]",meaning)) < 3):
                continue
            source_status = "unreviewed_wordlist_ocr"
        result[norm] = {
            "meaning_vi": meaning,
            "status": source_status,
            "wordlist_source_sha256": sha,
            "wordlist_page": row.page,
            "wordlist_block": block,
            "is_plural_form": pluralized,
            "wordlist_headword": row.word,
        }
    return result
