"""Optional offline IPA reference, bound to an actual registered PDF SourceBlock.

A plausible-looking graph URI is NOT source evidence. Reject unknown books,
pages or blocks before attaching dictionary pronunciation to a Wordlist row.
"""
from __future__ import annotations

from functools import lru_cache

from .unit_vocab_display_v1 import valid_ipa

ORIGIN = "cmudict_0_7b_en_us_external_reference_not_gold"
UNTRUSTED = {"ai_suggested_not_verified", "printed_wordlist_ocr"}


@lru_cache(maxsize=32)
def _physical_source_blocks(grade: int, volume: int, graph: str) -> frozenset:
    """Known original PDF pages and physical source blocks (read-only)."""
    try:
        from src.rag.kb_adapter import KBDataReader
        reader = KBDataReader()
        registered = reader.registered_source(grade, volume)
        if graph != "urn:alphamini:kb-v3:source:" + registered.source_sha256:
            return frozenset()
        return frozenset(
            (int(page["page_number"]), str(block["block_id"]))
            for page in reader._dataset(registered).get("pages", [])
            for block in page.get("blocks", [])
            if block.get("block_id")
        )
    except (ValueError, KeyError, TypeError, OSError):
        return frozenset()


def add_verified_dictionary_reference(profile: dict, words: list[dict]) -> list[dict]:
    from .unit_pronunciation_dictionary_v1 import cmudict_ipa
    graph = str(profile.get("source_graph") or "")
    if not graph.startswith("urn:alphamini:kb-v3:source:"):
        return words
    try:
        grade, volume = int(profile["grade"]), int(profile["volume"])
    except (KeyError, ValueError, TypeError):
        return words
    anchors = _physical_source_blocks(grade, volume, graph)
    if not anchors:
        return words

    result = []
    for item in words:
        cloned = dict(item)
        ref = cloned.get("source") or {}
        origin = cloned.get("display_ipa_origin") or cloned.get("lexical_origin")
        existing = valid_ipa(cloned.get("ipa"))
        try:
            physical_anchor = (int(ref.get("page") or 0),
                               str(ref.get("block") or ""))
        except (ValueError, TypeError):
            physical_anchor = (0, "")
        if (
            cloned.get("ipa_required") is not False
            and not cloned.get("display_ocr_needs_repair")
            and ref.get("graph") == graph
            and physical_anchor in anchors
            and (not existing or origin in UNTRUSTED)
        ):
            record = cmudict_ipa(str(cloned.get("word") or ""))
            if record.get("ipa"):
                cloned["ipa"] = record["ipa"]
                cloned["display_ipa_origin"] = ORIGIN
                cloned["dictionary_reference"] = "cmudict_0_7b_en_us"
        result.append(cloned)
    return result
