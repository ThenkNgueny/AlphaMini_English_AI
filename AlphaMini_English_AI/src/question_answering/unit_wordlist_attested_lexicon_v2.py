"""Pronunciation and Vietnamese gloss lookups from source-reviewed Wordlists.

This index is a compact offline dictionary BUILT from the 170 registered
source-linked Wordlists, not a guessed English->IPA mapping. Only items
previously marked pdf_image_checked and bearing a PDF-SHA/page/SourceBlock
and meaningful Vietnamese gloss enter the dictionary. Ambiguous pronunciations
or translation senses are rejected rather than guessed.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from hashlib import sha256
import json
import re

from .unit_vocab_display_v1 import _fold, valid_ipa, extract_source_meaning

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "data/working/wordlist_attested_lexicon_v2.json"
VERSION = "wordlist-attested-source-lexicon-v2"
_SHA = re.compile(r"[a-f0-9]{64}\Z")


def _digest(obj: dict) -> str:
    return sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf8")).hexdigest()


@lru_cache(maxsize=8)
def _load_index(path: str, size: int, mtime: int) -> dict:
    try:
        payload = json.loads(Path(path).read_text("utf8"))
        if payload.get("schema") != VERSION:
            return {}
        digest = payload.pop("checksum", None)
        if digest != _digest(payload):
            return {}
        return payload.get("entries") or {}
    except (OSError, ValueError, TypeError, KeyError):
        return {}


def _all() -> dict:
    try:
        stat = INDEX.stat()
        return _load_index(str(INDEX), stat.st_size, stat.st_mtime_ns)
    except OSError:
        return {}


def attested_source_pair(item: dict) -> dict:
    """Look up only same-English-headword source-reviewed entries.

    IPA transfers if unambiguous across all attested tokens, or if the exact
    Vietnamese source gloss identifies a unique pronunciation. Missing gloss
    may only be filled if all reviewed examples have the SAME sense.
    """
    key = " ".join(str(item.get("word") or "").lower().split())
    record = _all().get(key) or []
    if not record:
        return {}
    choices = [
        row for row in record
        if _SHA.fullmatch(str(row.get("source_sha256") or ""))
        and row.get("source_page", 0) > 0
        and row.get("source_block")
        and valid_ipa(row.get("ipa"))
    ]
    if not choices:
        return {}
    result = {}
    source_meaning = extract_source_meaning(item)
    folded = _fold(source_meaning).strip(" ,;.") if source_meaning else ""
    def sense_segments(meaning: str) -> list[str]:
        return [part.strip(" .;,") for part in re.split(r"[,;]", meaning)
                if part.strip(" .;,")]
    gloss_matches = [row for row in choices
                     if folded and any(
                         _fold(part).strip(" ,;.") == folded
                         for part in sense_segments(row["meaning_vi"])
                     )]
    # IPA can be reused only if there is no conflicting attested reading.
    ipas = {row["ipa"] for row in (gloss_matches or choices)}
    if len(ipas) == 1:
        result["ipa"] = next(iter(ipas))
        result["ipa_provenance"] = "attested_source_wordlist_dictionary"
    translations = {
        part for row in gloss_matches
        for part in sense_segments(row["meaning_vi"])
        if _fold(part).strip(" ,;.") == folded
    }
    if len(translations) == 1:
        result["meaning_vi"] = next(iter(translations))
        result["meaning_provenance"] = "exact_sense_source_wordlist"
    elif not source_meaning:
        all_meanings = {row["meaning_vi"] for row in choices}
        if len(all_meanings) == 1:
            # Source-only headword doesn't prove the same local sense.
            # This translation must remain a reference suggestion, not Gold.
            result["meaning_vi"] = next(iter(all_meanings))
            result["meaning_provenance"] = "unique_attested_dictionary_sense"
    if result:
        result["reference_sources"] = [
            {"sha256": x["source_sha256"], "page": x["source_page"],
             "block": x["source_block"]}
            for x in (gloss_matches or choices)[:3]
        ]
    return result
