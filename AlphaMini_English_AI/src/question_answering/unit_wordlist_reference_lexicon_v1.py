"""Reusable source-derived vocabulary pairs, indexed across registered books.

No vocabulary or Unit literals in the code. Only rows already transcribed
from physical PDF and bearing source SHA, source block and pronunciation may
be reused, and only when the current Unit's own OCR Vietnamese gloss agrees.
A foreign book's meaning is never silently substituted for a different sense.
"""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import json
import re

from .unit_vocab_display_v1 import _fold, extract_source_meaning, valid_ipa

_ROOT = Path(__file__).resolve().parents[2]
_SHA = re.compile(r"[0-9a-f]{64}\Z")


@lru_cache(maxsize=8)
def _index(directory: str, fingerprint: tuple) -> dict:
    by_headword = defaultdict(list)
    for file in sorted(Path(directory).glob("*.json")):
        try:
            obj = json.loads(file.read_text("utf8"))
        except (OSError, ValueError, TypeError):
            continue
        sha = str(obj.get("source_sha256") or obj.get("source_pdf_sha256") or "")
        if not _SHA.fullmatch(sha) or sha != file.stem:
            continue
        for row in obj.get("items") or []:
            if not isinstance(row, dict) or row.get("reject_as_headword"):
                continue
            source_sha = str(row.get("source_sha256") or sha)
            word = str(row.get("verified_headword") or row.get("word") or "").strip().casefold()
            meaning = str(row.get("meaning_vi") or "").strip()
            ipa = valid_ipa(row.get("ipa"))
            if (source_sha != sha or not word or not meaning or not ipa
                    or not row.get("headword_block")
                    or not isinstance(row.get("page"), int)):
                continue
            by_headword[word].append({
                "meaning_vi": meaning, "ipa": ipa, "source_sha256": sha,
                "page": row["page"], "block": row["headword_block"],
            })
    return by_headword


def source_correlated_words(candidates: list[dict]) -> dict[str, dict]:
    folder = _ROOT / "data/reviewed/unit_wordlist_image_checks"
    files = list(folder.glob("*.json"))
    fingerprint = tuple(sorted((str(p.name), p.stat().st_size, p.stat().st_mtime_ns)
                               for p in files))
    index = _index(str(folder), fingerprint)
    result = {}
    for candidate in candidates:
        word = str(candidate.get("word") or "").strip().casefold()
        gloss = extract_source_meaning(candidate)
        if not word or not gloss:
            continue
        possible = [
            r for r in index.get(word, [])
            if _fold(r["meaning_vi"]).strip(" ,;.")
            == _fold(gloss).strip(" ,;.")
        ]
        distinct = {(r["meaning_vi"], r["ipa"]) for r in possible}
        if len(distinct) == 1:
            meaning, ipa = next(iter(distinct))
            result[word] = {
                "meaning_vi": meaning, "ipa": ipa,
                "corroborated_source": possible[0]["source_sha256"],
            }
    return result
